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
            c.execute("""
                CREATE TABLE IF NOT EXISTS vehicle_plates (
                  plate_number TEXT PRIMARY KEY,
                  vehicle_type TEXT NOT NULL DEFAULT 'Kendaraan',
                  vehicle_brand TEXT NOT NULL DEFAULT '',
                  vehicle_model TEXT NOT NULL DEFAULT '',
                  vehicle_color TEXT NOT NULL DEFAULT '',
                  owner_label TEXT NOT NULL DEFAULT '',
                  status TEXT NOT NULL DEFAULT 'normal',
                  visit_count INTEGER NOT NULL DEFAULT 1,
                  first_seen TEXT NOT NULL DEFAULT '',
                  last_seen TEXT NOT NULL DEFAULT '',
                  last_photo_path TEXT NOT NULL DEFAULT '',
                  last_local_photo TEXT NOT NULL DEFAULT '',
                  last_camera_id TEXT NOT NULL DEFAULT '',
                  notes TEXT NOT NULL DEFAULT ''
                )
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_vp_visits ON vehicle_plates(visit_count DESC, last_seen DESC)")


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


def append_event_vehicle_info(local_uid: str, extra_tags: list[str], vehicle_note: str, mark_suspicious: bool = False, extra_reason: str = ""):
    """Tambahkan tag plat nomor & merek/model mobil/motor ke event yang sudah tercatat."""
    if C.IS_VERCEL or not local_uid:
        return
    with _db_lock:
        with _conn() as c:
            r = c.execute("SELECT * FROM events WHERE local_uid=?", (local_uid,)).fetchone()
            if not r:
                return
            d = dict(r)
            colors = json.loads(d["colors_json"] or "[]")
            for tg in extra_tags:
                if tg and tg not in colors:
                    colors.append(tg)
            reasons = json.loads(d["reasons_json"] or "[]")
            if extra_reason and extra_reason not in reasons:
                reasons.append(extra_reason)
            old_sum = (d["ai_summary"] or "").strip()
            new_sum = old_sum
            if vehicle_note and vehicle_note not in old_sum:
                new_sum = f"{vehicle_note} · {old_sum}" if old_sum else vehicle_note
            sus = 1 if (d["suspicious"] or mark_suspicious) else 0
            c.execute(
                "UPDATE events SET colors_json=?, reasons_json=?, ai_summary=?, suspicious=?, synced=0 WHERE local_uid=?",
                (json.dumps(colors, ensure_ascii=False), json.dumps(reasons, ensure_ascii=False), new_sum, sus, local_uid),
            )
            r2 = c.execute("SELECT * FROM events WHERE local_uid=?", (local_uid,)).fetchone()
    if r2 and _sync_row_to_supabase(dict(r2)):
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
        "GDRIVE_BACKUP_MODE", "GDRIVE_WEBHOOK_URL", "GDRIVE_FOLDER_NAME", "GDRIVE_FOLDER_ID",
        "PLATE_AI_ENABLED",
        "PTZ_PATROL_ENABLED", "PTZ_PATROL_START", "PTZ_PATROL_END",
        "PTZ_PATROL_INTERVAL_MIN", "PTZ_PATROL_MODE", "PTZ_PATROL_STEP_SEC",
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
    if admins:
        return "admin" if em in admins else "viewer"
    if em and em in viewers:
        return "viewer"
    return "admin"


def create_viewer_account(email: str, password: str) -> dict:
    """Buat (atau perbarui password) akun View-Only (Keluarga) langsung di Supabase Auth."""
    em = (email or "").strip().lower()
    pw = (password or "").strip()
    if "@" not in em or len(pw) < 6:
        raise ValueError("Masukkan email valid dan password minimal 6 karakter.")
    if not C.has_supabase_secret():
        raise ValueError("SUPABASE_SECRET_KEY belum tersedia di server untuk membuat akun langsung.")
    existing = next((u for u in _auth_users() if str(u.get("email") or "").strip().lower() == em), None)
    with _http() as cl:
        if existing and existing.get("id"):
            r = cl.put(
                f"{C.SUPABASE_URL}/auth/v1/admin/users/{existing['id']}",
                headers=_admin_headers({"Content-Type": "application/json"}),
                json={"password": pw, "email_confirm": True},
            )
        else:
            r = cl.post(
                f"{C.SUPABASE_URL}/auth/v1/admin/users",
                headers=_admin_headers({"Content-Type": "application/json"}),
                json={"email": em, "password": pw, "email_confirm": True},
            )
        if r.status_code not in (200, 201):
            body = r.json() if "json" in r.headers.get("content-type", "") else {}
            raise ValueError(body.get("msg") or body.get("message") or f"Supabase Auth gagal ({r.status_code}).")
    return {"email": em, "role": "viewer", "updated": bool(existing)}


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


def sync_roles_from_cloud(token: str = "", force: bool = False):
    global _role_sync_ts
    now = time.time()
    if not (C.IS_VERCEL and C.has_supabase()) or (not force and (now - _role_sync_ts < 45.0)):
        return
    prev = current_user_token.get()
    if token:
        current_user_token.set(token)
    try:
        cfg, _ = get_cloud_settings()
        if cfg:
            _role_sync_ts = now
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


# ---------- Database Plat Nomor & Identifikasi Kendaraan (SQLite + Supabase) ----------
_plates_table_ok = {"v": None}


def _plates_settings_key() -> str:
    return f"{C.CAMERA_ID}:plates"


def _load_plates_from_settings() -> dict[str, dict]:
    if not C.has_supabase():
        return {}
    try:
        k = urllib.parse.quote(_plates_settings_key())
        with _http() as cl:
            r = cl.get(f"{C.SUPABASE_URL}/rest/v1/settings?camera_id=eq.{k}&limit=1", headers=_rest_headers())
            if r.status_code == 200 and r.json():
                cfg = r.json()[0].get("config") or {}
                raw = cfg.get("plates")
                if isinstance(raw, dict):
                    return raw
    except Exception:
        pass
    return {}


def _save_plates_to_settings(plates_map: dict[str, dict]) -> bool:
    if not C.has_supabase():
        return False
    try:
        with _http() as cl:
            r = cl.post(
                f"{C.SUPABASE_URL}/rest/v1/settings?on_conflict=camera_id",
                headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                json={
                    "camera_id": _plates_settings_key(),
                    "config": {"plates": plates_map},
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
            )
            return r.status_code in (200, 201, 204)
    except Exception:
        return False


def _sync_plate_cloud(row: dict) -> bool:
    if not C.has_supabase():
        return False
    if _plates_table_ok["v"] is not False:
        try:
            with _http() as cl:
                r = cl.post(
                    f"{C.SUPABASE_URL}/rest/v1/vehicle_plates?on_conflict=plate_number",
                    headers=_rest_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
                    json=row,
                )
                if r.status_code in (200, 201, 204):
                    _plates_table_ok["v"] = True
                    return True
                if r.status_code == 404 or "PGRST205" in r.text:
                    _plates_table_ok["v"] = False
        except Exception:
            pass
    # Fallback tanpa perlu jalankan SQL dulu: simpan rapi ke tabel settings
    pmap = _load_plates_from_settings()
    pmap[row["plate_number"]] = dict(row)
    return _save_plates_to_settings(pmap)


def _fetch_all_cloud_plates() -> list[dict]:
    if not C.has_supabase():
        return []
    if _plates_table_ok["v"] is not False:
        try:
            with _http() as cl:
                r = cl.get(
                    f"{C.SUPABASE_URL}/rest/v1/vehicle_plates",
                    headers=_rest_headers(),
                    params=[("order", "visit_count.desc,last_seen.desc"), ("limit", "500")],
                )
                if r.status_code == 200:
                    _plates_table_ok["v"] = True
                    rows = r.json()
                    if rows:
                        return rows
                elif r.status_code == 404 or "PGRST205" in r.text:
                    _plates_table_ok["v"] = False
        except Exception:
            pass
    pmap = _load_plates_from_settings()
    return list(pmap.values())


def _delete_plate_cloud(plate_number: str):
    if not C.has_supabase():
        return
    if _plates_table_ok["v"] is not False:
        try:
            with _http() as cl:
                r = cl.delete(
                    f"{C.SUPABASE_URL}/rest/v1/vehicle_plates?plate_number=eq.{urllib.parse.quote(plate_number)}",
                    headers=_rest_headers(),
                )
                if r.status_code == 404 or "PGRST205" in r.text:
                    _plates_table_ok["v"] = False
        except Exception:
            pass
    pmap = _load_plates_from_settings()
    if plate_number in pmap:
        pmap.pop(plate_number, None)
        _save_plates_to_settings(pmap)


def _get_plate_row(plate_number: str) -> dict | None:
    if not C.IS_VERCEL:
        with _db_lock:
            with _conn() as c:
                r = c.execute("SELECT * FROM vehicle_plates WHERE plate_number=?", (plate_number,)).fetchone()
                if r:
                    return dict(r)
    for it in _fetch_all_cloud_plates():
        if str(it.get("plate_number") or "").upper() == plate_number:
            return dict(it)
    return None


def _save_plate_local(row: dict):
    if C.IS_VERCEL:
        return
    with _db_lock:
        with _conn() as c:
            c.execute("""
                INSERT OR REPLACE INTO vehicle_plates
                (plate_number,vehicle_type,vehicle_brand,vehicle_model,vehicle_color,
                 owner_label,status,visit_count,first_seen,last_seen,
                 last_photo_path,last_local_photo,last_camera_id,notes)
                VALUES (:plate_number,:vehicle_type,:vehicle_brand,:vehicle_model,:vehicle_color,
                        :owner_label,:status,:visit_count,:first_seen,:last_seen,
                        :last_photo_path,:last_local_photo,:last_camera_id,:notes)
            """, row)


def _secs_between(iso_a: str, iso_b: str) -> float:
    try:
        da = datetime.fromisoformat(iso_a.replace("Z", "+00:00"))
        db = datetime.fromisoformat(iso_b.replace("Z", "+00:00"))
        return abs((db - da).total_seconds())
    except Exception:
        return 9999.0


def record_plate_sighting(
    plate_number: str,
    vehicle_type: str = "Kendaraan",
    vehicle_brand: str = "",
    vehicle_model: str = "",
    vehicle_color: str = "",
    detected_at: str = "",
    photo_path: str = "",
    local_photo: str = "",
    camera_id: str = "",
    notes: str = "",
    force_increment: bool = False,
) -> dict | None:
    """Catat kunjungan plat nomor + merek/model kendaraan (otomatis dedup 3 menit agar hitungan akurat)."""
    import ai_client
    plate = ai_client.normalize_plate(plate_number)
    if not plate:
        return None
    now_iso = detected_at or datetime.now().astimezone().isoformat()
    existing = _get_plate_row(plate)
    if existing:
        raw_cnt = int(existing.get("visit_count") or 0)
        elapsed = _secs_between(str(existing.get("last_seen") or ""), now_iso)
        if raw_cnt <= 0:
            cnt = 1
        elif force_increment or elapsed >= 180.0:
            cnt = raw_cnt + 1
        else:
            cnt = raw_cnt
        row = {
            "plate_number": plate,
            "vehicle_type": vehicle_type if (vehicle_type and vehicle_type not in ("Tidak ada", "Kendaraan")) else str(existing.get("vehicle_type") or "Kendaraan"),
            "vehicle_brand": vehicle_brand or str(existing.get("vehicle_brand") or ""),
            "vehicle_model": vehicle_model or str(existing.get("vehicle_model") or ""),
            "vehicle_color": vehicle_color or str(existing.get("vehicle_color") or ""),
            "owner_label": str(existing.get("owner_label") or ""),
            "status": str(existing.get("status") or "normal"),
            "visit_count": cnt,
            "first_seen": str(existing.get("first_seen") or now_iso),
            "last_seen": now_iso,
            "last_photo_path": photo_path or str(existing.get("last_photo_path") or ""),
            "last_local_photo": local_photo or str(existing.get("last_local_photo") or ""),
            "last_camera_id": camera_id or str(existing.get("last_camera_id") or C.CAMERA_ID),
            "notes": notes or str(existing.get("notes") or ""),
        }
    else:
        row = {
            "plate_number": plate,
            "vehicle_type": vehicle_type if (vehicle_type and vehicle_type != "Tidak ada") else "Kendaraan",
            "vehicle_brand": vehicle_brand or "",
            "vehicle_model": vehicle_model or "",
            "vehicle_color": vehicle_color or "",
            "owner_label": "",
            "status": "normal",
            "visit_count": 1,
            "first_seen": now_iso,
            "last_seen": now_iso,
            "last_photo_path": photo_path or "",
            "last_local_photo": local_photo or "",
            "last_camera_id": camera_id or C.CAMERA_ID,
            "notes": notes or "",
        }
    _save_plate_local(row)
    _sync_plate_cloud(row)
    return row


def upsert_plate_meta(
    plate_number: str,
    owner_label: str = "",
    status: str = "normal",
    vehicle_type: str = "",
    vehicle_brand: str = "",
    vehicle_model: str = "",
    vehicle_color: str = "",
    notes: str = "",
) -> dict:
    """Daftarkan plat nomor manual atau perbarui label pemilik & status (normal/trusted/watchlist)."""
    import ai_client
    plate = ai_client.normalize_plate(plate_number)
    if not plate:
        raise ValueError("Format plat nomor tidak valid (contoh: B 1234 ABC atau L 4567 XY).")
    st = status if status in ("normal", "trusted", "watchlist") else "normal"
    now_iso = datetime.now().astimezone().isoformat()
    existing = _get_plate_row(plate) or {}
    row = {
        "plate_number": plate,
        "vehicle_type": (vehicle_type or str(existing.get("vehicle_type") or "Motor")).strip()[:30],
        "vehicle_brand": (vehicle_brand if vehicle_brand != "" else str(existing.get("vehicle_brand") or "")).strip()[:40],
        "vehicle_model": (vehicle_model if vehicle_model != "" else str(existing.get("vehicle_model") or "")).strip()[:50],
        "vehicle_color": (vehicle_color if vehicle_color != "" else str(existing.get("vehicle_color") or "")).strip()[:30],
        "owner_label": owner_label.strip()[:50],
        "status": st,
        "visit_count": max(0, int(existing.get("visit_count") or 0)),
        "first_seen": str(existing.get("first_seen") or now_iso),
        "last_seen": str(existing.get("last_seen") or now_iso),
        "last_photo_path": str(existing.get("last_photo_path") or ""),
        "last_local_photo": str(existing.get("last_local_photo") or ""),
        "last_camera_id": str(existing.get("last_camera_id") or C.CAMERA_ID),
        "notes": notes.strip()[:120] if notes != "" else str(existing.get("notes") or ""),
    }
    _save_plate_local(row)
    _sync_plate_cloud(row)
    return row


def delete_plate(plate_number: str) -> bool:
    import ai_client
    plate = ai_client.normalize_plate(plate_number) or plate_number.strip().upper()
    if not plate:
        return False
    if not C.IS_VERCEL:
        with _db_lock:
            with _conn() as c:
                c.execute("DELETE FROM vehicle_plates WHERE plate_number=?", (plate,))
    _delete_plate_cloud(plate)
    return True


def query_plates(q: str = "", vehicle_type: str = "", status: str = "", sort: str = "frequent", limit: int = 100) -> dict:
    """Ambil database plat nomor beserta ranking paling sering lewat dan statistik kendaraan."""
    if C.IS_VERCEL and C.has_supabase():
        rows = _fetch_all_cloud_plates()
    else:
        with _db_lock:
            with _conn() as c:
                rows = [dict(r) for r in c.execute("SELECT * FROM vehicle_plates").fetchall()]
        if not rows and C.has_supabase():
            rows = _fetch_all_cloud_plates()

    # Hitung statistik global sebelum filter pencarian
    total_plates = len(rows)
    total_visits = sum(int(r.get("visit_count") or 0) for r in rows)
    motor_cnt = sum(1 for r in rows if "motor" in str(r.get("vehicle_type") or "").lower())
    mobil_cnt = sum(1 for r in rows if "mobil" in str(r.get("vehicle_type") or "").lower())
    other_cnt = max(0, total_plates - motor_cnt - mobil_cnt)
    trusted_cnt = sum(1 for r in rows if r.get("status") == "trusted")
    watch_cnt = sum(1 for r in rows if r.get("status") == "watchlist")

    rows_by_freq = sorted(rows, key=lambda r: (int(r.get("visit_count") or 0), str(r.get("last_seen") or "")), reverse=True)
    rank_map = {str(r.get("plate_number") or ""): i + 1 for i, r in enumerate(rows_by_freq)}
    top_plate = rows_by_freq[0] if rows_by_freq else None

    tokens = [t for t in (q or "").strip().lower().split() if t]
    vfilter = (vehicle_type or "").strip().lower()
    sfilter = (status or "").strip().lower()

    filtered = []
    for r in rows:
        vt = str(r.get("vehicle_type") or "").lower()
        if vfilter and vfilter not in vt:
            continue
        if sfilter and str(r.get("status") or "normal").lower() != sfilter:
            continue
        if tokens:
            blob = " ".join([
                str(r.get("plate_number") or ""),
                str(r.get("plate_number") or "").replace(" ", ""),
                vt,
                str(r.get("vehicle_brand") or ""),
                str(r.get("vehicle_model") or ""),
                str(r.get("vehicle_color") or ""),
                str(r.get("owner_label") or ""),
                str(r.get("notes") or ""),
            ]).lower()
            if not all(t in blob for t in tokens):
                continue
        filtered.append(r)

    if sort == "recent":
        filtered.sort(key=lambda r: str(r.get("last_seen") or ""), reverse=True)
    else:
        filtered.sort(key=lambda r: (int(r.get("visit_count") or 0), str(r.get("last_seen") or "")), reverse=True)

    filtered = filtered[:max(1, min(300, int(limit or 100)))]

    need_sign = []
    for r in filtered:
        lp = str(r.get("last_local_photo") or "")
        has_local = bool(not C.IS_VERCEL and lp and (C.DATA / "foto" / lp).is_file())
        if not has_local and r.get("last_photo_path"):
            need_sign.append(str(r["last_photo_path"]))
    signed = signed_urls(need_sign) if need_sign else {}

    items = []
    for r in filtered:
        pnum = str(r.get("plate_number") or "")
        lp = str(r.get("last_local_photo") or "")
        has_local = bool(not C.IS_VERCEL and lp and (C.DATA / "foto" / lp).is_file())
        pp = str(r.get("last_photo_path") or "")
        purl = f"/files/foto/{urllib.parse.quote(lp)}" if has_local else signed.get(pp, "")
        brand = str(r.get("vehicle_brand") or "").strip()
        model = str(r.get("vehicle_model") or "").strip()
        full_model = " ".join(x for x in (brand, model) if x).strip()
        items.append({
            "rank": rank_map.get(pnum, 0),
            "plate_number": pnum,
            "vehicle_type": str(r.get("vehicle_type") or "Kendaraan"),
            "vehicle_brand": brand,
            "vehicle_model": model,
            "full_model": full_model,
            "vehicle_color": str(r.get("vehicle_color") or ""),
            "owner_label": str(r.get("owner_label") or ""),
            "status": str(r.get("status") or "normal"),
            "visit_count": int(r.get("visit_count") or 0),
            "first_seen": str(r.get("first_seen") or ""),
            "last_seen": str(r.get("last_seen") or ""),
            "last_camera_id": str(r.get("last_camera_id") or C.CAMERA_ID),
            "notes": str(r.get("notes") or ""),
            "photo_url": purl,
        })

    return {
        "items": items,
        "total": len(items),
        "stats": {
            "total_plates": total_plates,
            "total_visits": total_visits,
            "motor_count": motor_cnt,
            "mobil_count": mobil_cnt,
            "other_count": other_cnt,
            "trusted_count": trusted_cnt,
            "watchlist_count": watch_cnt,
            "top_plate": {
                "plate_number": str(top_plate.get("plate_number") or ""),
                "visit_count": int(top_plate.get("visit_count") or 0),
                "vehicle_type": str(top_plate.get("vehicle_type") or ""),
                "full_model": " ".join(x for x in (str(top_plate.get("vehicle_brand") or ""), str(top_plate.get("vehicle_model") or "")) if x).strip(),
                "owner_label": str(top_plate.get("owner_label") or ""),
            } if top_plate else None,
        },
    }


def export_plates_csv() -> str:
    res = query_plates(sort="frequent", limit=500)
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf)
    w.writerow([
        "Peringkat", "Plat Nomor", "Jumlah Lewat", "Jenis", "Merek", "Model",
        "Warna", "Label Pemilik", "Status", "Pertama Terlihat", "Terakhir Terlihat", "Catatan",
    ])
    for it in res["items"]:
        w.writerow([
            it["rank"], it["plate_number"], it["visit_count"], it["vehicle_type"],
            it["vehicle_brand"], it["vehicle_model"], it["vehicle_color"],
            it["owner_label"], it["status"], it["first_seen"], it["last_seen"], it["notes"],
        ])
    return buf.getvalue()
