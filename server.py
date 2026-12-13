"""Website dashboard CCTV + PWA + API: Auth (Supabase / lokal), Live, Kejadian AI, Galeri, & Pengaturan Visual."""
import asyncio
import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
from datetime import datetime
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
import config as C
import supa
import web_ui

KINDS = {"foto": "*.jpg", "klip": "*.mp4", "rekaman": "*.mp4"}
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_cache = {"t": 0.0, "v": None, "rec_t": 0.0, "rec_newest": 0.0, "ts_t": 0.0, "ts_ip": ""}


class LoginReq(BaseModel):
    email: str
    password: str


class SettingsReq(BaseModel):
    detect_classes: list[str]
    roi: list[float]
    danger_roi: list[float] | None = None
    height_ref: list[float] | None = None
    suspicious_start: str = "22:00"
    suspicious_end: str = "05:00"
    loiter_seconds: float = 20.0
    gemini_model: str = ""
    retention_days: int = 7
    min_free_gb: float = 5.0
    telegram_token: str = ""
    telegram_chat_id: str = ""


def _local_token(user: str) -> str:
    msg = f"{user}|{int(time.time() // 86400)}"
    sig = hmac.new(C.WEB_PASS.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return f"local:{msg}:{sig}"


def _verify_local_token(tok: str) -> dict | None:
    if not tok.startswith("local:") or not C.WEB_PASS:
        return None
    parts = tok.split(":", 2)
    if len(parts) != 3:
        return None
    _, msg, sig = parts
    expected = hmac.new(C.WEB_PASS.encode(), msg.encode(), hashlib.sha256).hexdigest()
    if secrets.compare_digest(sig, expected):
        return {"email": msg.split("|")[0]}
    return None


def _set_auth_cookies(resp: Response, access: str, refresh: str = ""):
    resp.set_cookie("cctv_access", access, httponly=True, samesite="lax", max_age=86400 * 7)
    if refresh:
        resp.set_cookie("cctv_refresh", refresh, httponly=True, samesite="lax", max_age=86400 * 30)


def _extract_user(request: Request, response: Response) -> dict | None:
    auth_hdr = request.headers.get("authorization", "")
    token = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else request.cookies.get("cctv_access", "")
    if C.has_supabase():
        if token:
            u = supa.verify_jwt(token)
            if u:
                return u
        rt = request.cookies.get("cctv_refresh", "")
        if rt:
            refreshed = supa.refresh_session(rt)
            if refreshed and refreshed.get("access_token"):
                u = supa.verify_jwt(refreshed["access_token"])
                if u:
                    _set_auth_cookies(response, refreshed["access_token"], refreshed.get("refresh_token", rt))
                    return u
        return None
    return _verify_local_token(token) if token else None


def optional_user(request: Request, response: Response) -> dict | None:
    return _extract_user(request, response)


def require_auth(request: Request, response: Response) -> dict:
    u = _extract_user(request, response)
    if not u:
        raise HTTPException(401, "Sesi tidak valid atau sudah berakhir.")
    return u


# ---------- Rute Publik (Login & PWA) ----------
@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": "CCTV Satpam",
        "short_name": "CCTV Satpam",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#0b0e14",
        "theme_color": "#0b0e14",
        "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
    }, media_type="application/manifest+json")


@app.get("/icon.svg")
def icon_svg():
    return Response(content=web_ui.ICON_SVG, media_type="image/svg+xml")


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return web_ui.LOGIN_HTML


@app.get("/api/auth/state")
def auth_state():
    return {"supabase": C.has_supabase(), "needs_admin": supa.needs_admin_bootstrap()}


@app.post("/api/auth/bootstrap")
async def auth_bootstrap(req: LoginReq, response: Response):
    try:
        sess = await asyncio.to_thread(supa.bootstrap_admin, req.email, req.password)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    _set_auth_cookies(response, sess["access_token"], sess.get("refresh_token", ""))
    return {"ok": True, "access_token": sess["access_token"]}


