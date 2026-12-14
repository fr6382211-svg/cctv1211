"""Integrasi database lokal (SQLite) + Supabase (PostgreSQL, Storage, Auth JWT/JWKS)."""
import collections
import contextvars
import csv
import hashlib
import io
import json
import pathlib
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
import httpx
import config as C

current_user_token: contextvars.ContextVar[str] = contextvars.ContextVar("cctv_jwt", default="")
_db_lock = threading.Lock()
_jwt_cache: dict[str, tuple[float, dict]] = {}
_jwk_client = {"url": "", "client": None}
_schema_state = {"ok": None, "bucket_ok": None, "err": "", "t": 0.0}
_admin_cache = {"t": 0.0, "email": ""}
_tunnel_cache = {"t": 0.0, "url": "", "key": ""}
_last_cam_push = 0.0
_last_cfg_sync = ""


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


if not C.IS_VERCEL:
    init_local_db()


def _http() -> httpx.Client:
    return httpx.Client(timeout=15.0)


def _rest_headers(extra: dict | None = None) -> dict:
    if C.SUPABASE_SECRET_KEY:
        h = {"apikey": C.SUPABASE_SECRET_KEY, "Content-Type": "application/json"}
    else:
        h = {"apikey": C.SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"}
        tok = current_user_token.get()
        if tok:
            h["Authorization"] = f"Bearer {tok}"
    if extra:
        h.update(extra)
    return h


def _admin_headers(extra: dict | None = None) -> dict:
    if C.SUPABASE_SECRET_KEY:
        h = {"apikey": C.SUPABASE_SECRET_KEY, "Authorization": f"Bearer {C.SUPABASE_SECRET_KEY}"}
    else:
        h = {"apikey": C.SUPABASE_PUBLISHABLE_KEY}
        tok = current_user_token.get()
        if tok:
            h["Authorization"] = f"Bearer {tok}"
    if extra:
        h.update(extra)
    return h


def ensure_bucket() -> bool:
    if not C.has_supabase():
        return False
    if not C.SUPABASE_SECRET_KEY:
        return True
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


def upload_bytes(data: bytes, remote_path: str, content_type: str) -> str:
    if not (C.has_supabase() and data and ensure_bucket()):
        return ""
    try:
        url = f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}/{remote_path}"
        with httpx.Client(timeout=30.0) as cl:
            r = cl.post(url, headers=_admin_headers({"Content-Type": content_type, "x-upsert": "true"}), content=data)
            if r.status_code in (200, 201):
                return remote_path
            print("supabase upload gagal:", r.status_code, r.text[:160], flush=True)
    except Exception as e:
        print("supabase upload error:", e, flush=True)
    return ""


def upload_media(local_path: pathlib.Path, remote_path: str, content_type: str) -> str:
    if not local_path.is_file():
        return ""
    return upload_bytes(local_path.read_bytes(), remote_path, content_type)


