"""Database SQLite: kejadian, pengguna, sesi, antrean kirim, rekaman, wajah, plat, posisi kamera, dan jejak aksi."""
from __future__ import annotations

import json
import pathlib
import sqlite3
import threading
import time
import uuid

from .core import DATA, OLD_DATA, log, make_room, move
from .alasan import explain
from .profile import describe

SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY, start REAL NOT NULL, end REAL, kind TEXT NOT NULL, label TEXT NOT NULL,
  level TEXT NOT NULL DEFAULT 'normal', reasons TEXT NOT NULL DEFAULT '[]', who TEXT NOT NULL DEFAULT '',
  plate TEXT NOT NULL DEFAULT '', photo TEXT NOT NULL DEFAULT '', clip TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '', starred INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ev_start ON events(start DESC);
CREATE TABLE IF NOT EXISTS recordings(
  name TEXT PRIMARY KEY, start REAL NOT NULL, seconds REAL NOT NULL, bytes INTEGER NOT NULL, drive INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS rec_start ON recordings(start);
CREATE TABLE IF NOT EXISTS users(
  name TEXT PRIMARY KEY, pass TEXT NOT NULL, role TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  hash TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, device TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, seen REAL NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, channel TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
  file TEXT NOT NULL DEFAULT '', extra TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL,
  next REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ob_next ON outbox(channel, next);
CREATE TABLE IF NOT EXISTS uploads(target TEXT, path TEXT, bytes INTEGER, at REAL, PRIMARY KEY(target, path));
CREATE TABLE IF NOT EXISTS vault(
  path TEXT PRIMARY KEY, kind TEXT NOT NULL, drive_id TEXT NOT NULL, bytes INTEGER NOT NULL, md5 TEXT NOT NULL DEFAULT '',
  start REAL NOT NULL, seconds REAL NOT NULL DEFAULT 0, at REAL NOT NULL, dead INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS vault_start ON vault(kind, start);
CREATE INDEX IF NOT EXISTS ev_photo ON events(photo);
CREATE INDEX IF NOT EXISTS ev_clip ON events(clip);
CREATE TABLE IF NOT EXISTS plates(
  plate TEXT PRIMARY KEY, owner TEXT NOT NULL DEFAULT '', known INTEGER NOT NULL DEFAULT 0,
  seen INTEGER NOT NULL DEFAULT 1, first REAL NOT NULL, last REAL NOT NULL);
CREATE TABLE IF NOT EXISTS faces(id INTEGER PRIMARY KEY, name TEXT NOT NULL, vec TEXT NOT NULL, photo TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS presets(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, token TEXT NOT NULL, home INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at REAL NOT NULL, who TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY, at REAL NOT NULL, who TEXT NOT NULL, via TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
  given TEXT NOT NULL DEFAULT '', got TEXT NOT NULL DEFAULT '', file TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS incidents(
  id TEXT PRIMARY KEY, opened REAL NOT NULL, type TEXT NOT NULL, urgency INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'baru',
  verified REAL, closed REAL, officer TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '', steps TEXT NOT NULL DEFAULT '[]',
  log TEXT NOT NULL DEFAULT '[]', evidence TEXT NOT NULL DEFAULT '{}', nudged INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS inc_open ON incidents(status, opened);
CREATE TABLE IF NOT EXISTS duty(id INTEGER PRIMARY KEY, who TEXT NOT NULL, start REAL NOT NULL, end REAL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS health(
  day TEXT PRIMARY KEY, since REAL NOT NULL, up REAL NOT NULL DEFAULT 0, cam REAL NOT NULL DEFAULT 0, camw REAL NOT NULL DEFAULT 0,
  rec REAL NOT NULL DEFAULT 0, recw REAL NOT NULL DEFAULT 0, net REAL NOT NULL DEFAULT 0, netw REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ratings(
  id TEXT PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL DEFAULT '', box TEXT NOT NULL DEFAULT '', look TEXT NOT NULL DEFAULT '', ok INTEGER, who TEXT NOT NULL DEFAULT '', rated REAL);
CREATE INDEX IF NOT EXISTS rat_ok ON ratings(ok, kind);
CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, first REAL NOT NULL, last REAL NOT NULL, n INTEGER NOT NULL, sig TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS counts(day TEXT, what TEXT, n INTEGER NOT NULL, PRIMARY KEY(day, what));
CREATE TABLE IF NOT EXISTS heat(day TEXT, hour INTEGER, kind TEXT, cell INTEGER, n INTEGER NOT NULL, PRIMARY KEY(day, hour, kind, cell)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""
# Yang diselamatkan dari catatan rusak, dari yang paling penting. Antrean kirim (outbox) tidak ikut, supaya pesan lama tidak terkirim dua kali.
SALVAGE = ("users", "sessions", "meta", "faces", "presets", "plates", "incidents", "duty", "events", "recordings", "vault", "uploads", "ratings", "health", "counts", "audit", "activity", "visits", "heat")


def _quick(con: sqlite3.Connection, full: bool = False) -> bool:
    return con.execute(f"PRAGMA {'integrity' if full else 'quick'}_check(1)").fetchone()[0] == "ok"


def _keep(folder: pathlib.Path, pattern: str, n: int = 2):
    """Sisakan n salinan terakhir, karena satu salinan bisa ratusan MB."""
    for p in sorted(folder.glob(pattern), key=lambda p: p.name)[:-n]:
        for suf in ("", "-wal", "-shm"):
            try:
                pathlib.Path(f"{p}{suf}").unlink(missing_ok=True)
            except OSError:
                pass


class _Full(Exception):
    """Tempat habis selagi menyelamatkan catatan."""


class Store:
    def __init__(self, path: pathlib.Path | None = None):
        self.path = path or DATA / "satpam.db"
        self.flag = pathlib.Path(f"{self.path}.periksa")      # ditulis bila catatan rusak saat berjalan
        self.on_broken = None      # dipasang app.py: nyalakan ulang server supaya catatannya diperbaiki
        self._lock = threading.RLock()
        self._con = self._open()
        self._restore(self._con)

    def _restore(self, con: sqlite3.Connection):
        """Pasang salinan dari Drive yang diminta lewat /pulihkan. Catatan yang sekarang disimpan dulu, tidak dihapus."""
        new = pathlib.Path(f"{self.path}.pulih")
        if not new.is_file():
            return
        try:
            src = sqlite3.connect(new)
            try:
                good = _quick(src) and src.execute("SELECT count(*) FROM sqlite_master WHERE name='events'").fetchone()[0]
            finally:
                src.close()
        except sqlite3.DatabaseError:
            good = False
        if not good:
            log.error("Salinan catatan dari Google Drive rusak, tidak dipasang")
            move(new, pathlib.Path(f"{new}-rusak"))
            return
        keep = self.path.with_name(f"satpam.sebelum-pulih-{int(time.time())}.db")
        for src, dst in ((con, sqlite3.connect(keep)), (sqlite3.connect(new), con)):
            src.backup(dst)
            (dst if src is con else src).close()
        new.unlink()
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        log.info("Catatan dari Google Drive dipasang, yang lama disimpan sebagai %s", keep.name)
        _keep(self.path.parent, "satpam.sebelum-pulih-*.db")

    def copy_to(self, dest: pathlib.Path):
        out = sqlite3.connect(dest)
        try:
            with self._lock:
                self._con.backup(out)
        finally:
            out.close()

    def _connect(self, path: pathlib.Path | None = None) -> sqlite3.Connection:
        con = sqlite3.connect(path or self.path, timeout=15, check_same_thread=False, isolation_level=None)
        try:
            return self._prepare(con)
        except BaseException:
            con.close()      # di Windows file yang masih dibuka tidak bisa disingkirkan
            raise

    def _prepare(self, con: sqlite3.Connection) -> sqlite3.Connection:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        asked = self.flag.is_file() and self.flag.stat().st_size == 0
        if not _quick(con, full=asked):
            raise sqlite3.DatabaseError("quick_check gagal")
        if asked:
            self.flag.write_text("sudah diperiksa")      # pemeriksaan penuh lambat, jadi cukup sekali
        con.executescript(SCHEMA)
        have = [r[1] for r in con.execute("PRAGMA table_info(events)")]
        for col, kind in (("profile", "TEXT NOT NULL DEFAULT ''"), ("sure", "REAL NOT NULL DEFAULT 0"), ("twice", "INTEGER NOT NULL DEFAULT 0")):
            if col not in have:
                con.execute(f"ALTER TABLE events ADD COLUMN {col} {kind}")
        return con

    def _open(self) -> sqlite3.Connection:
        try:
            return self._connect()
        except sqlite3.OperationalError:
            raise  # terkunci atau disk penuh: bukan rusak, jangan disingkirkan
        except sqlite3.DatabaseError as e:
            bad = self.path.with_name(f"satpam.rusak-{int(time.time())}.db")
            log.error("Database rusak (%s), disimpan sebagai %s", e, bad.name)
            self._rescue()      # selesai dulu di file lain. Bila listrik mati di tengah jalan, diulang saat menyala lagi
            for suf in ("", "-wal", "-shm"):
                p = pathlib.Path(f"{self.path}{suf}")
                if p.exists():
                    move(p, pathlib.Path(f"{bad}{suf}"))
            move(pathlib.Path(f"{self.path}.selamat"), self.path)
            con = self._connect()
            self.flag.unlink(missing_ok=True)
            _keep(self.path.parent, "satpam.rusak-*.db")
            return con

    def _rescue(self):
        new = pathlib.Path(f"{self.path}.selamat")
        self.flag.unlink(missing_ok=True)
        for attempt in range(2):
            for suf in ("", "-wal", "-shm"):
                pathlib.Path(f"{new}{suf}").unlink(missing_ok=True)
            con = self._connect(new)
            try:
                self._salvage(con, self.path)
                return
            except _Full:
                log.error("Disk penuh saat menyelamatkan catatan")      # percobaan kedua: yang paling penting sudah disalin lebih dulu, jadi dipakai seadanya
                if not attempt:
                    make_room(DATA, 2 * self.path.stat().st_size + 300e6)
            finally:
                con.close()      # sekaligus memindahkan isi -wal ke filenya

    @staticmethod
    def _salvage(con, bad: pathlib.Path):
        try:
            old = sqlite3.connect(bad, timeout=5)
        except sqlite3.Error:
            return
        for t in SALVAGE:
            have = {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
            con.execute("BEGIN")
            for order in ("", " ORDER BY rowid DESC"):      # bagian yang rusak menghentikan pembacaan, jadi sisanya dibaca dari ujung lain
                try:
                    cur = old.execute(f"SELECT * FROM {t}{order}")
                    names = [c[0] for c in cur.description]
                    use = [i for i, n in enumerate(names) if n in have]
                    sql = f"INSERT OR IGNORE INTO {t}({','.join(names[i] for i in use)}) VALUES({','.join('?' * len(use))})"
                    for row in cur:
                        try:
                            con.execute(sql, [row[i] for i in use])
                        except sqlite3.IntegrityError:
                            continue
                        except sqlite3.OperationalError as e:
                            if con.in_transaction:
                                con.execute("COMMIT")
                            old.close()
                            raise _Full from e
                    break
                except sqlite3.DatabaseError:
                    continue
            con.execute("COMMIT")
        old.close()

    def _guard(self, e: sqlite3.Error):
        """Catatan rusak saat berjalan hanya bisa diperbaiki saat menyala. Paling sering sekali dalam enam jam, supaya tidak menyala ulang terus."""
        if not (type(e) is sqlite3.DatabaseError and ("malformed" in str(e) or "not a database" in str(e))):
            return
        try:
            if self.flag.is_file() and time.time() - self.flag.stat().st_mtime < 6 * 3600:
                return
            self.flag.write_bytes(b"")
        except OSError:
            return
        log.error("Catatan rusak saat berjalan (%s), server dinyalakan ulang untuk memperbaikinya", e)
        if self.on_broken:
            self.on_broken()

    def q(self, sql: str, *args) -> list[dict]:
        with self._lock:
            try:
                return [dict(r) for r in self._con.execute(sql, args).fetchall()]
            except sqlite3.DatabaseError as e:
                self._guard(e)
                raise

    def one(self, sql: str, *args) -> dict | None:
        rows = self.q(sql, *args)
        return rows[0] if rows else None

    def x(self, sql: str, *args) -> int:
        with self._lock:
            try:
                cur = self._con.execute(sql, args)
            except sqlite3.DatabaseError as e:
                self._guard(e)
                raise
            return cur.lastrowid if sql.lstrip()[:6].upper() == "INSERT" else cur.rowcount

    def meta(self, k: str, default: str = "") -> str:
        r = self.one("SELECT v FROM meta WHERE k=?", k)
        return r["v"] if r else default

    def set_meta(self, k: str, v: str):
        self.x("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, v)

    def audit(self, who: str, action: str, detail: str = "", ip: str = ""):
        """Jejak tindakan. Disk penuh tidak boleh menggagalkan tindakannya sendiri, misalnya mematikan sirine."""
        try:
            self.x("INSERT INTO audit(at,who,action,detail,ip) VALUES(?,?,?,?,?)", time.time(), who, action, detail[:300], ip)
        except sqlite3.Error as e:
            log.error("Jejak tindakan belum tercatat: %s", e)

    def tally(self, what: str, n: int = 1):
        self.x("INSERT INTO counts VALUES(?,?,?) ON CONFLICT(day,what) DO UPDATE SET n=n+excluded.n", time.strftime("%Y-%m-%d"), what, n)

    # --- kejadian
    def add_event(self, kind: str, label: str, level: str = "normal", reasons: list | None = None, **kw) -> str:
        eid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        try:
            self.x("INSERT INTO events(id,start,kind,label,level,reasons,who,plate,photo) VALUES(?,?,?,?,?,?,?,?,?)",
                   eid, kw.get("start") or time.time(), kind, label, level, json.dumps(reasons or [], ensure_ascii=False),
                   kw.get("who", ""), kw.get("plate", ""), kw.get("photo", ""))
        except sqlite3.OperationalError as e:      # disk penuh: kabarnya tetap harus sampai
            log.error("Kejadian belum tercatat: %s", e)
        return eid

    def set_event(self, eid: str, **kw):
        if "reasons" in kw:
            kw["reasons"] = json.dumps(kw["reasons"], ensure_ascii=False)
        if "profile" in kw:
            kw["profile"] = json.dumps(kw["profile"], ensure_ascii=False) if kw["profile"] else ""
        allowed = {"sure", "twice", "profile", "end", "label", "level", "reasons", "who", "plate", "photo", "clip", "note", "starred"}
        cols = [k for k in kw if k in allowed]
        if cols:
            try:
                self.x(f"UPDATE events SET {','.join(f'{c}=?' for c in cols)} WHERE id=?", *[kw[c] for c in cols], eid)
            except sqlite3.OperationalError as e:
                log.error("Kejadian belum diperbarui: %s", e)

    def tidy(self):
        """Pangkas catatan yang tumbuh terus. Yang dipakai untuk memutar rekaman dan kejadian tidak disentuh."""
        now = time.time()
        self.x("DELETE FROM uploads WHERE target='gdrive' AND at<?", now - 60 * 86400)
        self.x("DELETE FROM audit WHERE at<? AND action!='siapkan kamera tanpa laptop'", now - 400 * 86400)
        self.x("PRAGMA optimize")

    def event(self, eid: str) -> dict | None:
        return self._ev(self.one("SELECT * FROM events WHERE id=?", eid))

    @staticmethod
    def _ev(r: dict | None) -> dict | None:
        if r:
            try:
                r["reasons"] = json.loads(r["reasons"])
            except ValueError:
                r["reasons"] = []
            try:
                r["profile"] = json.loads(r.get("profile") or "{}")
            except ValueError:
                r["profile"] = {}
            r["text"] = describe(r["profile"])
            r["explain"] = explain(r)
        return r

    def events(self, limit=40, before: float = 0, kind="", level="", start: float = 0, end: float = 0, starred: bool = False) -> list[dict]:
        cond, args = ["1"], []
        for sql, v in (("start<?", before), ("kind=?", kind), ("start>=?", start), ("start<?", end)):
            if v:
                cond.append(sql)
                args.append(v)
        if level == "penting":
            cond.append("level!='normal'")
        if starred:
            cond.append("starred=1")
        rows = self.q(f"SELECT * FROM events WHERE {' AND '.join(cond)} ORDER BY start DESC LIMIT ?", *args, max(1, min(500, int(limit))))
        return [self._ev(r) for r in rows]

    def seen_plate(self, plate: str) -> dict:
        now = time.time()
        self.x("INSERT INTO plates(plate,first,last) VALUES(?,?,?) ON CONFLICT(plate) DO UPDATE SET seen=seen+1,last=excluded.last", plate, now, now)
        return self.one("SELECT * FROM plates WHERE plate=?", plate)


def import_old(db: Store):
    """Salin sekali data penting dari database lama (kejadian, plat, posisi, wajah). Database lama hanya dibaca."""
    src = OLD_DATA / "v10.db"
    if db.meta("imported") or not src.is_file():
        return
    def ts(s):
        try:
            return time.mktime(time.strptime(str(s)[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            return time.time()
    counts = {}
    try:
        old = sqlite3.connect(f"{src.as_uri()}?mode=ro", uri=True, timeout=10)
        old.row_factory = sqlite3.Row
    except sqlite3.Error as e:
        log.warning("Data lama tidak bisa dibuka: %s", e)
        return
    def each(table, fn):
        try:
            for r in old.execute(f"SELECT * FROM {table}"):
                fn(dict(r))
                counts[table] = counts.get(table, 0) + 1
        except (sqlite3.DatabaseError, KeyError) as e:
            log.warning("Tabel lama %s dilewati: %s", table, e)
    def old_media(p):
        name = pathlib.PurePath(str(p or "").replace("\\", "/")).name
        for d in ("foto", "klip"):
            if name and (OLD_DATA / d / name).is_file():
                return f"lama/{d}/{name}"
        return ""
    try:
        reasons = lambda r: r if str(r).startswith("[") else "[]"
        each("events", lambda r: db.x(
            "INSERT OR IGNORE INTO events(id,start,end,kind,label,level,reasons,plate,photo,clip,note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            f"lama-{r['uid']}", ts(r["ts"]), ts(r["ts"]), {"person": "orang", "vehicle": "kendaraan", "animal": "hewan"}.get(r["category"], "gerakan"),
            r["label"], "waspada" if r["suspicious"] else "normal", reasons(r["reasons"]), r.get("plate_number", ""),
            old_media(r["photo_path"]), old_media(r["clip_path"]), r.get("ai_summary", "")))
        each("plates", lambda r: db.x("INSERT OR IGNORE INTO plates VALUES(?,?,?,?,?,?)", r["plate"], r["owner_label"], r["is_known"], r["seen_count"], ts(r["first_seen"]), ts(r["last_seen"])))
        each("ptz_presets", lambda r: r["onvif_token"] and db.x("INSERT OR IGNORE INTO presets(name,token,home) VALUES(?,?,?)", r["name"], r["onvif_token"], r["is_home"]))
        # Ciri wajah lama (sebelum v20) memakai rumus lain dan tidak bisa dipakai.
        each("known_faces", lambda r: len(json.loads(r["embedding_json"])) == 128 and db.x("INSERT INTO faces(name,vec,created) VALUES(?,?,?)", r["name"], r["embedding_json"], ts(r["created_ts"])))
    finally:
        old.close()
    db.set_meta("imported", json.dumps(counts))
    log.info("Data lama disalin: %s", counts)


db = Store()
