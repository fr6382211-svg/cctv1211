"""Website dashboard CCTV + PWA + API: Auth (Supabase / lokal / Bridge Tunnel), Live,
Kejadian AI, Analitik, Galeri, Pengaturan Visual, serta Diagnostik & Scan Kamera LAN."""
import asyncio
import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
import urllib.parse
from datetime import datetime
import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
import ai_client
import cam_net
import config as C
import integrations
import supa
import web_ui

KINDS = {"foto": "*.jpg", "klip": "*.mp4", "rekaman": "*.mp4"}
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_cache = {
    "t": 0.0, "v": None, "rec_t": 0.0, "rec_newest": 0.0,
    "ts_t": 0.0, "ts_ip": "", "sus_t": 0.0, "sus": None,
    "tun_fail_t": 0.0, "tun_fail_url": "",
}


class _VercelPathNormalizeMiddleware:
    """Normalisasi path ASGI pada Vercel Serverless Functions (rewrite __vp & /api/index)."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            qs_raw = scope.get("query_string", b"").decode("latin-1")
            vp = None
            if "__vp=" in qs_raw:
                pairs = urllib.parse.parse_qsl(qs_raw, keep_blank_values=True)
                kept = []
                for k, v in pairs:
                    if k == "__vp" and vp is None:
                        vp = v
                    else:
                        kept.append((k, v))
                scope = dict(scope)
                scope["query_string"] = urllib.parse.urlencode(kept, doseq=True).encode("latin-1")
            else:
                scope = dict(scope)

            path = ("/" + vp.lstrip("/")) if vp is not None else scope.get("path", "/")
            if path in ("/api/index", "/api/index.py"):
                path = "/"
            elif path.startswith("/api/index/"):
                path = path[len("/api/index"):]
            elif path.startswith("/api/index.py/"):
                path = path[len("/api/index.py"):]

            scope["path"] = path
            scope["raw_path"] = urllib.parse.quote(path, safe="/:@!$&'()*+,;=-._~").encode("latin-1")
        await self.app(scope, receive, send)


app.add_middleware(_VercelPathNormalizeMiddleware)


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
    instant_alarm: bool = False
    gemini_model: str = ""
    retention_days: int = 7
    min_free_gb: float = 5.0
    telegram_token: str = ""
    telegram_chat_id: str = ""


class AlarmReq(BaseModel):
    instant_alarm: bool


class CameraConfigReq(BaseModel):
    rtsp_url: str = ""
    host: str = ""
    port: int = 554
    path: str = ""
    transport: str = "auto"
    test_only: bool = False


class AiAskReq(BaseModel):
    question: str
    days: int = 7


class IntegrationsReq(BaseModel):
    telegram_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""
    ntfy_topic: str = ""
    ntfy_server: str = "https://ntfy.sh"
    fonnte_token: str = ""
    wa_target: str = ""
    custom_webhook_url: str = ""
    webhook_secret: str = ""


class IntegrationTestReq(BaseModel):
    channel: str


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


def _is_bridge_request(request: Request) -> bool:
    bk = request.headers.get("x-bridge-key", "")
    return bool(bk and secrets.compare_digest(bk, C.bridge_key()))


def _resolve_user_sync(request: Request) -> tuple[dict | None, str, tuple[str, str] | None]:
    """Verifikasi sesi user secara sinkron; mengembalikan (user, jwt_token, new_cookies)."""
    if _is_bridge_request(request):
        return {"email": "bridge@cloud", "bridge": True}, "", None
    auth_hdr = request.headers.get("authorization", "")
    token = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else request.cookies.get("cctv_access", "")
    if C.has_supabase():
        if token:
            u = supa.verify_jwt(token)
            if u:
                return u, token, None
        rt = request.cookies.get("cctv_refresh", "")
        if rt:
            refreshed = supa.refresh_session(rt)
            if refreshed and refreshed.get("access_token"):
                new_tok = refreshed["access_token"]
                u = supa.verify_jwt(new_tok)
                if u:
                    return u, new_tok, (new_tok, refreshed.get("refresh_token", rt))
        return None, "", None
    u = _verify_local_token(token) if token else None
    return u, "", None


async def _extract_user(request: Request, response: Response) -> dict | None:
    """Async dependency: set ContextVar JWT langsung pada event-loop context agar terbawa ke threadpool route."""
    supa.current_user_token.set("")
    u, tok, new_cookies = await asyncio.to_thread(_resolve_user_sync, request)
    if new_cookies:
        _set_auth_cookies(response, new_cookies[0], new_cookies[1])
    if u and tok:
        supa.current_user_token.set(tok)
    return u


async def optional_user(request: Request, response: Response) -> dict | None:
    return await _extract_user(request, response)


async def require_auth(request: Request, response: Response) -> dict:
    u = await _extract_user(request, response)
    if not u:
        raise HTTPException(401, "Sesi tidak valid atau sudah berakhir.")
    return u


def _authorize_media(request: Request, response: Response, rel_path: str):
    supa.current_user_token.set("")
    b_exp = request.query_params.get("b_exp", "")
    b_sig = request.query_params.get("b_sig", "")
    if b_exp and b_sig and C.verify_bridge_media(rel_path, b_exp, b_sig):
        return True
    u, tok, new_cookies = _resolve_user_sync(request)
    if new_cookies:
        _set_auth_cookies(response, new_cookies[0], new_cookies[1])
    if u:
        if tok:
            supa.current_user_token.set(tok)
        return True
    raise HTTPException(401, "Sesi tidak valid atau sudah berakhir.")


def _tunnel_bridge_ready(request: Request) -> tuple[str, str]:
    if not C.IS_VERCEL or _is_bridge_request(request):
        return "", ""
    tun, bkey = supa.get_cloud_tunnel_info()
    if not tun:
        return "", ""
    now = time.time()
    if _cache["tun_fail_url"] == tun and (now - _cache["tun_fail_t"] < 6.0):
        return "", ""
    return tun, (bkey or C.bridge_key())


def _mark_tunnel_failed(tun: str):
    _cache["tun_fail_url"] = tun
    _cache["tun_fail_t"] = time.time()


# ---------- Rute Publik (Login, PWA & Unduh APK Android) ----------
@app.get("/CCTV-Satpam.apk")
def download_apk():
    p = C.BASE_DIR / "CCTV-Satpam.apk"
    if not p.is_file():
        raise HTTPException(404, "File APK belum tersedia.")
    return FileResponse(
        p,
        filename="CCTV-Satpam.apk",
        media_type="application/vnd.android.package-archive",
    )


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": "CCTV Satpam",
        "short_name": "CCTV Satpam",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#070a0f",
        "theme_color": "#070a0f",
        "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
    }, media_type="application/manifest+json")


@app.get("/icon.svg")
def icon_svg():
    return Response(content=web_ui.ICON_SVG, media_type="image/svg+xml")


@app.get("/sw.js")
def service_worker():
    return Response(content=web_ui.SW_JS, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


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
        rs = json.loads((C.DATA / "rec_status.json").read_text(encoding="utf-8"))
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


def _latest_suspicious_meta(now: float) -> dict | None:
    if now - _cache["sus_t"] < 6:
        return _cache["sus"]
    ev = supa.query_events(suspicious_only=True, limit=1)
    res = None
    if ev["items"]:
        it = ev["items"][0]
        res = {
            "uid": it["uid"],
            "detected_at": it["detected_at"],
            "label": it["label"],
            "reasons": it["reasons"],
        }
    _cache.update(sus_t=now, sus=res)
    return res


def _local_tunnel_url() -> str:
    try:
        p = C.DATA / "tunnel_url.txt"
        if p.is_file() and (time.time() - p.stat().st_mtime < 3600):
            return p.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        pass
    return ""


# ---------- Rute Terlindungi ----------
@app.get("/", response_class=HTMLResponse)
def index(user: dict | None = Depends(optional_user)):
    if not user:
        return RedirectResponse("/login", status_code=302)
    return web_ui.DASHBOARD_HTML


@app.get("/api/status")
def status(request: Request, user: dict = Depends(require_auth)):
    now = time.time()
    sb = supa.supabase_status()
    if sb.get("configured") and C.SUPABASE_URL:
        proj = C.SUPABASE_URL.replace("https://", "").split(".")[0]
        sb["sql_editor_url"] = f"https://supabase.com/dashboard/project/{proj}/sql/new"

    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/status", headers={"X-Bridge-Key": bkey}, timeout=4.5)
                if r.status_code == 200:
                    d = r.json()
                    d["is_vercel"] = True
                    d["tunnel_active"] = True
                    d["user_email"] = user.get("email", "")
                    d["supabase"] = sb
                    return d
            except Exception:
                _mark_tunnel_failed(tun)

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
            "tunnel_active": False,
            "detektor": online and bool(cam.get("detector_ok")),
            "stream": online and bool(cam.get("stream_ok")),
            "perekam": online and bool(cam.get("recording")),
            "fps": float(cam.get("fps") or 0),
            "last_person": last_ev,
            "latest_suspicious": _latest_suspicious_meta(now),
            "instant_alarm": C.INSTANT_ALARM,
            "disk_free_gb": round(float(cam.get("disk_free_gb") or 0), 1),
            "disk_total_gb": round(float(cam.get("disk_total_gb") or 0), 1),
            "retensi_hari": C.RETENTION_DAYS,
            "isi": {"foto": {"n": ev_head["total"], "gb": 0}, "klip": {"n": 0, "gb": 0}, "rekaman": {"n": 0, "gb": 0}},
            "user_email": user.get("email", ""),
            "supabase": sb,
            "gemini_on": C.has_ai_vision(),
            "ai_label": C.active_ai_label(),
            "tailscale_ip": "",
            "web_port": C.WEB_PORT,
            "camera_diag": {"ok": online and bool(cam.get("stream_ok")), "message": "Tunnel laptop rumah sedang offline"},
        }

    try:
        s = json.loads((C.DATA / "status.json").read_text(encoding="utf-8"))
    except Exception:
        s = {}
    d = shutil.disk_usage(C.DATA)
    tun_local = _local_tunnel_url()
    lp_raw = s.get("last_person")
    lp_str = datetime.fromtimestamp(lp_raw).strftime("%d-%m-%Y %H:%M:%S") if lp_raw else None
    diag = cam_net.read_diag()
    return {
        "is_vercel": False,
        "tunnel_active": bool(tun_local),
        "detektor": now - s.get("ts", 0) < 20,
        "stream": bool(s.get("stream")) and now - s.get("ts", 0) < 20,
        "perekam": _recorder_alive(now),
        "fps": round(float(s.get("fps") or 0), 1),
        "last_person": lp_str,
        "latest_suspicious": _latest_suspicious_meta(now),
        "instant_alarm": C.INSTANT_ALARM,
        "disk_free_gb": round(d.free / 1e9, 1),
        "disk_total_gb": round(d.total / 1e9, 1),
        "retensi_hari": C.RETENTION_DAYS,
        "isi": storage_stats(),
        "user_email": user.get("email", ""),
        "supabase": sb,
        "gemini_on": C.has_ai_vision(),
        "ai_label": C.active_ai_label(),
        "tailscale_ip": _cached_tailscale_ip(now),
        "web_port": C.WEB_PORT,
        "camera_diag": diag,
    }


@app.post("/api/alarm")
def toggle_alarm(req: AlarmReq, request: Request, user: dict = Depends(require_auth)):
    val = "1" if req.instant_alarm else "0"
    C.update_env({"INSTANT_ALARM": val})
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged["INSTANT_ALARM"] = val
    supa.sync_settings_cloud(merged)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(f"{tun}/api/alarm", json={"instant_alarm": req.instant_alarm}, headers={"X-Bridge-Key": bkey}, timeout=4.0)
            except Exception:
                pass
    return {"ok": True, "instant_alarm": req.instant_alarm}


@app.get("/api/camera/config")
def get_camera_config(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            return {"tunnel_active": False, "masked_url": "", "host": "", "port": 554, "path": "", "transport": "auto", "diag": {"ok": False, "message": "Laptop rumah sedang offline"}}
        try:
            r = httpx.get(f"{tun}/api/camera/config", headers={"X-Bridge-Key": bkey}, timeout=5.0)
            if r.status_code == 200:
                d = r.json()
                d["tunnel_active"] = True
                return d
        except Exception:
            _mark_tunnel_failed(tun)
        return {"tunnel_active": False, "masked_url": "", "host": "", "port": 554, "path": "", "transport": "auto", "diag": {"ok": False, "message": "Gagal menghubungi laptop rumah"}}

    C.reload_settings()
    info = cam_net.parse_rtsp(C.RTSP)
    return {
        "tunnel_active": True,
        "masked_url": cam_net.mask_rtsp(C.RTSP),
        "host": info["host"] if info["valid"] else "",
        "port": info["port"] if info["valid"] else 554,
        "path": info["path"] if info["valid"] else "/h264_stream",
        "transport": C.RTSP_TRANSPORT,
        "diag": cam_net.read_diag(),
    }


@app.post("/api/camera/scan")
def scan_camera(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah sedang offline. Pastikan run_all.bat berjalan di laptop rumah.")
        try:
            r = httpx.post(f"{tun}/api/camera/scan", headers={"X-Bridge-Key": bkey}, timeout=20.0)
            if r.status_code == 200:
                return r.json()
            raise HTTPException(r.status_code, "Gagal memindai kamera di jaringan rumah.")
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi tunnel laptop rumah.")

    C.reload_settings()
    found = cam_net.scan_lan_cameras(C.RTSP)
    # Jangan pernah kirim password mentah ke browser; kirim ip, port, path & masked_url saja
    safe_items = [
        {
            "ip": x["ip"],
            "port": x["port"],
            "path": x["path"],
            "verified": x["verified"],
            "auth_failed": x["auth_failed"],
            "is_current": x["is_current"],
            "masked_url": x["masked_url"],
        }
        for x in found
    ]
    return {"ok": True, "cameras": safe_items, "lan_ips": C.lan_ips()}


@app.post("/api/camera/config")
def update_camera_config(req: CameraConfigReq, request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah sedang offline, tidak bisa memperbarui pengaturan kamera.")
        try:
            r = httpx.post(f"{tun}/api/camera/config", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=12.0)
            if r.status_code == 200:
                return r.json()
            detail = r.json().get("detail", "Gagal memperbarui kamera.") if "json" in r.headers.get("content-type", "") else "Gagal memperbarui kamera."
            raise HTTPException(r.status_code, detail)
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")

    C.reload_settings()
    old_info = cam_net.parse_rtsp(C.RTSP)
    target_url = req.rtsp_url.strip()
    if not target_url and req.host.strip():
        if old_info["valid"]:
            target_url = cam_net.build_rtsp_url(
                C.RTSP,
                new_host=req.host.strip(),
                new_port=req.port or old_info["port"],
                new_path=req.path.strip() or old_info["path"],
            )
        else:
            p = req.path.strip() or "/h264_stream"
            if not p.startswith("/"):
                p = "/" + p
            target_url = f"rtsp://{req.host.strip()}:{req.port or 554}{p}"
    elif not target_url:
        target_url = C.RTSP

    tr = req.transport.strip().lower()
    if tr not in ("auto", "tcp", "udp"):
        tr = "auto"

    probe = cam_net.probe_rtsp_fast(target_url, timeout=3.5)
    final_url = probe.get("url") or target_url
    if req.test_only:
        return {"ok": bool(probe.get("ok")), "probe": {k: v for k, v in probe.items() if k != "url"}, "masked_url": cam_net.mask_rtsp(final_url)}

    if not cam_net.parse_rtsp(final_url)["valid"]:
        raise HTTPException(400, "Format URL RTSP tidak valid (contoh: rtsp://admin:KODE@192.168.1.3:554/h264_stream).")

    updates = {"RTSP_URL": final_url, "RTSP_TRANSPORT": tr}
    if C.DETECT_RTSP and C.DETECT_RTSP != C.RTSP and old_info["valid"]:
        d_info = cam_net.parse_rtsp(C.DETECT_RTSP)
        new_info = cam_net.parse_rtsp(final_url)
        if d_info["valid"] and d_info["host"] == old_info["host"] and new_info["valid"]:
            updates["DETECT_RTSP_URL"] = cam_net.build_rtsp_url(C.DETECT_RTSP, new_host=new_info["host"])
    C.update_env(updates)
    cam_net.write_diag(
        "config", bool(probe.get("ok")),
        "Kamera diperbarui & aktif" if probe.get("ok") else probe.get("error", "URL disimpan, menunggu kamera merespons"),
        final_url,
    )
    return {
        "ok": True,
        "verified": bool(probe.get("ok")),
        "message": "Kamera terverifikasi & langsung aktif!" if probe.get("ok") else (probe.get("error") or "Disimpan, mencoba menghubungkan ulang..."),
        "masked_url": cam_net.mask_rtsp(final_url),
        "transport": tr,
    }


@app.get("/api/events")
def get_events(
    category: str = "",
    suspicious: int = 0,
    date: str = "",
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_auth),
):
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise HTTPException(400)
    return supa.query_events(category=category, suspicious_only=bool(suspicious), date=date, offset=offset, limit=limit, q=q)


@app.get("/api/analytics")
def get_analytics(days: int = Query(7, ge=1, le=90), user: dict = Depends(require_auth)):
    return supa.compute_analytics(days=days)


@app.get("/api/events/export.csv")
def export_csv(days: int = Query(30, ge=1, le=365), user: dict = Depends(require_auth)):
    csv_text = supa.export_events_csv(days=days)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cctv_kejadian_{days}hari.csv"'},
    )


@app.delete("/api/events/{uid}")
def remove_event(uid: str, user: dict = Depends(require_auth)):
    supa.delete_event(uid)
    _cache["sus_t"] = 0
    return {"ok": True}


@app.get("/api/list/{kind}")
def list_files(
    request: Request,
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
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(
                    f"{tun}/api/list/{kind}",
                    params={"date": date, "offset": offset, "limit": limit},
                    headers={"X-Bridge-Key": bkey},
                    timeout=6.0,
                )
                if r.status_code == 200:
                    data = r.json()
                    for it in data.get("items", []):
                        nm = it.get("name", "")
                        q_nm = urllib.parse.quote(nm)
                        exp, sig = C.sign_bridge_media(f"{kind}/{nm}", ttl=7200, key_override=bkey)
                        it["url"] = f"{tun}/files/{kind}/{q_nm}?b_exp={exp}&b_sig={sig}"
                        if it.get("thumb"):
                            texp, tsig = C.sign_bridge_media(f"thumb/{kind}/{nm}", ttl=7200, key_override=bkey)
                            it["thumb_url"] = f"{tun}/thumb/{kind}/{q_nm}?b_exp={texp}&b_sig={tsig}"
                    data["is_vercel"] = True
                    data["tunnel_active"] = True
                    return data
            except Exception:
                _mark_tunnel_failed(tun)

        if kind == "rekaman":
            return {"items": [], "total": 0, "has_more": False, "is_vercel": True, "tunnel_active": False}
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
        return {"items": items, "total": ev["total"], "has_more": ev["has_more"], "is_vercel": True, "tunnel_active": False}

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
def get_file(kind: str, name: str, request: Request, response: Response, dl: int = 0):
    clean_name = name.replace("\\", "/").split("/")[-1]
    _authorize_media(request, response, f"{kind}/{clean_name}")
    p = safe_path(kind, clean_name)
    hdrs = {"Access-Control-Allow-Origin": "*"}
    return FileResponse(p, filename=p.name, headers=hdrs) if dl else FileResponse(p, headers=hdrs)


@app.get("/thumb/{kind}/{name}")
def get_thumb(kind: str, name: str, request: Request, response: Response):
    clean_name = name.replace("\\", "/").split("/")[-1]
    _authorize_media(request, response, f"thumb/{kind}/{clean_name}")
    t = thumb_of(kind, safe_path(kind, clean_name))
    if not t.is_file():
        raise HTTPException(404)
    return FileResponse(t, headers={"Access-Control-Allow-Origin": "*"})


@app.get("/live.jpg")
def live(request: Request, response: Response):
    _authorize_media(request, response, "live.jpg")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/live.jpg", headers={"X-Bridge-Key": bkey}, timeout=4.5)
                if r.status_code == 200 and r.content:
                    return Response(
                        content=r.content,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-store", "X-Live-Source": "tunnel"},
                    )
            except Exception:
                _mark_tunnel_failed(tun)
        jpg = supa.fetch_live_bytes()
        if not jpg:
            raise HTTPException(404)
        return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Live-Source": "storage"})
    p = C.DATA / "live.jpg"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})


@app.delete("/api/files/{kind}/{name}")
def delete_file(kind: str, name: str, request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Tunnel laptop rumah sedang offline.")
        r = httpx.delete(
            f"{tun}/api/files/{kind}/{urllib.parse.quote(name)}",
            headers={"X-Bridge-Key": bkey},
            timeout=6.0,
        )
        if r.status_code != 200:
            detail = r.json().get("detail", "Gagal menghapus di server rumah.") if "json" in r.headers.get("content-type", "") else "Gagal menghapus."
            raise HTTPException(r.status_code, detail)
        return {"ok": True}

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
    active_model = ""
    if C.AI_PROVIDER != "off":
        if C.AI_PROVIDER == "deepseek" or (C.AI_PROVIDER == "auto" and C.has_deepseek()):
            active_model = C.DEEPSEEK_MODEL
        elif C.has_gemini():
            active_model = C.GEMINI_MODEL
        else:
            active_model = C.DEEPSEEK_MODEL or C.GEMINI_MODEL
    return {
        "detect_classes": list(C.DETECT_CLASSES),
        "roi": list(C.ROI),
        "danger_roi": list(C.DANGER_ROI) if C.DANGER_ROI else None,
        "height_ref": list(C.HEIGHT_REF) if C.HEIGHT_REF else None,
        "suspicious_start": C.SUSPICIOUS_START,
        "suspicious_end": C.SUSPICIOUS_END,
        "loiter_seconds": C.LOITER_SECONDS,
        "instant_alarm": C.INSTANT_ALARM,
        "gemini_enabled": C.AI_PROVIDER != "off" and bool(active_model),
        "gemini_model": active_model or "deepseek-hemat:fast",
        "ai_provider": C.AI_PROVIDER,
        "ai_label": C.active_ai_label(),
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
    sel_ai = req.gemini_model.strip()
    if not sel_ai or sel_ai == "off":
        ai_updates = {"AI_PROVIDER": "off"}
    elif sel_ai.startswith("deepseek"):
        ai_updates = {"AI_PROVIDER": "auto", "DEEPSEEK_MODEL": sel_ai}
    else:
        ai_updates = {"AI_PROVIDER": "gemini", "GEMINI_MODEL": sel_ai}

    updates = {
        "DETECT_CLASSES": ",".join(valid_cats),
        "ROI": roi_str,
        "DANGER_ROI": danger_str,
        "HEIGHT_REF": height_str,
        "SUSPICIOUS_START": req.suspicious_start,
        "SUSPICIOUS_END": req.suspicious_end,
        "LOITER_SECONDS": str(max(3.0, float(req.loiter_seconds))),
        "INSTANT_ALARM": "1" if req.instant_alarm else "0",
        **ai_updates,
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


# ---------- Asisten AI Satpam & Analisis Live ----------
@app.post("/api/ai/analyze-live")
def ai_analyze_live(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/ai/analyze-live", headers={"X-Bridge-Key": bkey}, timeout=32.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        if not C.has_ai_vision():
            raise HTTPException(503, "Laptop server rumah sedang offline atau kunci AI hanya terpasang di laptop lokal.")
        jpg = supa.fetch_live_bytes()
        if not jpg:
            raise HTTPException(404, "Belum ada gambar kamera terbaru untuk dianalisis.")
    else:
        p = C.DATA / "live.jpg"
        if not p.is_file():
            raise HTTPException(404, "Kamera belum mengirim gambar live.")
        jpg = p.read_bytes()

    C.reload_settings()
    if not C.has_ai_vision():
        raise HTTPException(400, "AI Vision belum aktif. Pastikan DEEPSEEK_API_KEY atau GEMINI_API_KEY terisi di .env.")
    res = ai_client.analyze_event_photo(jpg, "Permintaan analisis live langsung dari pengguna")
    if not res:
        raise HTTPException(502, "Analisis AI gagal merespons. Coba lagi sebentar.")
    return {"ok": True, "analysis": res, "checked_at": datetime.now().strftime("%H:%M:%S")}


@app.post("/api/ai/ask")
def ai_ask(req: AiAskReq, request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(
                    f"{tun}/api/ai/ask",
                    json={"question": req.question, "days": req.days},
                    headers={"X-Bridge-Key": bkey},
                    timeout=32.0,
                )
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        if not C.has_ai_vision():
            raise HTTPException(503, "Asisten AI membutuhkan laptop rumah aktif (tunnel terhubung) agar bisa memakai token DeepSeek lokal.")

    C.reload_settings()
    days = max(1, min(30, int(req.days or 7)))
    ev = supa.query_events(limit=20)
    an = supa.compute_analytics(days=days)
    recent_brief = [
        {
            "waktu": it.get("detected_at", ""),
            "objek": it.get("label", ""),
            "mencurigakan": bool(it.get("suspicious")),
            "alasan": it.get("reasons", []),
            "ciri": it.get("colors", []),
            "ringkasan_ai": it.get("ai_summary", ""),
        }
        for it in (ev.get("items") or [])[:15]
    ]
    disk_info = {}
    if not C.IS_VERCEL:
        du = shutil.disk_usage(C.DATA)
        disk_info = {"disk_free_gb": round(du.free / 1e9, 1), "disk_total_gb": round(du.total / 1e9, 1)}
    ctx = {
        "waktu_sekarang": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
        "mode_siaga_penuh": C.INSTANT_ALARM,
        "kamera_diag": cam_net.read_diag() if not C.IS_VERCEL else {},
        "disk": disk_info,
        "ringkasan_analitik": {
            "hari": days,
            "total_kejadian": an.get("total", 0),
            "mencurigakan": an.get("suspicious", 0),
            "per_kategori": an.get("by_category", {}),
            "tag_teratas": an.get("top_tags", [])[:6],
        },
        "kejadian_terbaru": recent_brief,
    }
    return ai_client.ask_security_assistant(req.question, ctx)


# ---------- Hub Integrasi Pihak Ketiga ----------
@app.get("/api/integrations")
def get_integrations(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/integrations", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
        d = integrations.integration_summary()
        d["tunnel_active"] = False
        return d

    C.reload_settings()
    d = integrations.integration_summary()
    d["tunnel_active"] = True
    return d


@app.post("/api/integrations")
def save_integrations(req: IntegrationsReq, request: Request, user: dict = Depends(require_auth)):
    updates = {
        "TELEGRAM_CHAT_ID": req.telegram_chat_id.strip(),
        "DISCORD_WEBHOOK_URL": req.discord_webhook_url.strip(),
        "NTFY_TOPIC": req.ntfy_topic.strip(),
        "NTFY_SERVER": req.ntfy_server.strip() or "https://ntfy.sh",
        "WA_TARGET": req.wa_target.strip(),
        "CUSTOM_WEBHOOK_URL": req.custom_webhook_url.strip(),
    }
    # Hanya timpa token/secret bila pengguna mengisi nilai baru (tidak menimpa dengan kosong saat tidak diubah)
    if req.telegram_token.strip():
        updates["TELEGRAM_TOKEN"] = req.telegram_token.strip()
    if req.fonnte_token.strip():
        updates["FONNTE_TOKEN"] = req.fonnte_token.strip()
    if req.webhook_secret.strip():
        updates["WEBHOOK_SECRET"] = req.webhook_secret.strip()

    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged.update(updates)
    supa.sync_settings_cloud(merged)

    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(f"{tun}/api/integrations", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=8.0)
            except Exception:
                pass
    return {"ok": True, "summary": integrations.integration_summary()}


@app.post("/api/integrations/test")
def test_integration(req: IntegrationTestReq, request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(
                    f"{tun}/api/integrations/test",
                    json={"channel": req.channel},
                    headers={"X-Bridge-Key": bkey},
                    timeout=18.0,
                )
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
        jpg = supa.fetch_live_bytes() or b""
    else:
        C.reload_settings()
        p = C.DATA / "live.jpg"
        jpg = p.read_bytes() if p.is_file() else b""

    ok, msg = integrations.test_channel(req.channel, jpg_bytes=jpg)
    return {"ok": ok, "message": msg}
