"""Integrasi database lokal (SQLite) + Supabase (PostgreSQL, Storage, Auth JWT/JWKS)."""
import hashlib
import json
import pathlib
import sqlite3
import threading
import time
import urllib.parse
import httpx
import config as C

_db_lock = threading.Lock()
_jwt_cache: dict[str, tuple[float, dict]] = {}
_jwk_client = {"url": "", "client": None}
_schema_state = {"ok": None, "bucket_ok": None, "err": ""}
_last_cam_push = 0.0


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(C.DATA / "cctv.db"), timeout=10, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    return c


def init_local_db():
    with _db_lock:
        with _conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS events (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  local_uid TEXT UNIQUE NOT NULL,
                  camera_id TEXT NOT NULL,
                  detected_at TEXT NOT NULL,
                  category TEXT NOT NULL,
                  label TEXT NOT NULL,
                  confidence REAL NOT NULL DEFAULT 0,
                  colors_json TEXT NOT NULL DEFAULT '[]',
                  suspicious INTEGER NOT NULL DEFAULT 0,
                  reasons_json TEXT NOT NULL DEFAULT '[]',
                  est_height_cm INTEGER,
                  ai_summary TEXT NOT NULL DEFAULT '',
                  ai_age_range TEXT NOT NULL DEFAULT '',
                  photo_path TEXT NOT NULL DEFAULT '',
                  clip_path TEXT NOT NULL DEFAULT '',
                  local_photo TEXT NOT NULL DEFAULT '',
                  local_clip TEXT NOT NULL DEFAULT '',
                  synced INTEGER NOT NULL DEFAULT 0
                )
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_ev_dt ON events(detected_at DESC)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_ev_cat ON events(category)")


init_local_db()


def _http() -> httpx.Client:
    return httpx.Client(timeout=15.0)


def _rest_headers(extra: dict | None = None) -> dict:
    h = {"apikey": C.SUPABASE_SECRET_KEY, "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def _admin_headers(extra: dict | None = None) -> dict:
    h = {"apikey": C.SUPABASE_SECRET_KEY, "Authorization": f"Bearer {C.SUPABASE_SECRET_KEY}"}
    if extra:
        h.update(extra)
    return h


def ensure_bucket() -> bool:
    if not C.has_supabase():
        return False
    if _schema_state["bucket_ok"]:
        return True
    try:
        with _http() as cl:
            r = cl.get(f"{C.SUPABASE_URL}/storage/v1/bucket/{C.SUPABASE_BUCKET}", headers=_admin_headers())
            if r.status_code == 200:
                _schema_state["bucket_ok"] = True
                return True
            r2 = cl.post(
                f"{C.SUPABASE_URL}/storage/v1/bucket",
                headers=_admin_headers({"Content-Type": "application/json"}),
                json={"id": C.SUPABASE_BUCKET, "name": C.SUPABASE_BUCKET, "public": False},
            )
            _schema_state["bucket_ok"] = r2.status_code in (200, 201, 409)
            return bool(_schema_state["bucket_ok"])
    except Exception as e:
        _schema_state["err"] = str(e)
        return False


def upload_media(local_path: pathlib.Path, remote_path: str, content_type: str) -> str:
    if not (C.has_supabase() and local_path.is_file() and ensure_bucket()):
        return ""
    try:
        data = local_path.read_bytes()
        url = f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}/{remote_path}"
        with httpx.Client(timeout=30.0) as cl:
            r = cl.post(url, headers=_admin_headers({"Content-Type": content_type, "x-upsert": "true"}), content=data)
            if r.status_code in (200, 201):
                return remote_path
            print("supabase upload gagal:", r.status_code, r.text[:160], flush=True)
    except Exception as e:
        print("supabase upload error:", e, flush=True)
    return ""


def signed_urls(paths: list[str], expires_in: int = 3600) -> dict[str, str]:
    clean = [p for p in paths if p]
    if not (clean and C.has_supabase()):
        return {}
    try:
        with _http() as cl:
            r = cl.post(
                f"{C.SUPABASE_URL}/storage/v1/object/sign/{C.SUPABASE_BUCKET}",
                headers=_admin_headers({"Content-Type": "application/json"}),
                json={"expiresIn": expires_in, "paths": clean},
            )
            if r.status_code == 200:
                out = {}
                for item in r.json():
                    p = item.get("path")
                    s = item.get("signedURL") or item.get("signedUrl")
                    if p and s:
                        out[p] = s if s.startswith("http") else f"{C.SUPABASE_URL}/storage/v1{s}"
                return out
    except Exception:
        pass
    return {}


