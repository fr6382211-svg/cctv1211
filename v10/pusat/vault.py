"""Gudang: semua rekaman, foto, klip, dan laporan tinggal di Google Drive. Laptop hanya tempat singgah.

file baru -> dikirim -> ukuran dan MD5 dicocokkan -> dicatat di tabel vault -> file di laptop dihapus
Tidak ada file yang dihapus dari laptop sebelum salinannya di Drive terbukti sama."""
from __future__ import annotations

import hashlib
import os
import pathlib
import re
import shutil
import sqlite3
import threading
import time

from . import alerts, drive
from .core import DATA, MEDIA, OLD_DATA, RECORDINGS, TMP, cfg, log
from .store import db

CACHE = TMP / "drive"
CACHE_MB = 300
HOLD = 600                    # file terbaru tetap di laptop sebentar: bahan klip dan pesan yang sedang dikirim
BOOT = time.time()
SEGMENT = re.compile(r"^(\d{4}-\d\d-\d\d)_\d\d-\d\d-\d\d\.mp4$")
SKIP = (".part.mp4", ".tmp")
OLD_VIDEOS = {"sweep180": ("*.mp4", "putaran"), "timelapse": ("*.mp4", "kejadian"), "reports": ("*.pdf", "kejadian")}   # peninggalan sistem lama selain foto, klip, dan rekaman
REST = 600                    # file yang gagal karena isinya sendiri dicoba lagi sepuluh menit kemudian
_rest: dict[str, float] = {}
_tried: set[str] = set()       # pernah gagal di tengah kiriman: bisa jadi sebenarnya sudah sampai
state = {"skipped": 0, "streak": 0, "empty": {}, "last": 0.0, "error": "", "why": "", "waiting": 0, "waiting_bytes": 0, "oldest": 0.0, "used": 0, "limit": 0, "free": 0, "checked": 0.0, "moving": "", "days": 0.0, "backup": 0.0}
wake = threading.Event()
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def on() -> bool:
    """Drive dipakai sebagai tempat simpan utama."""
    return drive.ready()


def segment_start(name: str) -> float:
    return time.mktime(time.strptime(name[:19], "%Y-%m-%d_%H-%M-%S"))


def row(key: str) -> dict | None:
    return db.one("SELECT * FROM vault WHERE path=? AND dead=0", key)


# ---------------------------------------------------------------- apa yang ada di laptop
def reports_dir() -> pathlib.Path:
    return DATA / "laporan"


def _walk(base: pathlib.Path, prefix: str):
    if base.is_dir():
        for p in base.rglob("*"):
            if p.is_file() and not p.name.startswith(".") and not p.name.endswith(SKIP):
                yield p, prefix + p.relative_to(base).as_posix()


def local_files() -> list[tuple[pathlib.Path, str, str]]:
    """(file, kunci, jenis) menurut urutan kirim: kejadian, laporan, rekaman, lalu file peninggalan sistem lama."""
    news = [(p, k, "wajah" if k.startswith("wajah/") else "putaran" if k.startswith("putaran/") else "kejadian") for p, k in _walk(MEDIA, "")]
    news += [(p, k, "laporan") for p, k in _walk(reports_dir(), "laporan/")]
    recs = [(p, "rekaman/" + p.name, "rekaman") for p in RECORDINGS.glob("*.mp4") if SEGMENT.match(p.name)]
    old = [(p, k, "kejadian") for d in ("foto", "klip") for p, k in _walk(OLD_DATA / d, f"lama/{d}/")]
    old += [(p, f"lama/{d}/{p.name}", kind) for d, (ext, kind) in OLD_VIDEOS.items() for p in (OLD_DATA / d).glob(ext) if p.is_file()]
    old += [(p, "rekaman/" + p.name, "rekaman") for p in (OLD_DATA / "rekaman").glob("*.mp4") if SEGMENT.match(p.name)] if (OLD_DATA / "rekaman").is_dir() else []
    name = lambda x: x[0].name
    return sorted(news, key=name) + sorted(recs, key=name) + sorted(old, key=lambda x: (not x[0].name.startswith("hari-"), x[0].name))   # timelapse lama didahulukan karena paling melegakan disk


