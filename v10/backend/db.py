"""Satu SQLite terpadu untuk CCTV Satpam v10:
- events        : kejadian deteksi (YOLO lokal + ringkasan DeepSeek)
- plates        : database plat nomor dari OCR lokal + perapian DeepSeek
- audit_logs    : jejak audit keamanan setiap aksi Admin/sistem
- camera_health : metrik koneksi & riwayat putus/pulih kamera
- ai_queue      : antrean analisis DeepSeek (tidak pernah menahan deteksi/notifikasi)"""
from __future__ import annotations

import contextlib
import csv
import datetime
import io
import json
import pathlib
import sqlite3
import threading
import time
from .settings import IS_VERCEL, cfg

_lock = threading.Lock()
_initialized_path: pathlib.Path | None = None

SCHEMA_SQL = """
PRAGMA journal_mode=DELETE;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=10000;
PRAGMA temp_store=MEMORY;

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE NOT NULL,
    ts TEXT NOT NULL,
    camera_id TEXT NOT NULL DEFAULT 'kamera-utama',
    label TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'person',
    suspicious INTEGER NOT NULL DEFAULT 0,
    reasons TEXT NOT NULL DEFAULT '[]',
    photo_path TEXT NOT NULL DEFAULT '',
    clip_path TEXT NOT NULL DEFAULT '',
    ai_summary TEXT NOT NULL DEFAULT '',
    ai_risk TEXT NOT NULL DEFAULT 'normal',
    ai_provider TEXT NOT NULL DEFAULT '',
    ai_status TEXT NOT NULL DEFAULT 'pending',
    plate_number TEXT NOT NULL DEFAULT '',
    person_profile TEXT NOT NULL DEFAULT '{}',
    threat_score INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_sus ON events(suspicious, ts DESC);

CREATE TABLE IF NOT EXISTS plates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate TEXT UNIQUE NOT NULL,
    vehicle_type TEXT NOT NULL DEFAULT 'Kendaraan',
    owner_label TEXT NOT NULL DEFAULT '',
    is_known INTEGER NOT NULL DEFAULT 0,
    seen_count INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_photo TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_plates_count ON plates(seen_count DESC, last_seen DESC);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts DESC);

CREATE TABLE IF NOT EXISTS camera_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    state TEXT NOT NULL,
    camera_ip TEXT NOT NULL DEFAULT '',
    fps REAL NOT NULL DEFAULT 0.0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    message TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cam_health_ts ON camera_health(ts DESC);

CREATE TABLE IF NOT EXISTS ai_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ts TEXT NOT NULL,
    event_uid TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'event_summary',
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_queue_status ON ai_queue(status, id ASC);

CREATE TABLE IF NOT EXISTS ptz_presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    onvif_token TEXT NOT NULL DEFAULT '',
    is_home INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS known_faces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Keluarga',
    embedding_json TEXT NOT NULL,
    photo_path TEXT NOT NULL DEFAULT '',
    created_ts TEXT NOT NULL
);
"""


_CORRUPT_MSGS = ("database disk image is malformed", "file is not a database", "database corrupt")
_SALVAGE_TABLES = ("ptz_presets", "known_faces", "plates", "events", "audit_logs")
_salvage_from: dict[str, pathlib.Path] = {}


def _is_corrupt(p: pathlib.Path) -> bool:
    """Pastikan file benar-benar rusak (bukan sekadar terkunci/sibuk) sebelum disingkirkan."""
    try:
        con = sqlite3.connect(str(p), timeout=5.0)
        try:
            return str(con.execute("PRAGMA quick_check(1)").fetchone()[0]).lower() != "ok"
        finally:
            con.close()
    except sqlite3.OperationalError:
        return False
    except sqlite3.DatabaseError:
        return True


def _quarantine_corrupt_db(p: pathlib.Path):
    """Singkirkan database rusak beserta file pendampingnya (diganti nama, tidak pernah dihapus)."""
    global _initialized_path
    tag = f".corrupt_{int(datetime.datetime.now().timestamp())}"
    bak = pathlib.Path(f"{p}{tag}")
    try:
        p.rename(bak)
    except OSError:
        return
    for suf in ("-wal", "-shm", "-journal"):
        side = pathlib.Path(f"{p}{suf}")
        try:
            if side.is_file():
                side.rename(pathlib.Path(f"{bak}{suf}"))
        except OSError:
            pass
    _salvage_from[str(p)] = bak
    _initialized_path = None