@app.post("/api/auth/login")
async def auth_login(req: LoginReq, response: Response):
    if C.has_supabase():
        try:
            sess = await asyncio.to_thread(supa.sign_in, req.email, req.password)
        except PermissionError as e:
            await asyncio.sleep(1.0)
            raise HTTPException(401, str(e))
        _set_auth_cookies(response, sess["access_token"], sess.get("refresh_token", ""))
        return {"ok": True, "access_token": sess["access_token"]}

    ok = (secrets.compare_digest(req.email.encode(), C.WEB_USER.encode())
          and secrets.compare_digest(req.password.encode(), C.WEB_PASS.encode()))
    if not ok or not C.WEB_PASS:
        await asyncio.sleep(1.0)
        raise HTTPException(401, "Username atau password salah.")
    tok = _local_token(req.email)
    _set_auth_cookies(response, tok)
    return {"ok": True, "access_token": tok}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("cctv_access")
    response.delete_cookie("cctv_refresh")
    return {"ok": True}


# ---------- Helper Media & Status ----------
def safe_path(kind, name):
    if kind not in KINDS:
        raise HTTPException(404)
    p = (C.DATA / kind / name.replace("\\", "/").split("/")[-1]).resolve()
    if p.parent != (C.DATA / kind).resolve() or not p.is_file():
        raise HTTPException(404)
    return p


def thumb_of(kind, p):
    return C.DATA / "thumb" / f"{kind[0]}_{p.stem}.jpg"


def storage_stats():
    if time.time() - _cache["t"] < 60 and _cache["v"]:
        return _cache["v"]
    v = {}
    for k, pat in KINDS.items():
        fs = [f for f in (C.DATA / k).glob(pat) if "_raw" not in f.name and "_conv" not in f.name]
        sizes = count = 0
        for f in fs:
            try:
                sizes += f.stat().st_size
                count += 1
            except OSError:
                pass
        v[k] = {"n": count, "gb": round(sizes / 1e9, 1)}
    _cache.update(t=time.time(), v=v)
    return v


def _recorder_alive(now: float) -> bool:
    try:
        rs = json.loads((C.DATA / "rec_status.json").read_text())
        if now - rs.get("ts", 0) < 25:
            return bool(rs.get("recording"))
    except Exception:
        pass
    if now - _cache["rec_t"] > 15:
        newest = 0.0
        for f in (C.DATA / "rekaman").glob("*.mp4"):
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                pass
        _cache["rec_newest"] = newest
        _cache["rec_t"] = now
    return now - _cache["rec_newest"] < 120


def _cached_tailscale_ip(now: float) -> str:
    if now - _cache["ts_t"] > 60:
        _cache["ts_ip"] = C.tailscale_ip()
        _cache["ts_t"] = now
    return _cache["ts_ip"]


# ---------- Rute Terlindungi ----------
@app.get("/", response_class=HTMLResponse)
def index(user: dict | None = Depends(optional_user)):
    if not user:
        return RedirectResponse("/login", status_code=302)
    return web_ui.DASHBOARD_HTML


