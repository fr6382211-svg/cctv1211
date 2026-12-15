"""Enterprise Security Audit Trail (SQLite lokal, aman di Windows & Vercel).
Mencatat setiap aksi penting Admin/Sistem (login, ubah pengaturan, PTZ, sync Drive,
ubah hak akses, revisi API Key) untuk transparansi dan keamanan skala besar."""
import csv
import datetime
import io
import pathlib
import sqlite3
import threading
import config as C

_lock = threading.Lock()
_inited = False


def _db_path() -> pathlib.Path:
    return C.DATA / "audit.db"


def _conn() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=8.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    global _inited
    if _inited or C.IS_VERCEL:
        return
    with _lock:
        if _inited:
            return
        try:
            with _conn() as con:
                con.execute(
                    """CREATE TABLE IF NOT EXISTS audit_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts TEXT NOT NULL,
                        actor TEXT NOT NULL,
                        role TEXT NOT NULL,
                        action TEXT NOT NULL,
                        detail TEXT NOT NULL,
                        ip TEXT NOT NULL DEFAULT ''
                    )"""
                )
                con.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts DESC)")
            _inited = True
        except Exception:
            pass


def record(actor: str, role: str, action: str, detail: str = "", ip: str = ""):
    """Catat satu entri log audit keamanan (non-blocking, tidak pernah melempar error ke caller)."""
    if C.IS_VERCEL:
        return
    try:
        init_db()
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with _lock:
            with _conn() as con:
                con.execute(
                    "INSERT INTO audit_logs (ts, actor, role, action, detail, ip) VALUES (?,?,?,?,?,?)",
                    (ts, (actor or "system")[:120], (role or "system")[:32], (action or "event")[:64], (detail or "")[:400], (ip or "")[:64]),
                )
                con.execute("DELETE FROM audit_logs WHERE id NOT IN (SELECT id FROM audit_logs ORDER BY id DESC LIMIT 5000)")
    except Exception:
        pass


def list_logs(limit: int = 80, action: str = "") -> list[dict]:
    if C.IS_VERCEL:
        return []
    try:
        init_db()
        lim = max(1, min(500, int(limit or 80)))
        with _lock:
            with _conn() as con:
                if action.strip():
                    rows = con.execute(
                        "SELECT id, ts, actor, role, action, detail, ip FROM audit_logs WHERE action=? ORDER BY id DESC LIMIT ?",
                        (action.strip(), lim),
                    ).fetchall()
                else:
                    rows = con.execute(
                        "SELECT id, ts, actor, role, action, detail, ip FROM audit_logs ORDER BY id DESC LIMIT ?",
                        (lim,),
                    ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def export_csv(limit: int = 500) -> bytes:
    rows = list_logs(limit=limit)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ID", "Waktu", "Akun", "Role", "Aksi", "Detail", "IP"])
    for r in rows:
        w.writerow([r["id"], r["ts"], r["actor"], r["role"], r["action"], r["detail"], r["ip"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