def _sync_row_to_supabase(row: dict) -> bool:
    if not C.has_supabase():
        return False
    payload = {
        "local_uid": row["local_uid"],
        "camera_id": row["camera_id"],
        "detected_at": row["detected_at"],
        "category": row["category"],
        "label": row["label"],
        "confidence": row["confidence"],
        "colors": json.loads(row["colors_json"]),
        "suspicious": bool(row["suspicious"]),
        "suspicious_reasons": json.loads(row["reasons_json"]),
        "est_height_cm": row["est_height_cm"],
        "ai_summary": row["ai_summary"],
        "ai_age_range": row["ai_age_range"],
        "photo_path": row["photo_path"],
        "clip_path": row["clip_path"],
        "local_photo": row["local_photo"],
        "local_clip": row["local_clip"],
    }
    try:
        with _http() as cl:
            r = cl.post(
                f"{C.SUPABASE_URL}/rest/v1/events?on_conflict=local_uid",
                headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                json=payload,
            )
            if r.status_code in (200, 201, 204):
                _schema_state["ok"] = True
                _schema_state["err"] = ""
                return True
            if r.status_code == 404 or "PGRST205" in r.text:
                if _schema_state["ok"] is not False:
                    print("[supabase] Tabel belum dibuat. Jalankan supabase_schema.sql di SQL Editor.", flush=True)
                _schema_state["ok"] = False
                _schema_state["err"] = "Tabel SQL Supabase belum dijalankan (supabase_schema.sql)."
            else:
                _schema_state["err"] = f"HTTP {r.status_code}: {r.text[:120]}"
    except Exception as e:
        _schema_state["err"] = str(e)
    return False


def record_event(
    local_uid: str,
    detected_at: str,
    category: str,
    label: str,
    confidence: float,
    colors: list[str],
    suspicious: bool,
    reasons: list[str],
    est_height_cm: int | None,
    local_photo: str = "",
    upload_photo: bool = False,
) -> str:
    photo_remote = ""
    if upload_photo and local_photo:
        p = C.DATA / "foto" / local_photo
        photo_remote = upload_media(p, f"photos/{local_photo}", "image/jpeg")

    row = {
        "local_uid": local_uid,
        "camera_id": C.CAMERA_ID,
        "detected_at": detected_at,
        "category": category,
        "label": label,
        "confidence": round(float(confidence), 3),
        "colors_json": json.dumps(colors, ensure_ascii=False),
        "suspicious": 1 if suspicious else 0,
        "reasons_json": json.dumps(reasons, ensure_ascii=False),
        "est_height_cm": est_height_cm,
        "ai_summary": "",
        "ai_age_range": "",
        "photo_path": photo_remote,
        "clip_path": "",
        "local_photo": local_photo,
        "local_clip": "",
        "synced": 0,
    }
    synced = 1 if _sync_row_to_supabase(row) else 0
    row["synced"] = synced
    with _db_lock:
        with _conn() as c:
            c.execute("""
                INSERT OR REPLACE INTO events
                (local_uid,camera_id,detected_at,category,label,confidence,colors_json,suspicious,reasons_json,
                 est_height_cm,ai_summary,ai_age_range,photo_path,clip_path,local_photo,local_clip,synced)
                VALUES (:local_uid,:camera_id,:detected_at,:category,:label,:confidence,:colors_json,:suspicious,:reasons_json,
                        :est_height_cm,:ai_summary,:ai_age_range,:photo_path,:clip_path,:local_photo,:local_clip,:synced)
            """, row)
    return local_uid


def update_event_ai(local_uid: str, ai_summary: str, ai_age_range: str):
    with _db_lock:
        with _conn() as c:
            c.execute("UPDATE events SET ai_summary=?, ai_age_range=?, synced=0 WHERE local_uid=?",
                      (ai_summary, ai_age_range, local_uid))
            r = c.execute("SELECT * FROM events WHERE local_uid=?", (local_uid,)).fetchone()
    if r and _sync_row_to_supabase(dict(r)):
        with _db_lock:
            with _conn() as c:
                c.execute("UPDATE events SET synced=1 WHERE local_uid=?", (local_uid,))


def update_event_clip(local_uid: str, clip_name: str, upload_clip: bool = True):
    clip_remote = ""
    if upload_clip and clip_name:
        p = C.DATA / "klip" / clip_name
        clip_remote = upload_media(p, f"clips/{clip_name}", "video/mp4")
    with _db_lock:
        with _conn() as c:
            c.execute("UPDATE events SET local_clip=?, clip_path=?, synced=0 WHERE local_uid=?",
                      (clip_name, clip_remote, local_uid))
            r = c.execute("SELECT * FROM events WHERE local_uid=?", (local_uid,)).fetchone()
    if r and _sync_row_to_supabase(dict(r)):
        with _db_lock:
            with _conn() as c:
                c.execute("UPDATE events SET synced=1 WHERE local_uid=?", (local_uid,))