def local(key: str) -> pathlib.Path | None:
    """File di laptop untuk kunci ini. Kunci di luar folder yang dikenal ditolak."""
    key = (key or "").replace("\\", "/")
    if key.startswith("rekaman/"):
        spots = [(RECORDINGS, key[8:]), (OLD_DATA / "rekaman", key[8:])]
        if not SEGMENT.match(key[8:]):
            return None
    elif key.startswith("laporan/"):
        spots = [(reports_dir(), key[8:])]
    elif key.startswith("lama/"):
        if not re.fullmatch(rf"lama/({'|'.join(('foto', 'klip', *OLD_VIDEOS))})/[^/]+", key):
            return None
        spots = [(OLD_DATA, key[5:])]
    else:
        spots = [(MEDIA, key)]
    for base, name in spots:
        p = (base / name).resolve()
        if name and p.is_relative_to(base.resolve()) and p.is_file():
            return p
    return None


def _settled(p: pathlib.Path, key: str, kind: str, now: float) -> bool:
    """Apakah isinya sudah final dan boleh dikirim?"""
    age = now - p.stat().st_mtime
    if kind == "rekaman":
        # Segmen baru dicatat setelah selesai dirapikan; segmen yang masih ditulis belum tercatat.
        return bool(db.one("SELECT 1 FROM recordings WHERE name=?", p.name)) if p.parent == RECORDINGS else age > 3600
    if kind == "kejadian":
        e = db.one("SELECT end,start FROM events WHERE photo=? OR clip=?", key, key)
        if e and e["end"] is None and now - e["start"] < 6 * 3600:
            return False   # foto kejadian yang masih berlangsung bisa diganti dengan yang lebih jelas
    return age > 30


def _needed(p: pathlib.Path, key: str, kind: str, now: float) -> bool:
    """Apakah file di laptop masih dipakai bagian lain?"""
    if now - p.stat().st_mtime < HOLD or db.one("SELECT 1 FROM outbox WHERE file=?", str(p)):
        return True
    if kind == "rekaman":
        start = segment_start(p.name)
        return bool(db.one("SELECT 1 FROM events WHERE start>? AND clip='' AND kind!='sistem' AND (end IS NULL OR end>?) AND start-10<? AND start+95>?", now - 6 * 3600, now - 300, start + cfg.segment_seconds + 5, start))
    from . import backup
    if kind == "kejadian" and backup.r2_ready() and now - p.stat().st_mtime < 86400:
        e = db.one("SELECT level FROM events WHERE photo=? OR clip=?", key, key)
        return bool(e and e["level"] != "normal" and not db.one("SELECT 1 FROM uploads WHERE target='r2' AND path=?", key))
    return False


# ---------------------------------------------------------------- kirim
def _home(p: pathlib.Path, key: str, kind: str) -> str:
    """Folder di Drive. Per hari, supaya tetap mudah dibuka lewat aplikasi Google Drive."""
    if kind in ("laporan", "wajah", "sistem"):
        return kind
    m = SEGMENT.match(p.name) or re.match(r"(\d{4}-\d\d-\d\d)", p.name)
    if m:
        return f"{kind}/{m[1]}"
    m = re.match(r"(\d{4})(\d\d)(\d\d)-", p.name)
    return f"{kind}/" + ("-".join(m.groups()) if m else time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime)))