def fetch_live_bytes() -> bytes | None:
    if not C.has_supabase():
        return None
    try:
        url = f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}/live/latest.jpg"
        with _http() as cl:
            r = cl.get(url, headers=_admin_headers())
            if r.status_code == 200 and r.content:
                return r.content
    except Exception:
        pass
    return None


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
    camera_id: str = "",
) -> str:
    photo_remote = ""
    if upload_photo and local_photo:
        p = C.DATA / "foto" / local_photo
        photo_remote = upload_media(p, f"photos/{local_photo}", "image/jpeg")

    row = {
        "local_uid": local_uid,
        "camera_id": camera_id or C.CAMERA_ID,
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
    if not C.IS_VERCEL:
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
    if C.IS_VERCEL:
        return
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
    if C.IS_VERCEL:
        return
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


def _row_matches_tokens(d: dict, tokens: list[str]) -> bool:
    if not tokens:
        return True
    colors = d.get("colors") if isinstance(d.get("colors"), list) else []
    reasons = d.get("suspicious_reasons") if isinstance(d.get("suspicious_reasons"), list) else []
    blob = " ".join([
        str(d.get("label") or ""),
        str(d.get("category") or ""),
        " ".join(str(x) for x in colors),
        " ".join(str(x) for x in reasons),
        str(d.get("ai_summary") or ""),
        str(d.get("ai_age_range") or ""),
        "mencurigakan" if d.get("suspicious") else "",
    ]).lower()
    return all(t in blob for t in tokens)


def query_cloud_events(category: str = "", suspicious_only: bool = False, date: str = "", offset: int = 0, limit: int = 50, require_media: str = "", q: str = "", camera_id: str = ""):
    if not C.has_supabase():
        return {"items": [], "total": 0, "has_more": False}
    tokens = [t for t in q.strip().lower().split() if t]
    params = [("order", "detected_at.desc")]
    if tokens:
        params.append(("limit", "500"))
    else:
        params.extend([("limit", str(limit)), ("offset", str(offset))])
    if camera_id:
        params.append(("camera_id", f"eq.{camera_id}"))
    if category in ("person", "animal", "vehicle"):
        params.append(("category", f"eq.{category}"))
    if suspicious_only:
        params.append(("suspicious", "eq.true"))
    if require_media == "photo":
        params.append(("photo_path", "neq."))
    elif require_media == "clip":
        params.append(("clip_path", "neq."))
    if date:
        dt0 = datetime.strptime(date, "%Y-%m-%d")
        dt1 = dt0 + timedelta(days=1)
        params.append(("detected_at", f"gte.{dt0.strftime('%Y-%m-%d')}T00:00:00+07:00"))
        params.append(("detected_at", f"lt.{dt1.strftime('%Y-%m-%d')}T00:00:00+07:00"))
    try:
        with _http() as cl:
            r = cl.get(
                f"{C.SUPABASE_URL}/rest/v1/events",
                headers=_rest_headers({"Prefer": "count=exact"}),
                params=params,
            )
        if r.status_code != 200:
            return {"items": [], "total": 0, "has_more": False}
        rows = r.json()
        if tokens:
            rows = [d for d in rows if _row_matches_tokens(d, tokens)]
            total = len(rows)
            rows = rows[offset:offset + limit]
        else:
            cr = r.headers.get("content-range", "")
            total = int(cr.split("/")[-1]) if "/" in cr and cr.split("/")[-1].isdigit() else len(rows)
    except Exception:
        return {"items": [], "total": 0, "has_more": False}

    need_sign = [p for row in rows for p in (row.get("photo_path"), row.get("clip_path")) if p]
    signed = signed_urls(need_sign) if need_sign else {}
    items = []
    for d in rows:
        items.append({
            "uid": d.get("local_uid", ""),
            "camera_id": d.get("camera_id", C.CAMERA_ID),
            "detected_at": d.get("detected_at", ""),
            "category": d.get("category", "person"),
            "label": d.get("label", "Orang"),
            "confidence": d.get("confidence", 0.0),
            "colors": d.get("colors") or [],
            "suspicious": bool(d.get("suspicious")),
            "reasons": d.get("suspicious_reasons") or [],
            "est_height_cm": d.get("est_height_cm"),
            "ai_summary": d.get("ai_summary", ""),
            "ai_age_range": d.get("ai_age_range", ""),
            "local_photo": d.get("local_photo", ""),
            "local_clip": d.get("local_clip", ""),
            "photo_path": d.get("photo_path", ""),
            "clip_path": d.get("clip_path", ""),
            "photo_url": signed.get(d.get("photo_path", ""), ""),
            "clip_url": signed.get(d.get("clip_path", ""), ""),
            "synced": True,
        })
    return {"items": items, "total": total, "has_more": offset + len(items) < total}


def query_events(category: str = "", suspicious_only: bool = False, date: str = "", offset: int = 0, limit: int = 50, q: str = "", camera_id: str = ""):
    if C.IS_VERCEL and C.has_supabase():
        return query_cloud_events(category=category, suspicious_only=suspicious_only, date=date, offset=offset, limit=limit, q=q, camera_id=camera_id)

    where, params = [], []
    if camera_id:
        where.append("camera_id=?")
        params.append(camera_id)
    if category in ("person", "animal", "vehicle"):
        where.append("category=?")
        params.append(category)
    if suspicious_only:
        where.append("suspicious=1")
    if date:
        where.append("detected_at LIKE ?")
        params.append(f"{date}%")
    for tok in [t for t in q.strip().lower().split() if t]:
        where.append(
            "LOWER(label || ' ' || category || ' ' || colors_json || ' ' || reasons_json || ' ' || "
            "ai_summary || ' ' || ai_age_range || ' ' || CASE WHEN suspicious=1 THEN 'mencurigakan' ELSE '' END) LIKE ?"
        )
        params.append(f"%{tok}%")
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
            "camera_id": d["camera_id"],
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


def _fetch_analytics_rows(cutoff: datetime) -> list[dict]:
    cutoff_iso = cutoff.isoformat()
    if C.IS_VERCEL and C.has_supabase():
        try:
            with _http() as cl:
                r = cl.get(
                    f"{C.SUPABASE_URL}/rest/v1/events",
                    headers=_rest_headers(),
                    params=[
                        ("select", "detected_at,category,label,confidence,colors,suspicious,suspicious_reasons,est_height_cm,ai_age_range,ai_summary"),
                        ("detected_at", f"gte.{cutoff_iso}"),
                        ("order", "detected_at.desc"),
                        ("limit", "2000"),
                    ],
                )
            if r.status_code == 200:
                return [
                    {
                        "detected_at": d.get("detected_at", ""),
                        "category": d.get("category", "person"),
                        "label": d.get("label", "Orang"),
                        "confidence": d.get("confidence", 0.0),
                        "colors": d.get("colors") or [],
                        "suspicious": bool(d.get("suspicious")),
                        "reasons": d.get("suspicious_reasons") or [],
                        "est_height_cm": d.get("est_height_cm"),
                        "ai_age_range": d.get("ai_age_range", ""),
                        "ai_summary": d.get("ai_summary", ""),
                    }
                    for d in r.json()
                ]
        except Exception:
            pass
        return []

    cutoff_day = cutoff.strftime("%Y-%m-%d")
    with _db_lock:
        with _conn() as c:
            rows = c.execute(
                "SELECT * FROM events WHERE detected_at >= ? ORDER BY detected_at DESC LIMIT 5000",
                (cutoff_day,),
            ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        out.append({
            "detected_at": d["detected_at"],
            "category": d["category"],
            "label": d["label"],
            "confidence": d["confidence"],
            "colors": json.loads(d["colors_json"]),
            "suspicious": bool(d["suspicious"]),
            "reasons": json.loads(d["reasons_json"]),
            "est_height_cm": d["est_height_cm"],
            "ai_age_range": d["ai_age_range"],
            "ai_summary": d["ai_summary"],
        })
    return out


def compute_analytics(days: int = 7) -> dict:
    days = max(1, min(90, int(days)))
    now_local = datetime.now().astimezone()
    start_day = (now_local - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = _fetch_analytics_rows(start_day)

    by_cat = {"person": 0, "vehicle": 0, "animal": 0}
    by_hour = [{"hour": h, "total": 0, "suspicious": 0} for h in range(24)]
    day_keys = [(start_day + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    day_map = {k: {"date": k, "label": f"{k[8:10]}/{k[5:7]}", "total": 0, "suspicious": 0} for k in day_keys}
    tags_counter: collections.Counter = collections.Counter()
    total = 0
    suspicious_cnt = 0

    for r in rows:
        dt_raw = str(r["detected_at"] or "")
        try:
            dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00")).astimezone()
        except Exception:
            continue
        dkey = dt.strftime("%Y-%m-%d")
        if dkey < day_keys[0]:
            continue
        total += 1
        is_sus = bool(r["suspicious"])
        if is_sus:
            suspicious_cnt += 1
        cat = r["category"] if r["category"] in by_cat else "person"
        by_cat[cat] += 1
        by_hour[dt.hour]["total"] += 1
        if is_sus:
            by_hour[dt.hour]["suspicious"] += 1
        if dkey in day_map:
            day_map[dkey]["total"] += 1
            if is_sus:
                day_map[dkey]["suspicious"] += 1
        for col in r["colors"]:
            if col:
                tags_counter[str(col)] += 1
        for rsn in r["reasons"]:
            if rsn:
                tags_counter[f"⚠️ {rsn}"] += 1

    return {
        "days": days,
        "total": total,
        "suspicious": suspicious_cnt,
        "by_category": by_cat,
        "by_hour": by_hour,
        "by_day": [day_map[k] for k in day_keys],
        "top_tags": [{"name": k, "count": v} for k, v in tags_counter.most_common(10)],
    }


def export_events_csv(days: int = 30) -> str:
    days = max(1, min(365, int(days)))
    start_day = (datetime.now().astimezone() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = _fetch_analytics_rows(start_day)
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow([
        "Waktu", "Kategori", "Objek", "Keyakinan (%)", "Mencurigakan",
        "Alasan", "Warna / Ciri", "Estimasi Tinggi (cm)", "Rentang Usia", "Ringkasan AI",
    ])
    for r in rows:
        w.writerow([
            r["detected_at"],
            r["category"],
            r["label"],
            round(float(r["confidence"] or 0) * 100, 1),
            "Ya" if r["suspicious"] else "Tidak",
            "; ".join(r["reasons"]),
            "; ".join(r["colors"]),
            r["est_height_cm"] or "",
            r["ai_age_range"] or "",
            r["ai_summary"] or "",
        ])
    return buf.getvalue()


def delete_event(local_uid: str):
    r_paths = []
    if not C.IS_VERCEL:
        with _db_lock:
            with _conn() as c:
                r = c.execute("SELECT photo_path, clip_path FROM events WHERE local_uid=?", (local_uid,)).fetchone()
                if r:
                    r_paths = [p for p in (r["photo_path"], r["clip_path"]) if p]
                c.execute("DELETE FROM events WHERE local_uid=?", (local_uid,))
    if C.has_supabase():
        try:
            with _http() as cl:
                if not r_paths:
                    gr = cl.get(
                        f"{C.SUPABASE_URL}/rest/v1/events?local_uid=eq.{urllib.parse.quote(local_uid)}&select=photo_path,clip_path",
                        headers=_rest_headers(),
                    )
                    if gr.status_code == 200 and gr.json():
                        row = gr.json()[0]
                        r_paths = [p for p in (row.get("photo_path"), row.get("clip_path")) if p]
                cl.delete(f"{C.SUPABASE_URL}/rest/v1/events?local_uid=eq.{urllib.parse.quote(local_uid)}",
                          headers=_rest_headers())
                if r_paths:
                    cl.request("DELETE", f"{C.SUPABASE_URL}/storage/v1/object/{C.SUPABASE_BUCKET}",
                               headers=_admin_headers({"Content-Type": "application/json"}), json={"prefixes": r_paths})
        except Exception:
            pass


def publish_tunnel_url(url: str):
    clean = (url or "").strip().rstrip("/")
    if not (C.has_supabase() and clean):
        return
    try:
        with _http() as cl:
            cl.post(
                f"{C.SUPABASE_URL}/rest/v1/settings?on_conflict=camera_id",
                headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                json={
                    "camera_id": f"{C.CAMERA_ID}:tunnel",
                    "config": {
                        "tunnel_url": clean,
                        "bridge_token": C.bridge_key(),
                        "ts": time.time(),
                    },
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
            )
    except Exception:
        pass


def get_cloud_tunnel_info() -> tuple[str, str]:
    if not C.has_supabase():
        return "", ""
    if not C.SUPABASE_SECRET_KEY and not current_user_token.get():
        return "", ""
    now = time.time()
    ttl = 15.0 if _tunnel_cache["url"] else 3.0
    if now - _tunnel_cache["t"] < ttl:
        return _tunnel_cache["url"], _tunnel_cache["key"]
    active, bkey = "", ""
    try:
        key = urllib.parse.quote(f"{C.CAMERA_ID}:tunnel")
        with _http() as cl:
            r = cl.get(f"{C.SUPABASE_URL}/rest/v1/settings?camera_id=eq.{key}&limit=1", headers=_rest_headers())
            if r.status_code == 200 and r.json():
                cfg = r.json()[0].get("config") or {}
                u = str(cfg.get("tunnel_url") or "").strip().rstrip("/")
                ts = float(cfg.get("ts") or 0)
                if u.startswith("https://") and (-600 < (now - ts) < 300):
                    active = u
                    bkey = str(cfg.get("bridge_token") or "").strip()
    except Exception:
        pass
    _tunnel_cache.update(t=now, url=active, key=bkey)
    return active, bkey


def get_cloud_tunnel_url() -> str:
    return get_cloud_tunnel_info()[0]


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


def get_cloud_camera() -> dict | None:
    if not C.has_supabase():
        return None
    try:
        with _http() as cl:
            r = cl.get(
                f"{C.SUPABASE_URL}/rest/v1/cameras?id=eq.{urllib.parse.quote(C.CAMERA_ID)}&limit=1",
                headers=_rest_headers(),
            )
            if r.status_code == 200 and r.json():
                return r.json()[0]
    except Exception:
        pass
    return None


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


def get_cloud_settings() -> tuple[dict | None, str]:
    if not C.has_supabase():
        return None, ""
    try:
        with _http() as cl:
            r = cl.get(
                f"{C.SUPABASE_URL}/rest/v1/settings?camera_id=eq.{urllib.parse.quote(C.CAMERA_ID)}&limit=1",
                headers=_rest_headers(),
            )
            if r.status_code == 200 and r.json():
                row = r.json()[0]
                return row.get("config") or {}, row.get("updated_at") or ""
    except Exception:
        pass
    return None, ""


def pull_cloud_settings() -> bool:
    """Sinkronkan pengaturan terbaru dari Supabase (jika diubah lewat Vercel) ke .env lokal."""
    global _last_cfg_sync
    cfg, updated_at = get_cloud_settings()
    if not cfg or not updated_at or updated_at == _last_cfg_sync:
        return False
    _last_cfg_sync = updated_at
    allowed_keys = {
        "DETECT_CLASSES", "ROI", "DANGER_ROI", "HEIGHT_REF",
        "SUSPICIOUS_START", "SUSPICIOUS_END", "LOITER_SECONDS",
        "AI_PROVIDER", "DEEPSEEK_MODEL",
        "GEMINI_MODEL", "RETENTION_DAYS", "MIN_FREE_GB",
        "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "INSTANT_ALARM",
        "DISCORD_WEBHOOK_URL", "NTFY_TOPIC", "NTFY_SERVER",
        "FONNTE_TOKEN", "WA_TARGET", "CUSTOM_WEBHOOK_URL", "WEBHOOK_SECRET",
        "VIEWER_EMAILS", "ADMIN_EMAIL", "DAILY_REPORT_ENABLED", "DAILY_REPORT_TIME",
        "R2_BACKUP_MODE", "R2_ENDPOINT", "R2_BUCKET", "R2_PUBLIC_URL", "FACE_WHITELIST_ENABLED",
    }
    updates = {k: str(v) for k, v in cfg.items() if k in allowed_keys}
    if updates:
        C.update_env(updates)
        return True
    return False


def supabase_status() -> dict:
    if not C.has_supabase():
        return {"configured": False, "schema_ready": False, "bucket_ready": False, "error": ""}
    now = time.time()
    has_creds = bool(C.SUPABASE_SECRET_KEY or current_user_token.get())
    if has_creds and (_schema_state["ok"] is None or (not _schema_state["ok"] and now - _schema_state["t"] > 30)):
        _schema_state["t"] = now
        try:
            with _http() as cl:
                r = cl.get(f"{C.SUPABASE_URL}/rest/v1/events?select=id&limit=1", headers=_rest_headers())
                _schema_state["ok"] = r.status_code == 200
                if not _schema_state["ok"]:
                    _schema_state["err"] = "Tabel SQL belum dibuat di Supabase."
                else:
                    _schema_state["err"] = ""
        except Exception as e:
            _schema_state["ok"] = False
            _schema_state["err"] = str(e)
    b_ok = ensure_bucket()
    return {
        "configured": True,
        "schema_ready": bool(_schema_state["ok"]),
        "bucket_ready": bool(_schema_state["bucket_ok"] or b_ok),
        "error": _schema_state["err"],
    }


# ---------- Supabase Auth ----------
def _auth_users() -> list[dict]:
    if not C.has_supabase_secret():
        return []
    try:
        with _http() as cl:
            r = cl.get(f"{C.SUPABASE_URL}/auth/v1/admin/users?page=1&per_page=25", headers=_admin_headers())
            if r.status_code == 200:
                return r.json().get("users", [])
    except Exception:
        pass
    return []


def _allowed_admin_emails() -> set[str]:
    if not C.ADMIN_EMAIL:
        return set()
    return {e.strip().lower() for e in C.ADMIN_EMAIL.split(",") if e.strip()}


def _allowed_viewer_emails() -> set[str]:
    if not C.VIEWER_EMAILS:
        return set()
    return {e.strip().lower() for e in C.VIEWER_EMAILS.split(",") if e.strip()}


def _allowed_login_emails() -> set[str]:
    admins = _allowed_admin_emails()
    if not admins:
        return set()
    return admins | _allowed_viewer_emails()


def role_for_email(email: str) -> str:
    em = (email or "").strip().lower()
    admins = _allowed_admin_emails()
    viewers = _allowed_viewer_emails()
    if em and em in viewers and em not in admins:
        return "viewer"
    return "admin"


def list_auth_users_safe() -> list[dict]:
    out = []
    for u in _auth_users():
        em = str(u.get("email") or "").strip().lower()
        if not em:
            continue
        out.append({
            "email": em,
            "role": role_for_email(em),
            "created_at": str(u.get("created_at") or "")[:10],
        })
    return out


def needs_admin_bootstrap() -> bool:
    if not C.has_supabase_secret():
        return False
    return not C.ADMIN_EMAIL and len(_auth_users()) == 0


def bootstrap_admin(email: str, password: str) -> dict:
    email = email.strip().lower()
    if not C.has_supabase_secret():
        raise ValueError("Supabase Admin Key belum dikonfigurasi.")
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
    return sign_in(email, password)


def sign_in(email: str, password: str) -> dict:
    email = email.strip().lower()
    allowed = _allowed_login_emails()
    if allowed and email not in allowed:
        raise PermissionError("Email ini tidak terdaftar sebagai pemilik atau anggota keluarga CCTV.")
    with _http() as cl:
        r = cl.post(
            f"{C.SUPABASE_URL}/auth/v1/token?grant_type=password",
            headers={"apikey": C.SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"},
            json={"email": email, "password": password},
        )
    if r.status_code != 200:
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        raise PermissionError(data.get("error_description") or data.get("msg") or "Email atau password salah.")
    return r.json()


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


_role_sync_ts = 0.0


def sync_roles_from_cloud(token: str = ""):
    global _role_sync_ts
    now = time.time()
    if not (C.IS_VERCEL and C.has_supabase()) or (now - _role_sync_ts < 45.0):
        return
    _role_sync_ts = now
    prev = current_user_token.get()
    if token:
        current_user_token.set(token)
    try:
        cfg, _ = get_cloud_settings()
        if cfg:
            upd = {}
            for k in ("ADMIN_EMAIL", "VIEWER_EMAILS"):
                if k in cfg:
                    upd[k] = str(cfg[k])
            if upd:
                C.update_env(upd)
    finally:
        current_user_token.set(prev)


def verify_jwt(token: str) -> dict | None:
    if not (token and C.has_supabase()):
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    cached = _jwt_cache.get(key)
    if cached and cached[0] > now:
        sync_roles_from_cloud(token)
        c_out = dict(cached[1])
        em_c = (c_out.get("email") or "").lower()
        allowed_c = _allowed_login_emails()
        if allowed_c and em_c not in allowed_c:
            return None
        c_out["role"] = role_for_email(em_c)
        return c_out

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
    sync_roles_from_cloud(token)
    email = (claims.get("email") or "").lower()
    allowed = _allowed_login_emails()
    if allowed and email not in allowed:
        return None
    claims["role"] = role_for_email(email)
    exp = min(float(claims.get("exp") or now + 60), now + 60)
    _jwt_cache[key] = (exp, dict(claims))
    return claims