def query_events(category: str = "", suspicious_only: bool = False, date: str = "", offset: int = 0, limit: int = 50):
    where, params = [], []
    if category in ("person", "animal", "vehicle"):
        where.append("category=?")
        params.append(category)
    if suspicious_only:
        where.append("suspicious=1")
    if date:
        where.append("detected_at LIKE ?")
        params.append(f"{date}%")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    with _db_lock:
        with _conn() as c:
            total = c.execute(f"SELECT COUNT(*) FROM events {clause}", params).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM events {clause} ORDER BY detected_at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()

    items = []
    need_sign = []
    for r in rows:
        d = dict(r)
        has_local_photo = bool(d["local_photo"] and (C.DATA / "foto" / d["local_photo"]).is_file())
        has_local_clip = bool(d["local_clip"] and (C.DATA / "klip" / d["local_clip"]).is_file())
        if not has_local_photo and d["photo_path"]:
            need_sign.append(d["photo_path"])
        if not has_local_clip and d["clip_path"]:
            need_sign.append(d["clip_path"])
        items.append({
            "uid": d["local_uid"],
            "detected_at": d["detected_at"],
            "category": d["category"],
            "label": d["label"],
            "confidence": d["confidence"],
            "colors": json.loads(d["colors_json"]),
            "suspicious": bool(d["suspicious"]),
            "reasons": json.loads(d["reasons_json"]),
            "est_height_cm": d["est_height_cm"],
            "ai_summary": d["ai_summary"],
            "ai_age_range": d["ai_age_range"],
            "local_photo": d["local_photo"] if has_local_photo else "",
            "local_clip": d["local_clip"] if has_local_clip else "",
            "photo_path": d["photo_path"],
            "clip_path": d["clip_path"],
            "synced": bool(d["synced"]),
        })
    signed = signed_urls(need_sign) if need_sign else {}
    for it in items:
        it["photo_url"] = (f"/files/foto/{urllib.parse.quote(it['local_photo'])}" if it["local_photo"]
                           else signed.get(it["photo_path"], ""))
        it["clip_url"] = (f"/files/klip/{urllib.parse.quote(it['local_clip'])}" if it["local_clip"]
                          else signed.get(it["clip_path"], ""))
    return {"items": items, "total": total, "has_more": offset + len(items) < total}


def delete_event(local_uid: str):
    with _db_lock:
        with _conn() as c:
            r = c.execute("SELECT photo_path, clip_path FROM events WHERE local_uid=?", (local_uid,)).fetchone()
            c.execute("DELETE FROM events WHERE local_uid=?", (local_uid,))
    if C.has_supabase():
        try:
            with _http() as cl:
                cl.delete(f"{C.SUPABASE_URL}/rest/v1/events?local_uid=eq.{urllib.parse.quote(local_uid)}",
                          headers=_rest_headers())
                if r:
                    paths = [p for p in (r["photo_path"], r["clip_path"]) if p]
                    if paths:
                        cl.request("DELETE", f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}",
                                   headers=_admin_headers({"Content-Type": "application/json"}), json={"prefixes": paths})
        except Exception:
            pass