@app.get("/api/status")
def status(user: dict = Depends(require_auth)):
    now = time.time()
    sb = supa.supabase_status()
    if sb.get("configured") and C.SUPABASE_URL:
        proj = C.SUPABASE_URL.replace("https://", "").split(".")[0]
        sb["sql_editor_url"] = f"https://supabase.com/dashboard/project/{proj}/sql/new"

    if C.IS_VERCEL:
        cam = supa.get_cloud_camera() or {}
        last_seen_s = cam.get("last_seen", "")
        online = False
        if last_seen_s:
            try:
                online = (now - datetime.fromisoformat(last_seen_s.replace("Z", "+00:00")).timestamp()) < 90
            except Exception:
                pass
        ev_head = supa.query_cloud_events(limit=1)
        last_ev = ev_head["items"][0]["detected_at"] if ev_head["items"] else None
        if last_ev:
            try:
                last_ev = datetime.fromisoformat(last_ev.replace("Z", "+00:00")).astimezone().strftime("%d-%m-%Y %H:%M:%S")
            except Exception:
                pass
        return {
            "is_vercel": True,
            "detektor": online and bool(cam.get("detector_ok")),
            "stream": online and bool(cam.get("stream_ok")),
            "perekam": online and bool(cam.get("recording")),
            "last_person": last_ev,
            "disk_free_gb": round(float(cam.get("disk_free_gb") or 0)),
            "disk_total_gb": round(float(cam.get("disk_total_gb") or 0)),
            "retensi_hari": C.RETENTION_DAYS,
            "isi": {"foto": {"n": ev_head["total"], "gb": 0}, "klip": {"n": 0, "gb": 0}, "rekaman": {"n": 0, "gb": 0}},
            "user_email": user.get("email", ""),
            "supabase": sb,
            "gemini_on": bool(C.GEMINI_API_KEY and C.GEMINI_MODEL),
            "tailscale_ip": "",
            "web_port": C.WEB_PORT,
        }

    try:
        s = json.loads((C.DATA / "status.json").read_text())
    except Exception:
        s = {}
    d = shutil.disk_usage(C.DATA)
    return {
        "is_vercel": False,
        "detektor": now - s.get("ts", 0) < 20,
        "stream": bool(s.get("stream")) and now - s.get("ts", 0) < 20,
        "perekam": _recorder_alive(now),
        "last_person": s.get("last_person") and datetime.fromtimestamp(s["last_person"]).strftime("%d-%m-%Y %H:%M:%S"),
        "disk_free_gb": round(d.free / 1e9), "disk_total_gb": round(d.total / 1e9),
        "retensi_hari": C.RETENTION_DAYS, "isi": storage_stats(),
        "user_email": user.get("email", ""),
        "supabase": sb,
        "gemini_on": bool(C.GEMINI_API_KEY and C.GEMINI_MODEL),
        "tailscale_ip": _cached_tailscale_ip(now),
        "web_port": C.WEB_PORT,
    }


@app.get("/api/events")
def get_events(
    category: str = "",
    suspicious: int = 0,
    date: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_auth),
):
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise HTTPException(400)
    return supa.query_events(category=category, suspicious_only=bool(suspicious), date=date, offset=offset, limit=limit)


@app.delete("/api/events/{uid}")
def remove_event(uid: str, user: dict = Depends(require_auth)):
    supa.delete_event(uid)
    return {"ok": True}


@app.get("/api/list/{kind}")
def list_files(
    kind: str,
    date: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(require_auth),
):
    if kind not in KINDS:
        raise HTTPException(404)
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise HTTPException(400)
    if C.IS_VERCEL:
        if kind == "rekaman":
            return {"items": [], "total": 0, "has_more": False, "is_vercel": True}
        ev = supa.query_cloud_events(
            date=date, offset=offset, limit=min(limit, 100),
            require_media="photo" if kind == "foto" else "clip",
        )
        items = []
        for e in ev["items"]:
            url = e["photo_url"] if kind == "foto" else e["clip_url"]
            name = (e["local_photo"] or f"{e['uid']}.jpg") if kind == "foto" else (e["local_clip"] or f"{e['uid']}.mp4")
            try:
                t_str = datetime.fromisoformat(e["detected_at"].replace("Z", "+00:00")).astimezone().strftime("%d-%m-%Y %H:%M:%S")
            except Exception:
                t_str = e["detected_at"]
            items.append({"name": name, "mb": 0, "time": t_str, "thumb": False, "url": url, "uid": e["uid"]})
        return {"items": items, "total": ev["total"], "has_more": ev["has_more"], "is_vercel": True}

    fs = [f for f in (C.DATA / kind).glob(KINDS[kind])
          if "_raw" not in f.name and "_conv" not in f.name and f.name.startswith(date)]
    fs.sort(key=lambda p: p.name, reverse=True)
    total = len(fs)
    items = []
    for f in fs[offset:offset + limit]:
        try:
            st = f.stat()
        except OSError:
            continue
        items.append({
            "name": f.name,
            "mb": round(st.st_size / 1e6, 1),
            "time": datetime.fromtimestamp(st.st_mtime).strftime("%d-%m-%Y %H:%M:%S"),
            "thumb": thumb_of(kind, f).exists(),
        })
    return {"items": items, "total": total, "has_more": offset + limit < total}