def _salvage(con: sqlite3.Connection, bak: pathlib.Path):
    """Selamatkan baris yang masih terbaca (preset, wajah keluarga, plat, kejadian) dari database rusak."""
    try:
        old = sqlite3.connect(str(bak), timeout=5.0)
    except sqlite3.Error:
        return
    try:
        for tbl in _SALVAGE_TABLES:
            try:
                new_cols = {r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}
                cur = old.execute(f"SELECT * FROM {tbl}")
                cols = [c[0] for c in cur.description]
                keep = [i for i, c in enumerate(cols) if c in new_cols]
                sql = f"INSERT OR IGNORE INTO {tbl} ({','.join(cols[i] for i in keep)}) VALUES ({','.join('?' * len(keep))})"
                for row in cur:
                    con.execute(sql, [row[i] for i in keep])
            except sqlite3.DatabaseError:
                continue
    finally:
        old.close()


@contextlib.contextmanager
def _connect(db_path: pathlib.Path | None = None):
    p = db_path or cfg.DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=12.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA busy_timeout=10000")
        yield con
        con.commit()
    except sqlite3.DatabaseError as e:
        try:
            con.rollback()
        except Exception:
            pass
        con.close()
        if any(k in str(e).lower() for k in _CORRUPT_MSGS) and p.is_file() and _is_corrupt(p):
            _quarantine_corrupt_db(p)
        raise
    except BaseException:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            con.close()
        except Exception:
            pass


def init_db(db_path: pathlib.Path | None = None):
    global _initialized_path
    if IS_VERCEL and db_path is None:
        return
    p = db_path or cfg.DB_PATH
    with _lock:
        if _initialized_path == p and p.is_file():
            return
        for attempt in range(3):
            try:
                with _connect(p) as con:
                    con.executescript(SCHEMA_SQL)
                    cols = {r[1] for r in con.execute("PRAGMA table_info(events)").fetchall()}
                    if "person_profile" not in cols:
                        con.execute("ALTER TABLE events ADD COLUMN person_profile TEXT NOT NULL DEFAULT '{}'")
                    if "threat_score" not in cols:
                        con.execute("ALTER TABLE events ADD COLUMN threat_score INTEGER NOT NULL DEFAULT 0")
                    bak = _salvage_from.pop(str(p), None)
                    if bak is not None:
                        _salvage(con, bak)
                _initialized_path = p
                return
            except sqlite3.DatabaseError:
                # File rusak sudah disingkirkan oleh _connect(); selain itu (terkunci/sibuk) cukup coba lagi.
                if attempt == 2:
                    raise
                time.sleep(0.3)


def list_ptz_presets(db_path: pathlib.Path | None = None) -> list[dict]:
    try:
        init_db(db_path)
        with _lock:
            with _connect(db_path) as con:
                rows = con.execute("SELECT * FROM ptz_presets ORDER BY is_home DESC, id ASC").fetchall()
        return [dict(r, is_home=bool(r["is_home"])) for r in rows]
    except Exception:
        return []


def upsert_ptz_preset(name: str, onvif_token: str = "", is_home: bool = False, note: str = "", db_path: pathlib.Path | None = None) -> dict:
    init_db(db_path)
    clean_name = (name or "").strip()[:48]
    ts = now_str()
    with _lock:
        with _connect(db_path) as con:
            if is_home:
                con.execute("UPDATE ptz_presets SET is_home=0")
            row = con.execute("SELECT id FROM ptz_presets WHERE LOWER(name)=LOWER(?)", (clean_name,)).fetchone()
            if row:
                con.execute(
                    "UPDATE ptz_presets SET name=?, onvif_token=COALESCE(NULLIF(?,''), onvif_token), is_home=?, note=?, created_ts=? WHERE id=?",
                    (clean_name, onvif_token, int(is_home), note[:120], ts, row["id"]),
                )
                pid = row["id"]
            else:
                cur = con.execute(
                    "INSERT INTO ptz_presets (name, onvif_token, is_home, note, created_ts) VALUES (?,?,?,?,?)",
                    (clean_name, onvif_token, int(is_home), note[:120], ts),
                )
                pid = cur.lastrowid
            saved = con.execute("SELECT * FROM ptz_presets WHERE id=?", (pid,)).fetchone()
    return dict(saved, is_home=bool(saved["is_home"])) if saved else {}