def upsert_camera_heartbeat(stream_ok: bool, recording: bool, detector_ok: bool, fps: float, free_gb: float, total_gb: float):
    global _last_cam_push
    now = time.time()
    if not C.has_supabase() or now - _last_cam_push < 30:
        return
    _last_cam_push = now
    try:
        with _http() as cl:
            r = cl.post(
                f"{C.SUPABASE_URL}/rest/v1/cameras?on_conflict=id",
                headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                json={
                    "id": C.CAMERA_ID, "name": "Kamera Utama",
                    "stream_ok": stream_ok, "recording": recording, "detector_ok": detector_ok,
                    "fps": round(fps, 1), "disk_free_gb": free_gb, "disk_total_gb": total_gb,
                    "last_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                },
            )
            if r.status_code in (200, 201, 204):
                _schema_state["ok"] = True
            elif r.status_code == 404 or "PGRST205" in r.text:
                _schema_state["ok"] = False
                _schema_state["err"] = "Tabel SQL Supabase belum dijalankan (supabase_schema.sql)."
    except Exception as e:
        _schema_state["err"] = str(e)


def sync_settings_cloud(cfg: dict):
    if not C.has_supabase():
        return
    try:
        with _http() as cl:
            cl.post(
                f"{C.SUPABASE_URL}/rest/v1/settings?on_conflict=camera_id",
                headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                json={"camera_id": C.CAMERA_ID, "config": cfg,
                      "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            )
    except Exception:
        pass


def supabase_status() -> dict:
    if not C.has_supabase():
        return {"configured": False, "schema_ready": False, "bucket_ready": False, "error": ""}
    if _schema_state["ok"] is None:
        try:
            with _http() as cl:
                r = cl.get(f"{C.SUPABASE_URL}/rest/v1/events?select=id&limit=1", headers=_rest_headers())
                _schema_state["ok"] = r.status_code == 200
                if not _schema_state["ok"]:
                    _schema_state["err"] = "Tabel SQL belum dibuat di Supabase."
        except Exception as e:
            _schema_state["ok"] = False
            _schema_state["err"] = str(e)
    ensure_bucket()
    return {
        "configured": True,
        "schema_ready": bool(_schema_state["ok"]),
        "bucket_ready": bool(_schema_state["bucket_ok"]),
        "error": _schema_state["err"],
    }


# ---------- Supabase Auth ----------
def _auth_user_count() -> int:
    if not C.has_supabase():
        return 0
    try:
        with _http() as cl:
            r = cl.get(f"{C.SUPABASE_URL}/auth/v1/admin/users?page=1&per_page=5", headers=_admin_headers())
            if r.status_code == 200:
                return len(r.json().get("users", []))
    except Exception:
        pass
    return 0


def needs_admin_bootstrap() -> bool:
    return C.has_supabase() and not C.ADMIN_EMAIL and _auth_user_count() == 0


def bootstrap_admin(email: str, password: str) -> dict:
    email = email.strip().lower()
    if not C.has_supabase():
        raise ValueError("Supabase belum dikonfigurasi.")
    if not needs_admin_bootstrap():
        raise PermissionError("Akun admin sudah terdaftar, silakan login.")
    if "@" not in email or len(password) < 6:
        raise ValueError("Masukkan email valid dan password minimal 6 karakter.")
    with _http() as cl:
        r = cl.post(
            f"{C.SUPABASE_URL}/auth/v1/admin/users",
            headers=_admin_headers({"Content-Type": "application/json"}),
            json={"email": email, "password": password, "email_confirm": True},
        )
        if r.status_code not in (200, 201):
            raise ValueError(r.json().get("msg") or r.json().get("message") or "Gagal membuat akun admin.")
    C.update_env({"ADMIN_EMAIL": email})
    return sign_in(email, password)


def sign_in(email: str, password: str) -> dict:
    email = email.strip().lower()
    if C.ADMIN_EMAIL and email != C.ADMIN_EMAIL:
        raise PermissionError("Email ini tidak terdaftar sebagai pemilik CCTV.")
    with _http() as cl:
        r = cl.post(
            f"{C.SUPABASE_URL}/auth/v1/token?grant_type=password",
            headers={"apikey": C.SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"},
            json={"email": email, "password": password},
        )
    if r.status_code != 200:
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        raise PermissionError(data.get("error_description") or data.get("msg") or "Email atau password salah.")
    data = r.json()
    if not C.ADMIN_EMAIL:
        C.update_env({"ADMIN_EMAIL": email})
    return data


def refresh_session(refresh_token: str) -> dict | None:
    if not (C.has_supabase() and refresh_token):
        return None
    try:
        with _http() as cl:
            r = cl.post(
                f"{C.SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
                headers={"apikey": C.SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"},
                json={"refresh_token": refresh_token},
            )
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def verify_jwt(token: str) -> dict | None:
    if not (token and C.has_supabase()):
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    cached = _jwt_cache.get(key)
    if cached and cached[0] > now:
        return cached[1]

    claims = None
    try:
        import jwt
        if _jwk_client["url"] != C.SUPABASE_JWKS_URL or _jwk_client["client"] is None:
            _jwk_client["url"] = C.SUPABASE_JWKS_URL
            _jwk_client["client"] = jwt.PyJWKClient(C.SUPABASE_JWKS_URL, cache_keys=True)
        signing = _jwk_client["client"].get_signing_key_from_jwt(token)
        claims = jwt.decode(token, signing.key, algorithms=["ES256", "RS256"], audience="authenticated")
    except Exception:
        try:
            with _http() as cl:
                r = cl.get(
                    f"{C.SUPABASE_URL}/auth/v1/user",
                    headers={"apikey": C.SUPABASE_PUBLISHABLE_KEY, "Authorization": f"Bearer {token}"},
                )
            if r.status_code == 200:
                u = r.json()
                claims = {"sub": u.get("id"), "email": u.get("email"), "exp": now + 60}
        except Exception:
            claims = None

    if not claims:
        return None
    email = (claims.get("email") or "").lower()
    if C.ADMIN_EMAIL and email != C.ADMIN_EMAIL:
        return None
    exp = min(float(claims.get("exp") or now + 60), now + 60)
    _jwt_cache[key] = (exp, claims)
    return claims