def note(key: str, kind: str, fid: str, size: int, md5: str, start: float, seconds: float = 0, checked: bool = True):
    """checked: isi file di laptop sudah dibandingkan dengan yang di Drive. Tanpa itu, file di laptop tidak dihapus sebelum dibandingkan."""
    db.x("INSERT OR REPLACE INTO vault(path,kind,drive_id,bytes,md5,start,seconds,at,dead) VALUES(?,?,?,?,?,?,?,?,0)", key, kind, fid, size, md5, start, seconds, time.time() if checked else 0)
    db.x("INSERT OR REPLACE INTO uploads VALUES('gdrive',?,?,?)", p_name(key, kind), size, time.time())   # dibaca versi 23 bila laptop kembali ke sana


def p_name(key: str, kind: str) -> str:
    return key.rsplit("/", 1)[-1] if kind in ("rekaman", "laporan") else key


def send(p: pathlib.Path, key: str, kind: str, stop: threading.Event):
    stamp = p.stat().st_mtime_ns
    size, md5 = drive.fingerprint(p)
    had = row(key)
    if had and (had["bytes"], had["md5"]) == (size, md5):
        db.x("UPDATE vault SET at=? WHERE path=?", time.time(), key)
        return release(p, key, kind)
    where = _home(p, key, kind)
    fid = ""
    if p.stat().st_mtime < BOOT or key in _tried:   # bisa jadi sudah terkirim tepat sebelum listrik mati
        fid = next((f["id"] for f in drive.find(where, p.name) if f.get("md5Checksum") == md5 and int(f.get("size") or 0) == size), "")
    if not fid:
        _tried.add(key)
        fid = drive.upload(p, where, size, md5, stop)
    _tried.discard(key)
    try:
        same = p.stat().st_mtime_ns == stamp
    except FileNotFoundError:   # kejadiannya dihapus orang selagi dikirim
        drive.delete(fid)
        raise
    if not same:
        drive.delete(fid)
        raise drive.DriveError("lain", "file berubah saat dikirim")
    r = db.one("SELECT start,seconds FROM recordings WHERE name=?", p.name) if kind == "rekaman" else None
    start = segment_start(p.name) if kind == "rekaman" else p.stat().st_mtime
    if had and had["drive_id"] != fid:
        db.x("INSERT OR REPLACE INTO vault(path,kind,drive_id,bytes,md5,start,seconds,at,dead) VALUES(?,'sampah',?,0,'',0,0,0,1)", f"sampah/{had['drive_id']}", had["drive_id"])
    note(key, kind, fid, size, md5, start, r["seconds"] if r else 0)
    if kind == "rekaman":
        db.x("UPDATE recordings SET drive=1 WHERE name=?", p.name)
    release(p, key, kind)


def release(p: pathlib.Path, key: str, kind: str) -> bool:
    """Hapus dari laptop. Pemanggilnya sudah memastikan isinya sama dengan yang tercatat di Drive."""
    if not cfg.delete_after_upload or _needed(p, key, kind, time.time()):
        return False
    try:
        p.unlink()
    except OSError:
        return False   # sedang diputar: dicoba lagi pada putaran berikutnya
    if kind == "rekaman":
        db.x("DELETE FROM recordings WHERE name=?", p.name)
    return True