@app.get("/files/{kind}/{name}")
def get_file(kind: str, name: str, dl: int = 0, user: dict = Depends(require_auth)):
    p = safe_path(kind, name)
    return FileResponse(p, filename=p.name) if dl else FileResponse(p)


@app.get("/thumb/{kind}/{name}")
def get_thumb(kind: str, name: str, user: dict = Depends(require_auth)):
    t = thumb_of(kind, safe_path(kind, name))
    if not t.is_file():
        raise HTTPException(404)
    return FileResponse(t)


@app.get("/live.jpg")
def live(user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        jpg = supa.fetch_live_bytes()
        if not jpg:
            raise HTTPException(404)
        return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    p = C.DATA / "live.jpg"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-store"})


@app.delete("/api/files/{kind}/{name}")
def delete_file(kind: str, name: str, user: dict = Depends(require_auth)):
    p = safe_path(kind, name)
    t = thumb_of(kind, p)
    try:
        p.unlink()
    except PermissionError:
        raise HTTPException(409, "File sedang direkam/dipakai, coba beberapa menit lagi.")
    t.unlink(missing_ok=True)
    _cache["t"] = 0
    return {"ok": True}


@app.get("/api/settings")
def get_settings(user: dict = Depends(require_auth)):
    C.reload_settings()
    if C.IS_VERCEL:
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
    return {
        "detect_classes": list(C.DETECT_CLASSES),
        "roi": list(C.ROI),
        "danger_roi": list(C.DANGER_ROI) if C.DANGER_ROI else None,
        "height_ref": list(C.HEIGHT_REF) if C.HEIGHT_REF else None,
        "suspicious_start": C.SUSPICIOUS_START,
        "suspicious_end": C.SUSPICIOUS_END,
        "loiter_seconds": C.LOITER_SECONDS,
        "gemini_enabled": bool(C.GEMINI_API_KEY and C.GEMINI_MODEL),
        "gemini_model": C.GEMINI_MODEL or "gemini-3.5-flash-lite",
        "retention_days": C.RETENTION_DAYS,
        "min_free_gb": C.MIN_FREE_GB,
        "telegram_token": C.TG_TOKEN,
        "telegram_chat_id": C.TG_CHAT,
    }


@app.post("/api/settings")
def save_settings(req: SettingsReq, user: dict = Depends(require_auth)):
    valid_cats = [c for c in req.detect_classes if c in ("person", "animal", "vehicle")]
    if not valid_cats:
        raise HTTPException(400, "Minimal 1 kategori deteksi harus dipilih.")
    roi_str = ",".join(f"{max(0.0, min(1.0, float(v))):.4f}" for v in req.roi[:4]) if len(req.roi) == 4 else "0,0,1,1"
    danger_str = (",".join(f"{max(0.0, min(1.0, float(v))):.4f}" for v in req.danger_roi[:4])
                  if req.danger_roi and len(req.danger_roi) == 4 else "")
    height_str = (",".join(f"{float(v):.4f}" for v in req.height_ref[:4]) + f",{int(req.height_ref[4])}"
                  if req.height_ref and len(req.height_ref) == 5 else "")
    updates = {
        "DETECT_CLASSES": ",".join(valid_cats),
        "ROI": roi_str,
        "DANGER_ROI": danger_str,
        "HEIGHT_REF": height_str,
        "SUSPICIOUS_START": req.suspicious_start,
        "SUSPICIOUS_END": req.suspicious_end,
        "LOITER_SECONDS": str(max(3.0, float(req.loiter_seconds))),
        "GEMINI_MODEL": req.gemini_model.strip(),
        "RETENTION_DAYS": str(max(1, int(req.retention_days))),
        "MIN_FREE_GB": str(max(0.5, float(req.min_free_gb))),
        "TELEGRAM_TOKEN": req.telegram_token.strip(),
        "TELEGRAM_CHAT_ID": req.telegram_chat_id.strip(),
    }
    C.update_env(updates)
    supa.sync_settings_cloud(updates)
    return {"ok": True}


@app.get("/api/schema-sql")
def schema_sql(user: dict = Depends(require_auth)):
    p = C.BASE_DIR / "supabase_schema.sql"
    if not p.is_file():
        raise HTTPException(404)
    return Response(content=p.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8")