def get_ptz_preset(preset_id_or_name: int | str, db_path: pathlib.Path | None = None) -> dict | None:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            if isinstance(preset_id_or_name, int) or str(preset_id_or_name).isdigit():
                row = con.execute("SELECT * FROM ptz_presets WHERE id=?", (int(preset_id_or_name),)).fetchone()
            else:
                row = con.execute("SELECT * FROM ptz_presets WHERE LOWER(name)=LOWER(?)", (str(preset_id_or_name).strip(),)).fetchone()
    return dict(row, is_home=bool(row["is_home"])) if row else None


def get_home_preset(db_path: pathlib.Path | None = None) -> dict | None:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            row = con.execute("SELECT * FROM ptz_presets WHERE is_home=1 ORDER BY id ASC LIMIT 1").fetchone()
    return dict(row, is_home=True) if row else None


def delete_ptz_preset(preset_id_or_name: int | str, db_path: pathlib.Path | None = None) -> dict | None:
    found = get_ptz_preset(preset_id_or_name, db_path=db_path)
    if not found:
        return None
    with _lock:
        with _connect(db_path) as con:
            con.execute("DELETE FROM ptz_presets WHERE id=?", (found["id"],))
    return found


def list_known_faces(db_path: pathlib.Path | None = None) -> list[dict]:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            rows = con.execute("SELECT * FROM known_faces ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["embedding"] = json.loads(d.pop("embedding_json", "[]") or "[]")
        except Exception:
            d["embedding"] = []
        out.append(d)
    return out


def add_known_face(name: str, embedding: list[float], role: str = "Keluarga", photo_path: str = "", db_path: pathlib.Path | None = None) -> dict:
    init_db(db_path)
    ts = now_str()
    clean_name = (name or "Keluarga").strip()[:48]
    with _lock:
        with _connect(db_path) as con:
            cur = con.execute(
                "INSERT INTO known_faces (name, role, embedding_json, photo_path, created_ts) VALUES (?,?,?,?,?)",
                (clean_name, (role or "Keluarga")[:32], json.dumps(embedding), photo_path, ts),
            )
            fid = cur.lastrowid
    return {"id": fid, "name": clean_name, "role": role, "photo_path": photo_path, "created_ts": ts}


def delete_known_face(face_id: int, db_path: pathlib.Path | None = None) -> bool:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            cur = con.execute("DELETE FROM known_faces WHERE id=?", (int(face_id),))
            return cur.rowcount > 0


def list_camera_health(limit: int = 30, db_path: pathlib.Path | None = None) -> list[dict]:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            rows = con.execute("SELECT * FROM camera_health ORDER BY id DESC LIMIT ?", (max(1, min(200, int(limit or 30))),)).fetchall()
    return [dict(r) for r in rows]


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def insert_event(
    uid: str,
    label: str,
    category: str = "person",
    suspicious: bool = False,
    reasons: list[str] | None = None,
    photo_path: str = "",
    clip_path: str = "",
    camera_id: str = "kamera-utama",
    plate_number: str = "",
    person_profile: dict | None = None,
    threat_score: int = 0,
    db_path: pathlib.Path | None = None,
) -> dict:
    init_db(db_path)
    ts = now_str()
    rs_json = json.dumps(reasons or [], ensure_ascii=False)
    prof_dict = person_profile if isinstance(person_profile, dict) else {}
    prof_json = json.dumps(prof_dict, ensure_ascii=False)
    t_score = int(threat_score or prof_dict.get("threat_score") or 0)
    with _lock:
        with _connect(db_path) as con:
            con.execute(
                """INSERT OR REPLACE INTO events
                (uid, ts, camera_id, label, category, suspicious, reasons, photo_path, clip_path, plate_number, person_profile, threat_score, ai_status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (uid, ts, camera_id, label, category, int(suspicious), rs_json, photo_path, clip_path, plate_number, prof_json, t_score, "pending"),
            )
    return {
        "uid": uid,
        "ts": ts,
        "label": label,
        "category": category,
        "suspicious": suspicious,
        "reasons": list(reasons or []),
        "plate_number": plate_number,
        "person_profile": prof_dict,
        "threat_score": t_score,
    }


def update_event_ai(
    uid: str,
    summary: str,
    risk: str,
    provider: str,
    status: str = "done",
    person_profile: dict | None = None,
    threat_score: int | None = None,
    db_path: pathlib.Path | None = None,
):
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            if isinstance(person_profile, dict) and person_profile:
                t_sc = int(threat_score if threat_score is not None else (person_profile.get("threat_score") or 0))
                con.execute(
                    "UPDATE events SET ai_summary=?, ai_risk=?, ai_provider=?, ai_status=?, person_profile=?, threat_score=? WHERE uid=?",
                    (summary[:600], risk[:32], provider[:80], status[:24], json.dumps(person_profile, ensure_ascii=False), t_sc, uid),
                )
            else:
                con.execute(
                    "UPDATE events SET ai_summary=?, ai_risk=?, ai_provider=?, ai_status=? WHERE uid=?",
                    (summary[:600], risk[:32], provider[:80], status[:24], uid),
                )


def list_events(
    limit: int = 50,
    suspicious_only: bool = False,
    q: str = "",
    db_path: pathlib.Path | None = None,
    *,
    offset: int = 0,
    category: str = "",
    since: str = "",
    until: str = "",
    max_limit: int = 300,
) -> list[dict]:
    return query_events(
        limit=limit, suspicious_only=suspicious_only, q=q, db_path=db_path, offset=offset,
        category=category, since=since, until=until, max_limit=max_limit,
    )[0]


def query_events(
    limit: int = 50, suspicious_only: bool = False, q: str = "", db_path: pathlib.Path | None = None,
    offset: int = 0, category: str = "", since: str = "", until: str = "", max_limit: int = 300,
) -> tuple[list[dict], int]:
    """Ambil kejadian terbaru + jumlah total yang cocok. since/until: 'YYYY-MM-DD HH:MM:SS' (until eksklusif)."""
    init_db(db_path)
    lim = max(1, min(max_limit, int(limit or 50)))
    clauses = []
    params: list = []
    if suspicious_only:
        clauses.append("suspicious=1")
    if category:
        clauses.append("category=?")
        params.append(category)
    if since:
        clauses.append("ts >= ?")
        params.append(since)
    if until:
        clauses.append("ts < ?")
        params.append(until)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(label LIKE ? OR ai_summary LIKE ? OR plate_number LIKE ? OR reasons LIKE ? OR person_profile LIKE ?)")
        params.extend([like, like, like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with _lock:
        with _connect(db_path) as con:
            total = int(con.execute(f"SELECT COUNT(*) FROM events {where}", params).fetchone()[0])
            rows = con.execute(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ? OFFSET ?", [*params, lim, max(0, int(offset))]).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["reasons"] = json.loads(d.get("reasons") or "[]")
        except Exception:
            d["reasons"] = []
        try:
            pp = json.loads(d.get("person_profile") or "{}")
            d["person_profile"] = pp if isinstance(pp, dict) else {}
        except Exception:
            d["person_profile"] = {}
        d["threat_score"] = int(d.get("threat_score") or d["person_profile"].get("threat_score") or 0)
        d["suspicious"] = bool(d.get("suspicious"))
        out.append(d)
    return out, total


def set_event_plate(uid: str, plate: str, db_path: pathlib.Path | None = None):
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            con.execute("UPDATE events SET plate_number=? WHERE uid=?", (plate, uid))


def upsert_plate(plate: str, vehicle_type: str = "Kendaraan", photo_path: str = "", db_path: pathlib.Path | None = None):
    if not plate:
        return
    init_db(db_path)
    ts = now_str()
    with _lock:
        with _connect(db_path) as con:
            row = con.execute("SELECT id, seen_count FROM plates WHERE plate=?", (plate,)).fetchone()
            if row:
                con.execute(
                    "UPDATE plates SET seen_count=seen_count+1, last_seen=?, vehicle_type=COALESCE(NULLIF(?,''), vehicle_type), last_photo=COALESCE(NULLIF(?,''), last_photo) WHERE id=?",
                    (ts, vehicle_type, photo_path, row["id"]),
                )
            else:
                con.execute(
                    "INSERT INTO plates (plate, vehicle_type, seen_count, first_seen, last_seen, last_photo) VALUES (?,?,1,?,?,?)",
                    (plate, vehicle_type or "Kendaraan", ts, ts, photo_path),
                )


def list_plates(limit: int = 100, db_path: pathlib.Path | None = None) -> list[dict]:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            rows = con.execute("SELECT * FROM plates ORDER BY seen_count DESC, last_seen DESC LIMIT ?", (max(1, min(300, limit)),)).fetchall()
    return [dict(r) for r in rows]


def record_audit(actor: str, role: str, action: str, detail: str = "", ip: str = "", db_path: pathlib.Path | None = None):
    if IS_VERCEL and db_path is None:
        return
    try:
        init_db(db_path)
        with _lock:
            with _connect(db_path) as con:
                con.execute(
                    "INSERT INTO audit_logs (ts, actor, role, action, detail, ip) VALUES (?,?,?,?,?,?)",
                    (now_str(), actor[:120], role[:32], action[:64], detail[:400], ip[:64]),
                )
    except Exception:
        pass


def list_audit(limit: int = 80, db_path: pathlib.Path | None = None) -> list[dict]:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            rows = con.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (max(1, min(500, limit)),)).fetchall()
    return [dict(r) for r in rows]


def compute_analytics(days: int = 7, db_path: pathlib.Path | None = None) -> dict:
    """Ringkas statistik kejadian 7 hari & distribusi per jam untuk grafik Analitik."""
    init_db(db_path)
    since = (datetime.datetime.now() - datetime.timedelta(days=max(1, days))).strftime("%Y-%m-%d 00:00:00")
    by_day: dict[str, dict[str, int]] = {}
    by_hour = [0] * 24
    by_hour_sus = [0] * 24
    by_cat: dict[str, int] = {}
    total = suspicious = 0
    with _lock:
        with _connect(db_path) as con:
            rows = con.execute("SELECT ts, suspicious, category FROM events WHERE ts >= ?", (since,)).fetchall()
    for r in rows:
        total += 1
        is_sus = bool(r["suspicious"])
        if is_sus:
            suspicious += 1
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
        ts = str(r["ts"] or "")
        day = ts[:10]
        if day:
            slot = by_day.setdefault(day, {"total": 0, "suspicious": 0})
            slot["total"] += 1
            if is_sus:
                slot["suspicious"] += 1
        if len(ts) >= 13 and ts[11:13].isdigit():
            hr = int(ts[11:13])
            if 0 <= hr <= 23:
                by_hour[hr] += 1
                by_hour_sus[hr] += int(is_sus)
    daily = [{"day": k, "total": v["total"], "suspicious": v["suspicious"]} for k, v in sorted(by_day.items())]
    return {"total": total, "suspicious": suspicious, "daily": daily, "hourly": by_hour, "hourly_suspicious": by_hour_sus, "by_category": by_cat}


def export_audit_csv(limit: int = 500, db_path: pathlib.Path | None = None) -> bytes:
    rows = list_audit(limit=limit, db_path=db_path)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ID", "Waktu", "Akun", "Role", "Aksi", "Detail", "IP"])
    for r in rows:
        w.writerow([r["id"], r["ts"], r["actor"], r["role"], r["action"], r["detail"], r["ip"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def record_camera_health(state: str, camera_ip: str = "", fps: float = 0.0, latency_ms: float = 0.0, message: str = "", db_path: pathlib.Path | None = None):
    if IS_VERCEL and db_path is None:
        return
    try:
        init_db(db_path)
        with _lock:
            with _connect(db_path) as con:
                con.execute(
                    "INSERT INTO camera_health (ts, state, camera_ip, fps, latency_ms, message) VALUES (?,?,?,?,?,?)",
                    (now_str(), state[:32], camera_ip[:64], float(fps), float(latency_ms), message[:300]),
                )
                con.execute("DELETE FROM camera_health WHERE id NOT IN (SELECT id FROM camera_health ORDER BY id DESC LIMIT 2000)")
    except Exception:
        pass


def enqueue_ai(event_uid: str, payload: dict, kind: str = "event_summary", db_path: pathlib.Path | None = None):
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            con.execute(
                "INSERT INTO ai_queue (created_ts, event_uid, kind, payload_json, status) VALUES (?,?,?,?,'queued')",
                (now_str(), event_uid, kind, json.dumps(payload, ensure_ascii=False)),
            )


def pop_ai_job(db_path: pathlib.Path | None = None) -> dict | None:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            row = con.execute("SELECT * FROM ai_queue WHERE status='queued' ORDER BY id ASC LIMIT 1").fetchone()
            if not row:
                return None
            con.execute("UPDATE ai_queue SET status='running', attempts=attempts+1 WHERE id=?", (row["id"],))
            d = dict(row)
            d["payload"] = json.loads(d["payload_json"])
            return d


def requeue_stuck_ai_jobs(max_attempts: int = 3, max_age_hours: int = 24, db_path: pathlib.Path | None = None) -> int:
    """Saat server baru hidup: lanjutkan analisis yang terputus di tengah jalan, lewati yang sudah basi."""
    init_db(db_path)
    oldest = (datetime.datetime.now() - datetime.timedelta(hours=max_age_hours)).strftime("%Y-%m-%d %H:%M:%S")
    with _lock:
        with _connect(db_path) as con:
            con.execute(
                "UPDATE ai_queue SET status='failed', last_error='kedaluwarsa' WHERE status IN ('queued','running') AND (created_ts < ? OR (status='running' AND attempts >= ?))",
                (oldest, max_attempts),
            )
            return con.execute("UPDATE ai_queue SET status='queued' WHERE status='running'").rowcount


def prune_history(motion_days: int = 90, queue_days: int = 3, audit_keep: int = 20000, db_path: pathlib.Path | None = None) -> int:
    """Jaga database tetap kecil: buang antrean AI selesai, audit sangat lama, dan log 'Gerakan' biasa yang sudah lama."""
    init_db(db_path)
    now = datetime.datetime.now()
    old_q = (now - datetime.timedelta(days=queue_days)).strftime("%Y-%m-%d %H:%M:%S")
    old_m = (now - datetime.timedelta(days=motion_days)).strftime("%Y-%m-%d %H:%M:%S")
    with _lock:
        with _connect(db_path) as con:
            n = con.execute("DELETE FROM ai_queue WHERE status IN ('done','failed') AND created_ts < ?", (old_q,)).rowcount
            n += con.execute("DELETE FROM events WHERE category='motion' AND suspicious=0 AND ts < ?", (old_m,)).rowcount
            n += con.execute("DELETE FROM audit_logs WHERE id <= (SELECT MAX(id) FROM audit_logs) - ?", (audit_keep,)).rowcount
    return n


def suspicious_uids(limit: int = 2000, db_path: pathlib.Path | None = None) -> set[str]:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            return {r["uid"] for r in con.execute("SELECT uid FROM events WHERE suspicious=1 ORDER BY id DESC LIMIT ?", (limit,))}


def delete_event(uid: str, db_path: pathlib.Path | None = None) -> dict | None:
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            row = con.execute("SELECT * FROM events WHERE uid=?", (uid,)).fetchone()
            if not row:
                return None
            con.execute("DELETE FROM events WHERE uid=?", (uid,))
            con.execute("DELETE FROM ai_queue WHERE event_uid=?", (uid,))
    return dict(row)


def finish_ai_job(job_id: int, ok: bool, error: str = "", db_path: pathlib.Path | None = None):
    init_db(db_path)
    with _lock:
        with _connect(db_path) as con:
            con.execute(
                "UPDATE ai_queue SET status=?, last_error=? WHERE id=?",
                ("done" if ok else "failed", error[:300], job_id),
            )