def sync(stop: threading.Event):
    now, queue, seen, empty, where = time.time(), [], {}, 0, {}
    for k in [k for k, t in _rest.items() if t <= now]:
        del _rest[k]
    full = cfg.gdrive_mode == "semua"
    for p, key, kind in local_files():
        try:
            if kind in ("rekaman", "putaran") and not full:
                continue
            had = row(key)
            st = p.stat()
            if had and had["bytes"] == st.st_size and st.st_mtime <= had["at"]:
                release(p, key, kind)   # sudah aman di Drive dan tidak berubah sesudahnya
            elif not st.st_size:
                if now - st.st_mtime > 3600:
                    empty += 1
                    spot = where.setdefault(key.rpartition("/")[0] if key.startswith("lama/") else kind, [0, st.st_mtime, st.st_mtime])
                    spot[:] = spot[0] + 1, min(spot[1], st.st_mtime), max(spot[2], st.st_mtime)
                continue   # file kosong sisa listrik mati: tidak ada isinya untuk dikirim, dan tidak boleh menahan yang lain
            elif key in _rest:
                continue
            elif _settled(p, key, kind, now):
                queue.append((p, key, kind))
                seen[key] = (st.st_size, st.st_mtime)
        except OSError:
            continue
    def left():
        v = list(seen.values())
        state.update(waiting=len(v), waiting_bytes=sum(s for s, _ in v), oldest=min((t for _, t in v), default=0.0))
    left()
    state.update(skipped=empty + len(_rest), empty=where)
    for p, key, kind in queue:
        if stop.is_set():
            return
        if not p.is_file():
            seen.pop(key, None)
            continue
        state["moving"] = p.name
        try:
            send(p, key, kind, stop)
            state["streak"] = 0
        except FileNotFoundError:
            pass
        except Exception as e:
            x = drive.explain(e)
            if x.why != "lain" or stop.is_set() or state["streak"] >= 4:      # bukan salah satu file: seluruh kiriman berhenti dulu
                raise
            state["streak"] += 1      # gagal berturut-turut, juga antar putaran, berarti bukan salah filenya
            _rest[key] = time.time() + REST
            state["skipped"] = empty + len(_rest)
            log.warning("Google Drive: %s dilewati dulu, %s", key, x)
            seen.pop(key, None)
            left()
            continue
        finally:
            state["moving"] = ""
        seen.pop(key, None)
        left()
        state.update(last=time.time(), error="", why="")
        if time.time() - now > 120:
            return   # kembali ke daftar terbaru, supaya kejadian baru selalu didahulukan dari rekaman lama


# ---------------------------------------------------------------- ambil
def fetch(key: str) -> pathlib.Path | None:
    """File untuk dibaca: dari laptop bila masih ada, kalau tidak diunduh sebentar dari Drive. None bila memang tidak ada.
    Melempar DriveError bila ada di Drive tetapi tidak terjangkau."""
    p = local(key)
    if p:
        return p
    r = row((key or "").replace("\\", "/"))
    if not r:
        return None
    out = CACHE / (hashlib.sha1(f"{key}|{r['md5']}".encode()).hexdigest()[:20] + pathlib.PurePosixPath(key).suffix)
    with _guard:
        lock = _locks.setdefault(out.name, threading.Lock())
    with lock:
        if out.is_file():
            os.utime(out)
            return out
        CACHE.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".tmp")
        try:
            with drive.open_file(r["drive_id"]) as src, part.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            if r["md5"] and drive.fingerprint(part) != (r["bytes"], r["md5"]):
                raise drive.DriveError("lain", "isi dari Google Drive rusak")
            part.replace(out)
        except Exception as e:
            part.unlink(missing_ok=True)
            raise drive.explain(e) from None
        finally:
            with _guard:
                _locks.pop(out.name, None)
    return out


def trim_cache():
    files = sorted((p for p in CACHE.glob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True) if CACHE.is_dir() else []
    total = 0
    for p in files:
        total += p.stat().st_size
        if total > CACHE_MB << 20 or time.time() - p.stat().st_mtime > 86400:
            try:
                p.unlink()
            except OSError:
                pass


def recordings(start: float, end: float) -> list[dict]:
    """Daftar rekaman dari laptop dan Drive, tanpa kembar."""
    out = {r["path"][8:]: {"name": r["path"][8:], "start": r["start"], "seconds": r["seconds"], "bytes": r["bytes"], "drive": 1}
           for r in db.q("SELECT * FROM vault WHERE kind='rekaman' AND dead=0 AND start>=? AND start<?", start, end)}
    out.update({r["name"]: r for r in db.q("SELECT name,start,seconds,bytes,drive FROM recordings WHERE start>=? AND start<?", start, end)})
    return sorted(out.values(), key=lambda r: r["start"])


def recording_days() -> list[str]:
    """Melompat dari hari ke hari lewat indeks. Membaca semua baris makin lambat tiap bulan dan menahan bagian lain."""
    out, edge = [], 1e12
    while True:
        last = max((r["start"] for r in (db.one("SELECT start FROM recordings WHERE start<? ORDER BY start DESC LIMIT 1", edge),
                                         db.one("SELECT start FROM vault WHERE kind='rekaman' AND dead=0 AND start<? ORDER BY start DESC LIMIT 1", edge)) if r), default=None)
        if last is None:
            return out
        day = time.strftime("%Y-%m-%d", time.localtime(last))
        out.append(day)
        edge = min(last, time.mktime(time.strptime(day, "%Y-%m-%d")))


# ---------------------------------------------------------------- hapus
def drop(key: str):
    """Hapus dari laptop sekarang, dan dari Drive pada putaran berikutnya (juga bila internet sedang mati)."""
    p = local(key)
    if p:
        try:
            p.unlink()
        except OSError:
            pass
    db.x("UPDATE vault SET dead=1 WHERE path=?", key)


def empty_bin(stop: threading.Event):
    for r in db.q("SELECT path,drive_id FROM vault WHERE dead BETWEEN 1 AND 5 LIMIT 300"):
        if stop.is_set():
            return
        try:
            drive.delete(r["drive_id"])
        except Exception as e:
            x = drive.explain(e)
            if x.why != "lain":
                raise
            db.x("UPDATE vault SET dead=dead+1 WHERE path=? AND dead>0", r["path"])      # satu file yang tidak boleh dihapus jangan menahan kiriman; ditinggal sesudah lima kali
            log.warning("Google Drive: %s belum bisa dihapus, %s", r["path"], x)
            continue
        db.x("DELETE FROM vault WHERE path=? AND dead>0", r["path"])


def make_room(stop: threading.Event):
    """Jaga sisa tempat di Drive. Yang dihapus hanya rekaman biasa yang paling lama, yang dulu dikirim sistem ini sendiri."""
    if cfg.keep_days:
        db.x("UPDATE vault SET dead=1 WHERE dead=0 AND kind IN ('rekaman','putaran') AND start<?", time.time() - cfg.keep_days * 86400)
    q = drive.quota()
    state.update(used=q["used"], limit=q["limit"], free=q["free"], checked=time.time())
    daily = db.one("SELECT coalesce(sum(bytes),0) b, min(start) a FROM vault WHERE dead=0 AND start>?", time.time() - 3 * 86400)
    span = max(.25, (time.time() - (daily["a"] or time.time())) / 86400)
    per_day = daily["b"] / span
    mine = db.one("SELECT coalesce(sum(bytes),0) b FROM vault WHERE dead=0 AND kind IN ('rekaman','putaran')")["b"]
    state["days"] = round((mine + max(0, q["free"] - cfg.drive_reserve_gb * 1e9)) / per_day, 1) if per_day > 1e6 and q["limit"] else 0.0
    if not q["limit"] or q["free"] >= cfg.drive_reserve_gb * 1e9:
        return
    need = cfg.drive_reserve_gb * 1e9 * 1.2 - q["free"]
    for r in db.q("SELECT path,bytes FROM vault WHERE dead=0 AND kind IN ('rekaman','putaran') AND start<? ORDER BY start LIMIT 5000", time.time() - 6 * 3600):
        if need <= 0:
            break
        db.x("UPDATE vault SET dead=1 WHERE path=?", r["path"])
        need -= r["bytes"]
    empty_bin(stop)
    if need > 0:
        warn("penuh", f"Google Drive hampir penuh, sisa {q['free'] / 1e9:.1f} GB, dan tidak ada rekaman lama yang bisa dihapus lagi. Kosongkan Drive atau tambah kapasitasnya. Rekaman baru menunggu di laptop.")


def warn(what: str, text: str, every: float = 86400):
    if time.time() - float(db.meta(f"ingat_{what}", "0")) > every:
        db.set_meta(f"ingat_{what}", str(time.time()))
        alerts.send("⚠️ " + text, level="waspada")


def problem() -> str:
    """Satu kalimat untuk daftar masalah, atau kosong."""
    if not on():
        return "Google Drive belum diatur, jadi rekaman masih tersimpan di laptop"
    if state["why"] == "izin":
        return "Izin Google Drive habis. Sambungkan lagi di Atur > Google Drive. Rekaman menunggu di laptop"
    late = time.time() - state["oldest"] if state["oldest"] else 0
    if state["error"] and (state["why"] != "internet" or late > 3600):
        return "Google Drive: " + state["error"]
    if late > 2 * 3600 and not moving_old():
        return f"Kiriman ke Google Drive tertinggal {late / 3600:.0f} jam, internet mungkin lebih lambat dari rekaman"
    return ""


def moving_old() -> bool:
    """File peninggalan sistem lama memang sudah tua sejak awal, jadi tidak dihitung tertinggal."""
    return state["oldest"] < float(db.meta("v30") or 0)


# ---------------------------------------------------------------- data dari Drive yang sudah ada
def adopt():
    """Kenali file yang dulu sudah dikirim ke Drive, supaya bisa diputar dan tidak dikirim dua kali."""
    media = {}
    for e in db.q("SELECT photo,clip,start FROM events"):
        for k in (e["photo"], e["clip"]):
            if k:
                media[k.rsplit("/", 1)[-1]] = (k, e["start"])
    n = 0
    have = {r["path"] for r in db.q("SELECT path FROM vault")}
    def add(key, kind, f, start, seconds=0.0):
        nonlocal n
        if key not in have and f.get("md5Checksum"):
            have.add(key)
            note(key, kind, f["id"], int(f.get("size") or 0), f["md5Checksum"], start, seconds, checked=False)
            n += 1
    recs = sorted((f for f in drive.listing("rekaman") if SEGMENT.match(f["name"])), key=lambda f: f["name"])
    for i, f in enumerate(recs):
        at = segment_start(f["name"])
        gap = segment_start(recs[i + 1]["name"]) - at if i + 1 < len(recs) else 300
        add("rekaman/" + f["name"], "rekaman", f, at, min(1800.0, gap) if gap < 1900 else 300.0)
    for f in drive.listing("kejadian"):
        if f["name"] in media:
            add(media[f["name"]][0], "kejadian", f, media[f["name"]][1])
    for f in drive.listing("laporan"):
        add("laporan/" + f["name"], "laporan", f, 0)
    log.info("%d file lama di Google Drive dikenali", n)
    return n


# ---------------------------------------------------------------- salinan catatan
def _key() -> bytes:
    """Kunci dari token bot Telegram, yang selalu bisa dilihat lagi di BotFather. Token itu sendiri tidak pernah dikirim ke Drive."""
    return hashlib.scrypt((cfg.telegram_token or cfg.gdrive_client_secret).encode(), salt=b"satpam-cadangan-1", n=16384, r=8, p=1, dklen=32)


def backup_db(stop: threading.Event):
    """Salinan catatan kejadian tiap hari, terkunci (AES-256-GCM). Tujuh terakhir disimpan."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    tmp, out = TMP / "salinan.db", TMP / f"catatan-{time.strftime('%Y-%m-%d')}.kunci"
    try:
        tmp.unlink(missing_ok=True)
        db.copy_to(tmp)
        con = sqlite3.connect(tmp)
        con.executescript("DELETE FROM sessions; DELETE FROM outbox; DELETE FROM activity;")
        con.commit()
        con.execute("VACUUM")
        con.close()
        nonce = os.urandom(12)
        out.write_bytes(nonce + AESGCM(_key()).encrypt(nonce, tmp.read_bytes(), b"satpam"))
        old = drive.find("sistem", out.name)
        drive.upload(out, "sistem", *drive.fingerprint(out), stop)
        for f in old:
            drive.delete(f["id"])
        keep = sorted((f for f in drive.listing("sistem") if re.fullmatch(r"catatan-[\d-]{10}\.kunci", f["name"])), key=lambda f: f["name"], reverse=True)
        for f in keep[7:]:
            drive.delete(f["id"])
        state["backup"] = time.time()
        db.set_meta("salinan", time.strftime("%Y-%m-%d"))
    finally:
        tmp.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def restore_db() -> str:
    """Ambil salinan terakhir. Dipasang saat server dimulai ulang; catatan yang sekarang disimpan sebagai cadangan."""
    if not on():
        raise RuntimeError("Google Drive belum diatur. Isi di aplikasi: Atur > Google Drive.")
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        found = max((f for f in drive.listing("sistem") if re.fullmatch(r"catatan-[\d-]{10}\.kunci", f["name"])), key=lambda f: f["name"], default=None)
        if not found:
            raise RuntimeError("Belum ada salinan catatan di Google Drive")
        with drive.open_file(found["id"]) as r:
            raw = r.read()
    except OSError as e:
        raise RuntimeError(f"Belum bisa: {drive.explain(e)}") from None
    try:
        data = AESGCM(_key()).decrypt(raw[:12], raw[12:], b"satpam")
    except InvalidTag:
        raise RuntimeError("Salinan tidak bisa dibuka karena token bot Telegram berbeda") from None
    new = DATA / "satpam.db.baru"
    new.write_bytes(data)
    con = sqlite3.connect(new)
    ok = con.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    con.close()
    if not ok:
        new.unlink()
        raise RuntimeError("Salinan di Google Drive rusak")
    new.replace(DATA / "satpam.db.pulih")   # dipasang store.py saat server dimulai ulang
    return found["name"][8:18]


# ---------------------------------------------------------------- putaran
def first_time():
    """Sekali saat naik ke versi 30: Drive menjadi tempat simpan utama, sesuai rancangan yang disetujui."""
    if not db.meta("v30"):
        if on():
            cfg.update({"gdrive_mode": "semua", "delete_after_upload": True, "segment_seconds": 60})
            db.set_meta("v30", str(time.time()))


def tick(stop: threading.Event):
    first_time()
    if not db.meta("drive_dikenali"):
        adopt()
        db.set_meta("drive_dikenali", "1")
    if time.time() - state["checked"] > 900:
        make_room(stop)
    empty_bin(stop)
    sync(stop)
    if db.meta("salinan") != time.strftime("%Y-%m-%d") and not stop.is_set():
        try:
            backup_db(stop)
        except ImportError:
            pass   # paket pengunci masih dipasang di belakang layar
    trim_cache()


def loop(stop: threading.Event):
    pause = 20.0
    while not stop.is_set():
        end = time.time() + pause
        while time.time() < end and not wake.is_set():
            if stop.wait(1):
                return
        wake.clear()
        pause = 20.0
        if not on():
            continue
        try:
            tick(stop)
            state.update(error="", why="")
            pause = 1.0 if state["waiting"] else 20.0
        except Exception as e:
            x = drive.explain(e)
            if x.why in ("izin", "hilang"):
                drive.forget()
            if x.why == "penuh":
                state["checked"] = 0.0
            state.update(error=str(x), why=x.why)
            log.warning("Google Drive: %s (%s)", x, type(e).__name__)
            if x.why == "izin":
                warn("izin", "Izin Google Drive habis atau dicabut. Sambungkan lagi di aplikasi: Atur > Google Drive. Rekaman menunggu di laptop sampai tersambung.")
            pause = {"internet": 30.0, "sibuk": 60.0}.get(x.why, 180.0)
