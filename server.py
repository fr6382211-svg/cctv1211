"""Website dashboard CCTV + PWA + API: Auth (Supabase / lokal / Bridge Tunnel / Multi-Akun),
Live (WebRTC/MJPEG/Snapshot), PTZ ONVIF, Timeline 24 Jam, Multi-Kamera, Wajah Keluarga,
Cloudflare R2 Backup, Otomasi Smart Home, Kejadian AI, Analitik, Galeri, & Pengaturan."""
import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import shutil
import socket
import time
import urllib.parse
from datetime import datetime
import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel
import ai_client
import audit_log
import automation
import cam_healer
import cam_net
import cameras_cfg
import config as C
import gdrive_backup
import integrations
import ptz_onvif
import r2_backup
import supa
import web_ui

KINDS = {"foto": "*.jpg", "klip": "*.mp4", "rekaman": "*.mp4"}
_BOOT_TS = time.time()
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


class _StandaloneCorsMiddleware:
    """Izinkan akses API lintas-origin dari aplikasi Android Standalone (https://app.cctvsatpam.local)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers_in = {k.lower(): v.decode("latin-1", "ignore") for k, v in scope.get("headers") or []}
        origin = headers_in.get(b"origin", "")
        cors_origin = origin if origin else "*"
        cors_hdrs = [
            (b"access-control-allow-origin", cors_origin.encode("latin-1")),
            (b"access-control-allow-methods", b"GET, POST, PUT, DELETE, OPTIONS"),
            (b"access-control-allow-headers", b"Authorization, Content-Type, X-Bridge-Key"),
            (b"access-control-allow-credentials", b"true"),
            (b"vary", b"Origin"),
        ]
        if scope.get("method") == "OPTIONS" and origin:
            await send({"type": "http.response.start", "status": 204, "headers": cors_hdrs})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_cors(message):
            if message.get("type") == "http.response.start" and origin:
                existing = list(message.get("headers") or [])
                keys = {k.lower() for k, _ in existing}
                for hk, hv in cors_hdrs:
                    if hk not in keys:
                        existing.append((hk, hv))
                message = {**message, "headers": existing}
            await send(message)

        await self.app(scope, receive, send_with_cors)


app.add_middleware(_VercelPathNormalizeMiddleware)
app.add_middleware(_StandaloneCorsMiddleware)


class LoginReq(BaseModel):
    email: str
    password: str


class RefreshReq(BaseModel):
    refresh_token: str


class CreateViewerReq(BaseModel):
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
    face_whitelist_enabled: bool | None = None
    plate_ai_enabled: bool | None = None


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


class RtcOfferReq(BaseModel):
    sdp: str
    type: str = "offer"
    camera_id: str = ""


class PtzMoveReq(BaseModel):
    camera_id: str = ""
    direction: str
    speed: float = 0.5
    duration: float = 0.45


class PtzPresetReq(BaseModel):
    camera_id: str = ""
    action: str = "goto"
    token: str = ""
    name: str = ""


class ExtraCameraReq(BaseModel):
    id: str = ""
    name: str
    rtsp_url: str
    enabled: bool = True


class FaceEnrollReq(BaseModel):
    name: str
    role: str = "Keluarga"
    whitelist: bool = True
    image_b64: str = ""
    from_live: bool = False
    camera_id: str = ""


class FaceToggleReq(BaseModel):
    enabled: bool = True


class R2ConfigReq(BaseModel):
    mode: str = "suspicious"
    endpoint: str = ""
    bucket: str = ""
    access_key_id: str = ""
    secret_access_key: str = ""
    public_url: str = ""


class AutomationReq(BaseModel):
    daily_report_enabled: bool = False
    daily_report_time: str = "07:00"
    ptz_patrol: dict | None = None
    rules: list[dict] = []


class RolesReq(BaseModel):
    admin_emails: str = ""
    viewer_emails: str = ""


class PlateUpsertReq(BaseModel):
    plate_number: str
    owner_label: str = ""
    status: str = "normal"
    vehicle_type: str = ""
    vehicle_brand: str = ""
    vehicle_model: str = ""
    vehicle_color: str = ""
    notes: str = ""


class GDriveConfigReq(BaseModel):
    mode: str = "all_with_24h"
    webhook_url: str = ""
    webhook_secret: str = ""
    folder_name: str = "CCTV-Satpam"
    folder_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    refresh_token: str = ""
    delete_local_after_upload: bool = True
    quota_gb: float = 100.0
    quota_keep_pct: int = 85


class AIConfigReq(BaseModel):
    ai_provider: str = "deepseek"
    deepseek_api_key: str = ""
    deepseek_api_key_2: str = ""
    deepseek_base_url: str = "https://tokenai.lingkarmaya.id/v1"
    deepseek_model: str = "deepseek-hemat:v4-flash"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"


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
        return {"email": msg.split("|")[0], "role": "admin"}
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
        return {"email": "bridge@cloud", "bridge": True, "role": "admin"}, "", None
    auth_hdr = request.headers.get("authorization", "")
    qp = getattr(request, "query_params", None) or {}
    token = (
        auth_hdr[7:].strip()
        if auth_hdr.lower().startswith("bearer ")
        else (request.cookies.get("cctv_access", "") or qp.get("access_token", ""))
    )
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


async def require_admin(user: dict = Depends(require_auth)) -> dict:
    if user.get("role") == "viewer":
        raise HTTPException(403, "Akses khusus Admin. Akun Keluarga hanya dapat memantau.")
    return user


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


@app.get("/CCTV-Satpam-v10.apk")
def download_apk_v10():
    p = C.BASE_DIR / "CCTV-Satpam-v10.apk"
    if not p.is_file():
        raise HTTPException(404, "File APK v10 belum tersedia.")
    return FileResponse(p, filename="CCTV-Satpam-v10.apk", media_type="application/vnd.android.package-archive")


_UPDATE_V10_BAT = '@echo off\nsetlocal EnableDelayedExpansion\ntitle UPDATE OTOMATIS KE CCTV SATPAM v10 (TANPA GIT & TANPA KEYBOARD)\n\necho ==============================================================\necho   UPDATE OTOMATIS KE CCTV SATPAM v10 (TANPA GIT, CUKUP KLIK!)\necho   Tidak perlu mengetik apa pun. Tunggu sampai selesai...\necho ==============================================================\necho.\n\nrem 1. Cari folder proyek CCTV Satpam secara otomatis\nset "PROJ="\nfor %%D in (\n    "%~dp0"\n    "%USERPROFILE%\\Documents\\cctvv"\n    "%USERPROFILE%\\Desktop\\cctvv"\n    "C:\\cctvv"\n    "D:\\cctvv"\n) do (\n    if not defined PROJ if exist "%%~D\\run_all.bat" set "PROJ=%%~D"\n)\nif not defined PROJ (\n    for /f "delims=" %%F in (\'where /r "%USERPROFILE%" run_all.bat 2^>nul\') do (\n        if not defined PROJ set "PROJ=%%~dpF"\n    )\n)\nif not defined PROJ (\n    echo [GAGAL] Folder proyek CCTV ^(run_all.bat^) tidak ditemukan.\n    timeout /t 12 /nobreak >nul\n    exit /b 1\n)\nif "%PROJ:~-1%"=="\\" set "PROJ=%PROJ:~0,-1%"\necho [1/4] Folder CCTV ditemukan: "%PROJ%"\ncd /d "%PROJ%"\n\necho [2/4] Mengunduh kode terbaru CCTV Satpam v10 dari GitHub ^(tanpa git^)...\npowershell -NoProfile -ExecutionPolicy Bypass -Command ^\n  "$ErrorActionPreference=\'Stop\'; $ProgressPreference=\'SilentlyContinue\'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; " ^\n  "$zip=Join-Path $env:TEMP \'cctv_v10_repo.zip\'; $ext=Join-Path $env:TEMP \'cctv_v10_repo_ext\'; " ^\n  "Invoke-WebRequest -Uri \'https://github.com/fr6382211-svg/cctv1211/archive/refs/heads/v10.zip\' -OutFile $zip -UseBasicParsing; " ^\n  "if(Test-Path $ext){Remove-Item $ext -Recurse -Force}; Expand-Archive -Path $zip -DestinationPath $ext -Force; " ^\n  "$src=Get-ChildItem -Path $ext -Directory | Select-Object -First 1; " ^\n  "$v10src=Join-Path $src.FullName \'v10\'; if(-not (Test-Path $v10src)){throw \'Folder v10 tidak ditemukan di ZIP\'}; " ^\n  "$v10dst=Join-Path \'%PROJ%\' \'v10\'; Copy-Item -Path $v10src -Destination \'%PROJ%\' -Recurse -Force; " ^\n  "Remove-Item $zip -Force -ErrorAction SilentlyContinue; Remove-Item $ext -Recurse -Force -ErrorAction SilentlyContinue; " ^\n  "Write-Host \'      Kode v10 berhasil diperbarui! (.env, data, dan venv aman)\'"\nif errorlevel 1 (\n    echo [GAGAL] Unduhan v10 dari GitHub gagal. Cek koneksi internet laptop lama.\n    timeout /t 12 /nobreak >nul\n    exit /b 1\n)\n\necho [3/4] Memperbarui Auto-Start Windows ke v10...\npowershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath(\'Startup\')+\'\\CCTV Satpam.lnk\'); $s.TargetPath=\'%PROJ%\\v10\\scripts\\run_v10.bat\'; $s.WorkingDirectory=\'%PROJ%\'; $s.WindowStyle=7; $s.Save()" >nul 2>&1\n\necho [4/4] Menjalankan perpindahan aman ke v10 ^(auto-rollback 2 menit^)...\ncall "%PROJ%\\v10\\scripts\\switch_to_v10.bat"\nexit /b %errorlevel%\n'


@app.get("/update-v10.bat")
def download_update_v10_bat():
    p = C.BASE_DIR / "UPDATE_KE_V10_KLIK_GANDA.bat"
    data = p.read_bytes() if p.is_file() else _UPDATE_V10_BAT.encode("utf-8")
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="UPDATE_KE_V10_KLIK_GANDA.bat"'},
    )


@app.get("/api/app-version")
def app_version():
    p = C.BASE_DIR / "CCTV-Satpam.apk"
    return {
        "version": "9.0",
        "version_code": 10,
        "standalone": True,
        "download_url": "/CCTV-Satpam.apk",
        "size_kb": round(p.stat().st_size / 1024, 1) if p.is_file() else 0,
        "highlights": [
            "AI Self-Healing CCTV v9.0: Otomatis berburu & memulihkan kamera offline bersama Wi-Fi LAN + DeepSeek AI",
            "Multi-Key DeepSeek Load Balancer (2 API Key x 5 Model Auto-Failover, tanpa error Gemini 403)",
            "Google Drive Cloud-First: Upload SEMUA (rekaman 24 jam, klip, foto, database) + auto-hapus lokal + pemutar Drive",
            "Enterprise Command Center: NOC Telemetry, Audit Trail SQLite+CSV, Cloudflare R2 10 GB & Patroli PTZ 21:00-05:00",
            "Hak Akses Ketat Admin/View-Only & Installer 1-Klik Otomatis",
        ],
    }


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
    em = req.email.strip().lower()
    _set_auth_cookies(response, sess["access_token"], sess.get("refresh_token", ""))
    return {
        "ok": True,
        "access_token": sess["access_token"],
        "refresh_token": sess.get("refresh_token", ""),
        "email": em,
        "role": "admin",
    }


@app.post("/api/auth/login")
async def auth_login(req: LoginReq, response: Response):
    em = req.email.strip().lower()
    if C.has_supabase():
        if C.IS_VERCEL:
            supa.sync_roles_from_cloud()
        try:
            sess = await asyncio.to_thread(supa.sign_in, em, req.password)
        except PermissionError as e:
            await asyncio.sleep(1.0)
            raise HTTPException(401, str(e))
        _set_auth_cookies(response, sess["access_token"], sess.get("refresh_token", ""))
        supa.sync_roles_from_cloud(sess["access_token"])
        return {
            "ok": True,
            "access_token": sess["access_token"],
            "refresh_token": sess.get("refresh_token", ""),
            "email": em,
            "role": supa.role_for_email(em),
        }

    ok = (secrets.compare_digest(req.email.encode(), C.WEB_USER.encode())
          and secrets.compare_digest(req.password.encode(), C.WEB_PASS.encode()))
    if not ok or not C.WEB_PASS:
        await asyncio.sleep(1.0)
        raise HTTPException(401, "Username atau password salah.")
    tok = _local_token(req.email)
    _set_auth_cookies(response, tok)
    return {"ok": True, "access_token": tok, "refresh_token": "", "email": req.email, "role": "admin"}


@app.post("/api/auth/refresh")
async def auth_refresh(req: RefreshReq, response: Response):
    if not C.has_supabase() or not req.refresh_token:
        raise HTTPException(401, "Refresh token tidak valid.")
    refreshed = await asyncio.to_thread(supa.refresh_session, req.refresh_token)
    if not refreshed or not refreshed.get("access_token"):
        raise HTTPException(401, "Sesi telah berakhir, silakan masuk kembali.")
    new_tok = refreshed["access_token"]
    new_rt = refreshed.get("refresh_token", req.refresh_token)
    u = await asyncio.to_thread(supa.verify_jwt, new_tok)
    if not u:
        raise HTTPException(401, "Akun tidak memiliki akses.")
    _set_auth_cookies(response, new_tok, new_rt)
    return {
        "ok": True,
        "access_token": new_tok,
        "refresh_token": new_rt,
        "email": u.get("email", ""),
        "role": u.get("role", "viewer"),
    }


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


def _go2rtc_alive() -> bool:
    if C.IS_VERCEL or not C.ENABLE_WEBRTC:
        return False
    try:
        with socket.create_connection(("127.0.0.1", C.GO2RTC_PORT), timeout=0.25):
            return True
    except OSError:
        return False


@app.get("/api/status")
def status(request: Request, user: dict = Depends(require_auth)):
    now = time.time()
    sb = supa.supabase_status()
    if sb.get("configured") and C.SUPABASE_URL:
        proj = C.SUPABASE_URL.replace("https://", "").split(".")[0]
        sb["sql_editor_url"] = f"https://supabase.com/dashboard/project/{proj}/sql/new"
    role = user.get("role", "admin")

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
                    d["user_role"] = role
                    d["supabase"] = sb
                    if "cameras" not in d:
                        d["cameras"] = [{"id": C.CAMERA_ID, "name": "Kamera Utama", "primary": True, "enabled": True}]
                    d.setdefault("webrtc_ready", False)
                    d.setdefault("ptz_patrol", automation.patrol_status())
                    return d
            except Exception:
                _mark_tunnel_failed(tun)

        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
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
            "user_role": role,
            "cameras": [{"id": C.CAMERA_ID, "name": "Kamera Utama", "primary": True, "enabled": True}],
            "webrtc_ready": False,
            "ptz_patrol": automation.patrol_status(),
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
        "user_role": role,
        "cameras": cameras_cfg.list_cameras(include_secrets=False),
        "webrtc_ready": _go2rtc_alive(),
        "ptz_patrol": automation.patrol_status(),
        "supabase": sb,
        "gemini_on": C.has_ai_vision(),
        "ai_label": C.active_ai_label(),
        "tailscale_ip": _cached_tailscale_ip(now),
        "web_port": C.WEB_PORT,
        "camera_diag": diag,
    }


@app.post("/api/alarm")
def toggle_alarm(req: AlarmReq, request: Request, user: dict = Depends(require_admin)):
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
def get_camera_config(request: Request, user: dict = Depends(require_admin)):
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
def scan_camera(request: Request, user: dict = Depends(require_admin)):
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
def update_camera_config(req: CameraConfigReq, request: Request, user: dict = Depends(require_admin)):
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
    camera_id: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_auth),
):
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise HTTPException(400)
    return supa.query_events(category=category, suspicious_only=bool(suspicious), date=date, offset=offset, limit=limit, q=q, camera_id=camera_id)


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
def remove_event(uid: str, user: dict = Depends(require_admin)):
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
def live(request: Request, response: Response, camera_id: str = ""):
    _authorize_media(request, response, "live.jpg")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                qs = f"?camera_id={urllib.parse.quote(camera_id)}" if camera_id else ""
                r = httpx.get(f"{tun}/live.jpg{qs}", headers={"X-Bridge-Key": bkey}, timeout=4.5)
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
    p = cameras_cfg.live_jpg_path(camera_id)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})


@app.delete("/api/files/{kind}/{name}")
def delete_file(kind: str, name: str, request: Request, user: dict = Depends(require_admin)):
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
def get_settings(user: dict = Depends(require_admin)):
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
        "face_whitelist_enabled": C.FACE_WHITELIST_ENABLED,
        "plate_ai_enabled": C.PLATE_AI_ENABLED,
    }


@app.post("/api/settings")
def save_settings(req: SettingsReq, user: dict = Depends(require_admin)):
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
    if req.face_whitelist_enabled is not None:
        updates["FACE_WHITELIST_ENABLED"] = "1" if req.face_whitelist_enabled else "0"
    if req.plate_ai_enabled is not None:
        updates["PLATE_AI_ENABLED"] = "1" if req.plate_ai_enabled else "0"
    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged.update(updates)
    supa.sync_settings_cloud(merged)
    return {"ok": True}


@app.get("/api/schema-sql")
def schema_sql(user: dict = Depends(require_admin)):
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
    pl = supa.query_plates(sort="frequent", limit=10)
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
        "plat_kendaraan_tersering": [
            {
                "plat": p["plate_number"], "lewat": p["visit_count"], "jenis": p["vehicle_type"],
                "model": p["full_model"], "warna": p["vehicle_color"], "pemilik": p["owner_label"], "status": p["status"],
            }
            for p in (pl.get("items") or [])[:8]
        ],
        "kejadian_terbaru": recent_brief,
    }
    return ai_client.ask_security_assistant(req.question, ctx)


# ---------- Hub Integrasi Pihak Ketiga ----------
@app.get("/api/integrations")
def get_integrations(request: Request, user: dict = Depends(require_admin)):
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
def save_integrations(req: IntegrationsReq, request: Request, user: dict = Depends(require_admin)):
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
def test_integration(req: IntegrationTestReq, request: Request, user: dict = Depends(require_admin)):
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


# ---------- Fase 2: WebRTC (go2rtc), MJPEG Stream, ONVIF PTZ & Timeline 24 Jam ----------
@app.post("/api/rtc/offer")
def rtc_offer(req: RtcOfferReq, request: Request, user: dict = Depends(require_auth)):
    cam_id = (req.camera_id or C.CAMERA_ID).strip() or C.CAMERA_ID
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah sedang offline; gunakan mode Hemat/Snapshot.")
        try:
            r = httpx.post(
                f"{tun}/api/rtc/offer",
                json={"sdp": req.sdp, "type": req.type, "camera_id": cam_id},
                headers={"X-Bridge-Key": bkey},
                timeout=8.0,
            )
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                raise HTTPException(503, "Perbarui aplikasi di laptop rumah (install.bat + run_all.bat) agar WebRTC aktif.")
            detail = r.json().get("detail", "WebRTC gagal tersambung.") if "json" in r.headers.get("content-type", "") else "WebRTC belum siap."
            raise HTTPException(r.status_code, detail)
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi mesin WebRTC laptop rumah.")

    if not _go2rtc_alive():
        raise HTTPException(503, "Mesin go2rtc WebRTC belum aktif. Jalankan install.bat untuk memasang go2rtc.exe, atau pakai mode MJPEG.")
    try:
        r = httpx.post(
            f"http://127.0.0.1:{C.GO2RTC_PORT}/api/webrtc?src={urllib.parse.quote(cam_id)}",
            content=req.sdp.encode("utf-8"),
            headers={"Content-Type": "application/sdp"},
            timeout=6.0,
        )
        if r.status_code in (200, 201) and r.text:
            return {"ok": True, "type": "answer", "sdp": r.text}
        raise HTTPException(502, f"go2rtc menolak koneksi WebRTC (HTTP {r.status_code}).")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Gagal negosiasi WebRTC: {e}")


@app.get("/api/live/mjpeg")
async def live_mjpeg(request: Request, response: Response, camera_id: str = ""):
    cid = (camera_id or C.CAMERA_ID).strip() or C.CAMERA_ID
    _authorize_media(request, response, f"mjpeg/{cid}")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Tunnel laptop rumah sedang offline.")
        exp, sig = C.sign_bridge_media(f"mjpeg/{cid}", ttl=1800, key_override=bkey)
        qs = urllib.parse.urlencode({"camera_id": cid, "b_exp": str(exp), "b_sig": sig})
        return RedirectResponse(f"{tun}/api/live/mjpeg?{qs}", status_code=302)

    p = cameras_cfg.live_jpg_path(cid)

    async def _gen():
        last_mt = 0.0
        while True:
            if await request.is_disconnected():
                break
            try:
                if p.is_file():
                    mt = p.stat().st_mtime
                    if mt != last_mt:
                        data = p.read_bytes()
                        if data:
                            last_mt = mt
                            yield (
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n"
                                + f"Content-Length: {len(data)}\r\n\r\n".encode("ascii")
                                + data
                                + b"\r\n"
                            )
            except OSError:
                pass
            await asyncio.sleep(0.28)

    return StreamingResponse(
        _gen(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"},
    )


@app.post("/api/ptz/move")
def ptz_move_ep(req: PtzMoveReq, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah sedang offline, PTZ tidak dapat dikirim.")
        try:
            r = httpx.post(f"{tun}/api/ptz/move", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=12.0)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return {"ok": False, "error": "Perbarui script di laptop rumah agar kontrol PTZ ONVIF aktif."}
            return {"ok": False, "error": f"PTZ gagal (HTTP {r.status_code})."}
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")

    cam = cameras_cfg.get_camera(req.camera_id, include_secrets=True)
    if not cam or not cam.get("rtsp_url"):
        return {"ok": False, "error": "Kamera tidak ditemukan."}
    return ptz_onvif.ptz_move(cam["rtsp_url"], req.direction, speed=req.speed, duration=req.duration)


@app.get("/api/ptz/presets")
def ptz_presets_ep(request: Request, camera_id: str = "", user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            return {"ok": False, "presets": [], "error": "Laptop rumah offline."}
        try:
            r = httpx.get(
                f"{tun}/api/ptz/presets",
                params={"camera_id": camera_id},
                headers={"X-Bridge-Key": bkey},
                timeout=10.0,
            )
            if r.status_code == 200:
                return r.json()
        except Exception:
            _mark_tunnel_failed(tun)
        return {"ok": False, "presets": [], "error": "Preset PTZ belum tersedia di laptop rumah."}

    cam = cameras_cfg.get_camera(camera_id, include_secrets=True)
    if not cam or not cam.get("rtsp_url"):
        return {"ok": False, "presets": [], "error": "Kamera tidak ditemukan."}
    return ptz_onvif.ptz_list_presets(cam["rtsp_url"])


@app.post("/api/ptz/preset")
def ptz_preset_action(req: PtzPresetReq, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah offline.")
        try:
            r = httpx.post(f"{tun}/api/ptz/preset", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=12.0)
            if r.status_code == 200:
                return r.json()
            return {"ok": False, "error": "Perbarui laptop rumah untuk menyimpan/memilih preset PTZ."}
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")

    cam = cameras_cfg.get_camera(req.camera_id, include_secrets=True)
    if not cam or not cam.get("rtsp_url"):
        return {"ok": False, "error": "Kamera tidak ditemukan."}
    if req.action == "set":
        return ptz_onvif.ptz_set_preset(cam["rtsp_url"], req.name)
    return ptz_onvif.ptz_goto_preset(cam["rtsp_url"], req.token)


def _parse_segment_sec(fname: str, date_s: str, cam_id: str) -> int | None:
    """Ambil detik awal (0..86399) dari nama rekaman YYYY-MM-DD_HH-MM-SS.mp4 atau {cam}_YYYY-MM-DD_HH-MM-SS.mp4."""
    base = fname[:-4] if fname.endswith(".mp4") else fname
    is_primary = (not cam_id) or (cam_id == C.CAMERA_ID)
    if is_primary:
        m = re.fullmatch(rf"{re.escape(date_s)}_(\d{{2}})-(\d{{2}})-(\d{{2}})", base)
    else:
        m = re.fullmatch(rf"{re.escape(cam_id)}_{re.escape(date_s)}_(\d{{2}})-(\d{{2}})-(\d{{2}})", base)
    if not m:
        return None
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if hh > 23 or mm > 59 or ss > 59:
        return None
    return hh * 3600 + mm * 60 + ss


def _event_sec(detected_at: str) -> int:
    try:
        dt = datetime.fromisoformat(detected_at.replace("Z", "+00:00")).astimezone()
        return dt.hour * 3600 + dt.minute * 60 + dt.second
    except Exception:
        return 0


@app.get("/api/timeline")
def get_timeline(request: Request, date: str = "", camera_id: str = "", user: dict = Depends(require_auth)):
    day = date.strip() or datetime.now().strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(400, "Format tanggal harus YYYY-MM-DD.")
    cid = (camera_id or C.CAMERA_ID).strip() or C.CAMERA_ID

    ev_res = supa.query_events(date=day, camera_id="" if cid == C.CAMERA_ID else cid, limit=200)
    ev_pins = [
        {
            "uid": e["uid"],
            "sec": _event_sec(e.get("detected_at", "")),
            "label": e.get("label", "Orang"),
            "category": e.get("category", "person"),
            "suspicious": bool(e.get("suspicious")),
            "ai_summary": e.get("ai_summary", ""),
            "colors": e.get("colors", []),
            "photo_url": e.get("photo_url", ""),
            "clip_url": e.get("clip_url", ""),
        }
        for e in (ev_res.get("items") or [])
    ]

    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        segs = []
        tunnel_ok = False
        if tun:
            try:
                r = httpx.get(
                    f"{tun}/api/timeline",
                    params={"date": day, "camera_id": cid},
                    headers={"X-Bridge-Key": bkey},
                    timeout=8.0,
                )
                if r.status_code == 200:
                    tunnel_ok = True
                    raw_segs = r.json().get("segments") or []
                    for sg in raw_segs:
                        nm = sg.get("name", "")
                        if nm:
                            exp, sig = C.sign_bridge_media(f"rekaman/{nm}", ttl=7200, key_override=bkey)
                            sg["url"] = f"{tun}/files/rekaman/{urllib.parse.quote(nm)}?b_exp={exp}&b_sig={sig}"
                    segs = raw_segs
                elif r.status_code == 404:
                    # Fallback kompatibilitas bila laptop masih versi lama: bangun timeline dari /api/list/rekaman!
                    r2 = httpx.get(
                        f"{tun}/api/list/rekaman",
                        params={"date": day, "offset": 0, "limit": 400},
                        headers={"X-Bridge-Key": bkey},
                        timeout=8.0,
                    )
                    if r2.status_code == 200:
                        tunnel_ok = True
                        for it in r2.json().get("items") or []:
                            nm = it.get("name", "")
                            sec = _parse_segment_sec(nm, day, cid)
                            if sec is None:
                                continue
                            exp, sig = C.sign_bridge_media(f"rekaman/{nm}", ttl=7200, key_override=bkey)
                            segs.append({
                                "name": nm,
                                "start_sec": sec,
                                "end_sec": min(86400, sec + C.SEGMENT_SECONDS),
                                "mb": it.get("mb", 0),
                                "time": f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}",
                                "url": f"{tun}/files/rekaman/{urllib.parse.quote(nm)}?b_exp={exp}&b_sig={sig}",
                            })
                        segs.sort(key=lambda x: x["start_sec"])
            except Exception:
                _mark_tunnel_failed(tun)
        return {
            "date": day,
            "camera_id": cid,
            "segment_seconds": C.SEGMENT_SECONDS,
            "tunnel_active": tunnel_ok,
            "segments": segs,
            "events": ev_pins,
        }

    segs = []
    for f in (C.DATA / "rekaman").glob("*.mp4"):
        if "_raw" in f.name or "_conv" in f.name:
            continue
        sec = _parse_segment_sec(f.name, day, cid)
        if sec is None:
            continue
        try:
            mb = round(f.stat().st_size / 1e6, 1)
        except OSError:
            mb = 0.0
        segs.append({
            "name": f.name,
            "start_sec": sec,
            "end_sec": min(86400, sec + C.SEGMENT_SECONDS),
            "mb": mb,
            "time": f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}",
            "url": f"/files/rekaman/{urllib.parse.quote(f.name)}",
        })
    segs.sort(key=lambda x: x["start_sec"])
    return {
        "date": day,
        "camera_id": cid,
        "segment_seconds": C.SEGMENT_SECONDS,
        "tunnel_active": True,
        "segments": segs,
        "events": ev_pins,
    }


# ---------- Fase 3: Multi-Kamera, Pengenalan Wajah Keluarga, & Backup Cloudflare R2 ----------
@app.get("/api/cameras")
def list_cameras_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/cameras", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        return {
            "cameras": [{"id": C.CAMERA_ID, "name": "Kamera Utama", "primary": True, "enabled": True, "masked_url": ""}],
            "tunnel_active": False,
        }
    return {"cameras": cameras_cfg.list_cameras(include_secrets=False), "tunnel_active": True}


@app.post("/api/cameras")
def upsert_camera_ep(req: ExtraCameraReq, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah offline, tidak bisa menambah kamera.")
        try:
            r = httpx.post(f"{tun}/api/cameras", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=10.0)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                raise HTTPException(503, "Perbarui aplikasi di laptop rumah agar fitur Multi-Kamera aktif.")
            detail = r.json().get("detail", "Gagal menyimpan kamera.") if "json" in r.headers.get("content-type", "") else "Gagal menyimpan kamera."
            raise HTTPException(r.status_code, detail)
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")
    try:
        cam = cameras_cfg.upsert_extra_camera(req.name, req.rtsp_url, camera_id=req.id, enabled=req.enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "camera": cam, "cameras": cameras_cfg.list_cameras(include_secrets=False)}


@app.delete("/api/cameras/{cam_id}")
def delete_camera_ep(cam_id: str, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah offline.")
        try:
            r = httpx.delete(f"{tun}/api/cameras/{urllib.parse.quote(cam_id)}", headers={"X-Bridge-Key": bkey}, timeout=8.0)
            if r.status_code == 200:
                return r.json()
            raise HTTPException(r.status_code, "Gagal menghapus kamera.")
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")
    ok = cameras_cfg.delete_extra_camera(cam_id)
    if not ok:
        raise HTTPException(404, "Kamera tambahan tidak ditemukan atau merupakan kamera utama.")
    return {"ok": True, "cameras": cameras_cfg.list_cameras(include_secrets=False)}


@app.get("/api/faces")
def list_faces_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/faces", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        return {"enabled": C.FACE_WHITELIST_ENABLED, "members": [], "tunnel_active": False}
    import face_db
    return {"enabled": C.FACE_WHITELIST_ENABLED, "members": face_db.list_members(), "tunnel_active": True}


@app.post("/api/faces/toggle")
def toggle_faces_ep(req: FaceToggleReq, request: Request, user: dict = Depends(require_admin)):
    val = "1" if req.enabled else "0"
    C.update_env({"FACE_WHITELIST_ENABLED": val})
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged["FACE_WHITELIST_ENABLED"] = val
    supa.sync_settings_cloud(merged)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(f"{tun}/api/faces/toggle", json={"enabled": req.enabled}, headers={"X-Bridge-Key": bkey}, timeout=6.0)
            except Exception:
                pass
    return {"ok": True, "enabled": req.enabled}


@app.post("/api/faces/enroll")
def enroll_face_ep(req: FaceEnrollReq, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Pendaftaran wajah membutuhkan laptop rumah aktif (tunnel terhubung).")
        try:
            r = httpx.post(f"{tun}/api/faces/enroll", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=15.0)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                raise HTTPException(503, "Perbarui aplikasi di laptop rumah agar fitur Wajah Keluarga aktif.")
            detail = r.json().get("detail", "Gagal mendaftarkan wajah.") if "json" in r.headers.get("content-type", "") else "Gagal mendaftarkan wajah."
            raise HTTPException(r.status_code, detail)
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")

    import face_db
    if req.from_live:
        p = cameras_cfg.live_jpg_path(req.camera_id)
        if not p.is_file():
            raise HTTPException(404, "Gambar kamera live belum tersedia.")
        raw_bytes = p.read_bytes()
    else:
        b64 = (req.image_b64 or "").strip()
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        if not b64:
            raise HTTPException(400, "Unggah foto wajah atau pilih tangkap dari kamera live.")
        try:
            raw_bytes = base64.b64decode(b64)
        except Exception:
            raise HTTPException(400, "Data gambar base64 tidak valid.")
    try:
        member = face_db.enroll_member(req.name, raw_bytes, role=req.role, whitelist=req.whitelist)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "member": member, "members": face_db.list_members()}


@app.delete("/api/faces/{member_id}")
def delete_face_ep(member_id: str, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah sedang offline.")
        try:
            r = httpx.delete(f"{tun}/api/faces/{urllib.parse.quote(member_id)}", headers={"X-Bridge-Key": bkey}, timeout=8.0)
            if r.status_code == 200:
                return r.json()
            raise HTTPException(r.status_code, "Gagal menghapus data wajah.")
        except HTTPException:
            raise
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")

    import face_db
    if not face_db.delete_member(member_id):
        raise HTTPException(404, "Anggota wajah tidak ditemukan.")
    return {"ok": True, "members": face_db.list_members()}


@app.get("/api/faces/photo/{member_id}")
def face_photo_ep(member_id: str, request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(404)
        try:
            r = httpx.get(f"{tun}/api/faces/photo/{urllib.parse.quote(member_id)}", headers={"X-Bridge-Key": bkey}, timeout=6.0)
            if r.status_code == 200 and r.content:
                return Response(content=r.content, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})
        except Exception:
            _mark_tunnel_failed(tun)
        raise HTTPException(404)
    import face_db
    p = face_db.get_member_photo(member_id)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@app.get("/api/backup/r2")
def get_r2_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/backup/r2", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
        d = r2_backup.r2_summary()
        d["tunnel_active"] = False
        return d
    C.reload_settings()
    d = r2_backup.r2_summary()
    d["tunnel_active"] = True
    return d


@app.post("/api/backup/r2")
def save_r2_ep(req: R2ConfigReq, request: Request, user: dict = Depends(require_admin)):
    mode = req.mode if req.mode in ("off", "suspicious", "all_clips") else "suspicious"
    updates = {
        "R2_BACKUP_MODE": mode,
        "R2_ENDPOINT": req.endpoint.strip().rstrip("/"),
        "R2_BUCKET": req.bucket.strip(),
        "R2_PUBLIC_URL": req.public_url.strip().rstrip("/"),
    }
    if req.access_key_id.strip():
        updates["R2_ACCESS_KEY_ID"] = req.access_key_id.strip()
    if req.secret_access_key.strip():
        updates["R2_SECRET_ACCESS_KEY"] = req.secret_access_key.strip()

    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    # Sinkronkan metadata non-rahasia ke Supabase; kunci R2 dikirim langsung ke laptop via tunnel terenkripsi
    for k in ("R2_BACKUP_MODE", "R2_ENDPOINT", "R2_BUCKET", "R2_PUBLIC_URL"):
        merged[k] = updates[k]
    supa.sync_settings_cloud(merged)

    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/backup/r2", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {"ok": True, "summary": r2_backup.r2_summary()}


@app.post("/api/backup/r2/test")
def test_r2_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/backup/r2/test", headers={"X-Bridge-Key": bkey}, timeout=20.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    C.reload_settings()
    ok, msg = r2_backup.test_connection()
    return {"ok": ok, "message": msg}


# ---------- Fase 4: Otomasi Smart Home, Patroli Kamera PTZ, Laporan Harian AI & Multi-Akun ----------
@app.get("/api/automation")
def get_automation_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/automation", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    d.setdefault("patrol_status", automation.patrol_status())
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
        d = automation.load_config()
        d["tunnel_active"] = False
        d["patrol_status"] = automation.patrol_status()
        return d
    C.reload_settings()
    d = automation.load_config()
    d["tunnel_active"] = True
    d["patrol_status"] = automation.patrol_status()
    return d


@app.post("/api/automation")
def save_automation_ep(req: AutomationReq, request: Request, user: dict = Depends(require_admin)):
    saved = automation.save_config(req.model_dump())
    patrol = saved.get("ptz_patrol") or {}
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged["DAILY_REPORT_ENABLED"] = "1" if saved["daily_report_enabled"] else "0"
    merged["DAILY_REPORT_TIME"] = saved["daily_report_time"]
    merged["PTZ_PATROL_ENABLED"] = "1" if patrol.get("enabled", True) else "0"
    merged["PTZ_PATROL_START"] = patrol.get("time_start", "21:00")
    merged["PTZ_PATROL_END"] = patrol.get("time_end", "05:00")
    merged["PTZ_PATROL_INTERVAL_MIN"] = str(patrol.get("interval_min", 25))
    merged["PTZ_PATROL_MODE"] = patrol.get("mode", "sweep")
    merged["PTZ_PATROL_STEP_SEC"] = f"{float(patrol.get('step_sec', 1.2)):.2f}"
    supa.sync_settings_cloud(merged)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/automation", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {"ok": True, "config": saved, "patrol_status": automation.patrol_status()}


@app.post("/api/automation/test-patrol")
def test_patrol_ep(request: Request, camera_id: str = "", user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah offline, tidak bisa mengirim sinyal putar PTZ ke kamera.")
        try:
            r = httpx.post(
                f"{tun}/api/automation/test-patrol",
                params={"camera_id": camera_id},
                headers={"X-Bridge-Key": bkey},
                timeout=22.0,
            )
            if r.status_code == 200:
                return r.json()
            return {"ok": False, "message": "Perbarui aplikasi di laptop rumah agar fitur Patroli PTZ aktif."}
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")
    res = automation.run_patrol_cycle_once(camera_id)
    res["patrol_status"] = automation.patrol_status()
    return res


@app.post("/api/automation/test-siren")
def test_siren_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if not tun:
            raise HTTPException(503, "Laptop rumah offline, tidak bisa membunyikan sirine laptop.")
        try:
            r = httpx.post(f"{tun}/api/automation/test-siren", headers={"X-Bridge-Key": bkey}, timeout=8.0)
            if r.status_code == 200:
                return r.json()
            return {"ok": False, "message": "Perbarui aplikasi di laptop rumah agar tombol sirine aktif."}
        except Exception:
            _mark_tunnel_failed(tun)
            raise HTTPException(503, "Gagal menghubungi laptop rumah.")
    import threading
    threading.Thread(target=automation.sound_laptop_siren, args=(2,), daemon=True).start()
    return {"ok": True, "message": "Sirine alarm dibunyikan di speaker laptop server!"}


@app.post("/api/automation/send-report")
def send_report_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/automation/send-report", headers={"X-Bridge-Key": bkey}, timeout=35.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        if not C.has_ai_vision():
            raise HTTPException(503, "Laporan AI membutuhkan laptop rumah aktif (tunnel terhubung).")
    ok, text = automation.send_daily_briefing(supa)
    return {"ok": ok, "report": text}


@app.get("/api/users/roles")
def get_roles_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
    else:
        C.reload_settings()
    return {
        "admin_emails": C.ADMIN_EMAIL,
        "viewer_emails": C.VIEWER_EMAILS,
        "users": supa.list_auth_users_safe(),
        "current_email": user.get("email", ""),
        "current_role": user.get("role", "admin"),
    }


@app.post("/api/users/roles")
def save_roles_ep(req: RolesReq, request: Request, user: dict = Depends(require_admin)):
    admins = [e.strip().lower() for e in req.admin_emails.replace("\n", ",").split(",") if e.strip()]
    viewers = [e.strip().lower() for e in req.viewer_emails.replace("\n", ",").split(",") if e.strip()]
    cur_email = (user.get("email") or "").strip().lower()
    if admins and cur_email and cur_email != "bridge@cloud" and cur_email not in admins:
        admins.insert(0, cur_email)
    # Pastikan email admin tidak ikut masuk daftar viewer
    admin_set = set(admins)
    viewers = [v for v in viewers if v not in admin_set]

    updates = {
        "ADMIN_EMAIL": ",".join(dict.fromkeys(admins)),
        "VIEWER_EMAILS": ",".join(dict.fromkeys(viewers)),
    }
    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged.update(updates)
    supa.sync_settings_cloud(merged)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(f"{tun}/api/users/roles", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=6.0)
            except Exception:
                pass
    return {
        "ok": True,
        "admin_emails": C.ADMIN_EMAIL,
        "viewer_emails": C.VIEWER_EMAILS,
        "users": supa.list_auth_users_safe(),
    }


@app.post("/api/users/create-viewer")
def create_viewer_ep(req: CreateViewerReq, request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
    else:
        C.reload_settings()

    new_em = req.email.strip().lower()
    cur_email = (user.get("email") or "").strip().lower()
    admins = [e.strip().lower() for e in C.ADMIN_EMAIL.split(",") if e.strip()]
    if not admins and cur_email and cur_email != "bridge@cloud":
        admins = [cur_email]
    if new_em in admins:
        raise HTTPException(400, "Email tersebut sudah terdaftar sebagai Admin.")

    try:
        created = supa.create_viewer_account(new_em, req.password)
    except ValueError as e:
        raise HTTPException(400, str(e))

    viewers = [e.strip().lower() for e in C.VIEWER_EMAILS.split(",") if e.strip()]
    if new_em not in viewers:
        viewers.append(new_em)
    updates = {
        "ADMIN_EMAIL": ",".join(dict.fromkeys(admins)),
        "VIEWER_EMAILS": ",".join(dict.fromkeys(viewers)),
    }
    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    merged.update(updates)
    supa.sync_settings_cloud(merged)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(
                    f"{tun}/api/users/roles",
                    json={"admin_emails": updates["ADMIN_EMAIL"], "viewer_emails": updates["VIEWER_EMAILS"]},
                    headers={"X-Bridge-Key": bkey},
                    timeout=6.0,
                )
            except Exception:
                pass
    return {
        "ok": True,
        "created": created,
        "admin_emails": C.ADMIN_EMAIL,
        "viewer_emails": C.VIEWER_EMAILS,
        "users": supa.list_auth_users_safe(),
    }


# ---------- Database Plat Nomor, Ranking Tersering & Identifikasi Mobil/Motor ----------
@app.get("/api/plates")
def get_plates_ep(
    q: str = "",
    vehicle_type: str = "",
    status: str = "",
    sort: str = "frequent",
    limit: int = Query(100, ge=1, le=300),
    user: dict = Depends(require_auth),
):
    return supa.query_plates(q=q, vehicle_type=vehicle_type, status=status, sort=sort, limit=limit)


@app.post("/api/plates")
def upsert_plate_ep(req: PlateUpsertReq, request: Request, user: dict = Depends(require_admin)):
    try:
        rec = supa.upsert_plate_meta(
            plate_number=req.plate_number,
            owner_label=req.owner_label,
            status=req.status,
            vehicle_type=req.vehicle_type,
            vehicle_brand=req.vehicle_brand,
            vehicle_model=req.vehicle_model,
            vehicle_color=req.vehicle_color,
            notes=req.notes,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.post(f"{tun}/api/plates", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=6.0)
            except Exception:
                pass
    return {"ok": True, "plate": rec}


@app.delete("/api/plates/{plate}")
def delete_plate_ep(plate: str, request: Request, user: dict = Depends(require_admin)):
    supa.delete_plate(plate)
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                httpx.delete(f"{tun}/api/plates/{urllib.parse.quote(plate)}", headers={"X-Bridge-Key": bkey}, timeout=6.0)
            except Exception:
                pass
    return {"ok": True}


@app.get("/api/plates/export.csv")
def export_plates_csv_ep(user: dict = Depends(require_auth)):
    csv_text = supa.export_plates_csv()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cctv_plat_kendaraan.csv"'},
    )


@app.post("/api/plates/scan-live")
def scan_plate_live_ep(request: Request, camera_id: str = "", user: dict = Depends(require_auth)):
    """Scan kamera live sekarang: identifikasi mobil/motor + merek/model + baca plat nomor & catat ke DB."""
    cid = (camera_id or C.CAMERA_ID).strip() or C.CAMERA_ID
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(
                    f"{tun}/api/plates/scan-live",
                    params={"camera_id": cid},
                    headers={"X-Bridge-Key": bkey},
                    timeout=32.0,
                )
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        if not C.has_ai_vision():
            raise HTTPException(503, "Scan plat AI membutuhkan laptop rumah aktif (tunnel terhubung) dengan versi terbaru.")
        jpg = supa.fetch_live_bytes()
        if not jpg:
            raise HTTPException(404, "Belum ada gambar kamera live.")
    else:
        p = cameras_cfg.live_jpg_path(cid)
        if not p.is_file():
            raise HTTPException(404, "Gambar kamera live belum tersedia.")
        jpg = p.read_bytes()

    C.reload_settings()
    if not C.has_ai_vision():
        raise HTTPException(400, "AI Vision belum aktif (cek DEEPSEEK_API_KEY / GEMINI_API_KEY di .env).")
    res = ai_client.analyze_vehicle_plate(jpg, f"Scan plat & model kendaraan langsung dari kamera {cid}")
    if not res:
        raise HTTPException(502, "AI Vision gagal merespons. Coba beberapa detik lagi.")

    saved = None
    if res.get("plate_number"):
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        fname = f"plate_{stamp}.jpg"
        photo_remote = ""
        if not C.IS_VERCEL:
            try:
                C.atomic_write(C.DATA / "foto" / fname, jpg)
            except OSError:
                fname = ""
        if C.has_supabase():
            photo_remote = supa.upload_bytes(jpg, f"photos/{fname}", "image/jpeg")
        saved = supa.record_plate_sighting(
            plate_number=res["plate_number"],
            vehicle_type=res.get("vehicle_type", "Kendaraan"),
            vehicle_brand=res.get("vehicle_brand", ""),
            vehicle_model=res.get("vehicle_model", ""),
            vehicle_color=res.get("vehicle_color", ""),
            photo_path=photo_remote,
            local_photo=fname if not C.IS_VERCEL else "",
            camera_id=cid,
            notes=res.get("notes", ""),
            force_increment=True,
        )
    return {
        "ok": True,
        "result": res,
        "saved": saved,
        "checked_at": datetime.now().strftime("%H:%M:%S"),
    }


# ---------- Backup Cloud Google Drive / Google One ----------
@app.get("/api/backup/gdrive")
def get_gdrive_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/backup/gdrive", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    d = r.json()
                    d["tunnel_active"] = True
                    d["apps_script_code"] = gdrive_backup.APPS_SCRIPT_TEMPLATE
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
        d = gdrive_backup.gdrive_summary()
        d["tunnel_active"] = False
        d["apps_script_code"] = gdrive_backup.APPS_SCRIPT_TEMPLATE
        return d

    C.reload_settings()
    d = gdrive_backup.gdrive_summary()
    d["tunnel_active"] = True
    d["apps_script_code"] = gdrive_backup.APPS_SCRIPT_TEMPLATE
    return d


@app.post("/api/backup/gdrive")
def save_gdrive_ep(req: GDriveConfigReq, request: Request, user: dict = Depends(require_admin)):
    mode = req.mode if req.mode in ("off", "suspicious", "all_clips", "all_with_24h") else "all_with_24h"
    updates = {
        "GDRIVE_BACKUP_MODE": mode,
        "GDRIVE_WEBHOOK_URL": req.webhook_url.strip(),
        "GDRIVE_FOLDER_NAME": req.folder_name.strip() or "CCTV-Satpam",
        "GDRIVE_FOLDER_ID": req.folder_id.strip(),
        "GDRIVE_CLIENT_ID": req.client_id.strip(),
        "GDRIVE_DELETE_LOCAL_AFTER_UPLOAD": "1" if req.delete_local_after_upload else "0",
        "GDRIVE_QUOTA_GB": str(max(5.0, min(5000.0, float(req.quota_gb or 100.0)))),
        "GDRIVE_QUOTA_KEEP_PCT": str(max(50, min(98, int(req.quota_keep_pct or 85)))),
    }
    if req.webhook_secret.strip():
        updates["GDRIVE_WEBHOOK_SECRET"] = req.webhook_secret.strip()
    if req.client_secret.strip():
        updates["GDRIVE_CLIENT_SECRET"] = req.client_secret.strip()
    if req.refresh_token.strip():
        updates["GDRIVE_REFRESH_TOKEN"] = req.refresh_token.strip()

    C.update_env(updates)
    cloud_cfg, _ = supa.get_cloud_settings()
    merged = dict(cloud_cfg or {})
    for k in (
        "GDRIVE_BACKUP_MODE", "GDRIVE_WEBHOOK_URL", "GDRIVE_FOLDER_NAME", "GDRIVE_FOLDER_ID",
        "GDRIVE_DELETE_LOCAL_AFTER_UPLOAD", "GDRIVE_QUOTA_GB", "GDRIVE_QUOTA_KEEP_PCT",
    ):
        merged[k] = updates[k]
    supa.sync_settings_cloud(merged)

    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/backup/gdrive", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {"ok": True, "summary": gdrive_backup.gdrive_summary()}


@app.post("/api/backup/gdrive/test")
def test_gdrive_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/backup/gdrive/test", headers={"X-Bridge-Key": bkey}, timeout=25.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        cloud_cfg, _ = supa.get_cloud_settings()
        if cloud_cfg:
            C.update_env({k: str(v) for k, v in cloud_cfg.items()})
    else:
        C.reload_settings()
    ok, msg = gdrive_backup.test_connection()
    return {"ok": ok, "message": msg}


@app.get("/api/gdrive/quota")
def gdrive_quota_ep(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/gdrive/quota", headers={"X-Bridge-Key": bkey}, timeout=12.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return gdrive_backup.get_quota_info()


@app.get("/api/gdrive/files")
def gdrive_files_ep(request: Request, folder: str = "rekaman", limit: int = 50, user: dict = Depends(require_auth)):
    sub = folder if folder in ("rekaman", "clips", "photos", "database", "reports") else "rekaman"
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/gdrive/files", params={"folder": sub, "limit": limit}, headers={"X-Bridge-Key": bkey}, timeout=15.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return gdrive_backup.list_files(subfolder=sub, limit=limit)


@app.get("/api/gdrive/stream/{file_id}")
def gdrive_stream_ep(file_id: str, request: Request, user: dict = Depends(require_auth)):
    rng = request.headers.get("range", "")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                hdrs = {"X-Bridge-Key": bkey}
                if rng:
                    hdrs["Range"] = rng
                with httpx.Client(timeout=35.0) as cl:
                    r = cl.get(f"{tun}/api/gdrive/stream/{file_id}", headers=hdrs)
                    out_h = {}
                    for hk in ("content-type", "content-range", "accept-ranges", "content-length"):
                        if hk in r.headers:
                            out_h[hk] = r.headers[hk]
                    return Response(content=r.content, status_code=r.status_code, headers=out_h)
            except Exception:
                _mark_tunnel_failed(tun)
    try:
        upstream = gdrive_backup.open_drive_stream(file_id, range_header=rng)
    except Exception as e:
        raise HTTPException(502, f"Gagal memutar dari Google Drive: {e}")

    status_code = getattr(upstream, "status", 200) or 200
    ctype = upstream.headers.get("Content-Type") or "application/octet-stream"
    resp_hdrs = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=120"}
    for hk in ("Content-Range", "Content-Length"):
        val = upstream.headers.get(hk)
        if val:
            resp_hdrs[hk] = val

    def _iter():
        try:
            while True:
                chunk = upstream.read(256 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    return StreamingResponse(_iter(), status_code=status_code, media_type=ctype, headers=resp_hdrs)


@app.post("/api/gdrive/sync-now")
def gdrive_sync_now_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/gdrive/sync-now", headers={"X-Bridge-Key": bkey}, timeout=45.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        return {"ok": False, "error": "Sync lokal hanya dapat dijalankan saat laptop server rumah aktif."}
    return gdrive_backup.sync_all_local_to_drive()


@app.post("/api/gdrive/cleanup")
def gdrive_cleanup_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/gdrive/cleanup", headers={"X-Bridge-Key": bkey}, timeout=35.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return gdrive_backup.cleanup_drive_quota(force=True)


@app.get("/api/ai/config")
def get_ai_config_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/ai/config", headers={"X-Bridge-Key": bkey}, timeout=6.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {
        "ai_provider": C.AI_PROVIDER,
        "deepseek_base_url": C.DEEPSEEK_BASE_URL,
        "deepseek_model": C.DEEPSEEK_MODEL,
        "has_deepseek_key": bool(C.DEEPSEEK_API_KEY),
        "has_deepseek_key_2": bool(getattr(C, "DEEPSEEK_API_KEY_2", "")),
        "deepseek_key_count": len(getattr(C, "DEEPSEEK_API_KEYS", ()) or ()),
        "gemini_model": C.GEMINI_MODEL,
        "has_gemini_key": C.has_gemini(),
    }


@app.post("/api/ai/config")
def save_ai_config_ep(req: AIConfigReq, request: Request, user: dict = Depends(require_admin)):
    prov = req.ai_provider if req.ai_provider in ("auto", "gemini", "deepseek", "off") else "deepseek"
    updates = {
        "AI_PROVIDER": prov,
        "DEEPSEEK_BASE_URL": req.deepseek_base_url.strip().rstrip("/") or "https://tokenai.lingkarmaya.id/v1",
        "DEEPSEEK_MODEL": req.deepseek_model.strip() or "deepseek-hemat:v4-flash",
        "GEMINI_MODEL": req.gemini_model.strip() or "gemini-3.5-flash-lite",
    }
    if req.deepseek_api_key.strip():
        updates["DEEPSEEK_API_KEY"] = req.deepseek_api_key.strip()
    if req.deepseek_api_key_2.strip():
        updates["DEEPSEEK_API_KEY_2"] = req.deepseek_api_key_2.strip()
    if req.gemini_api_key.strip():
        updates["GEMINI_API_KEY"] = req.gemini_api_key.strip()
    C.update_env(updates)
    ai_client.reset_vision_circuit_breaker()
    audit_log.record(user.get("email", "admin"), user.get("role", "admin"), "ai_config", f"provider={prov}, ds={updates['DEEPSEEK_MODEL']}, gem={updates['GEMINI_MODEL']}")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/ai/config", json=req.model_dump(), headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {"ok": True, "ai_provider": C.AI_PROVIDER, "deepseek_model": C.DEEPSEEK_MODEL, "gemini_model": C.GEMINI_MODEL}


@app.post("/api/ai/test")
def test_ai_ep(request: Request, user: dict = Depends(require_admin)):
    audit_log.record(user.get("email", "admin"), user.get("role", "admin"), "ai_test", "Tes koneksi Gemini & DeepSeek")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/ai/test", headers={"X-Bridge-Key": bkey}, timeout=25.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return ai_client.test_ai_providers()


@app.get("/api/system/metrics")
def system_metrics_ep(request: Request, user: dict = Depends(require_auth)):
    """Telemetri Enterprise NOC: uptime, disk, kamera aktif, status Google Drive, R2, AI & patroli."""
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/system/metrics", headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    d = r.json()
                    d["via_tunnel"] = True
                    return d
            except Exception:
                _mark_tunnel_failed(tun)
    uptime_s = max(0, int(time.time() - _BOOT_TS))
    disk_free_gb = disk_total_gb = disk_used_pct = 0.0
    try:
        du = shutil.disk_usage(str(C.DATA if C.DATA.exists() else C.BASE_DIR))
        disk_total_gb = round(du.total / (1024 ** 3), 1)
        disk_free_gb = round(du.free / (1024 ** 3), 1)
        disk_used_pct = round(((du.total - du.free) / du.total) * 100.0, 1) if du.total else 0.0
    except Exception:
        pass
    cams = cameras_cfg.list_cameras(include_secrets=False)
    gd = gdrive_backup.gdrive_summary()
    r2 = r2_backup.r2_summary()
    return {
        "ok": True,
        "version": "8.0",
        "uptime_seconds": uptime_s,
        "uptime_human": f"{uptime_s // 3600}j {(uptime_s % 3600) // 60}m",
        "cameras_total": len(cams),
        "cameras_enabled": sum(1 for c in cams if c.get("enabled", True)),
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "disk_used_pct": disk_used_pct,
        "gdrive": {
            "configured": gd["configured"],
            "mode": gd["mode"],
            "delete_local": gd["delete_local_after_upload"],
            "quota_gb": gd["quota_gb"],
            "sync_stats": gd["sync_stats"],
        },
        "r2": {"configured": r2["configured"], "mode": r2["mode"], "quota_gb": r2["quota_gb"]},
        "ai_provider": C.AI_PROVIDER,
        "patrol": automation.patrol_status(),
    }


@app.get("/api/audit/logs")
def audit_logs_ep(request: Request, limit: int = 80, action: str = "", user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/audit/logs", params={"limit": limit, "action": action}, headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return {"ok": True, "logs": audit_log.list_logs(limit=limit, action=action)}


@app.get("/api/audit/export.csv")
def audit_export_csv_ep(request: Request, user: dict = Depends(require_admin)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/audit/export.csv", headers={"X-Bridge-Key": bkey}, timeout=12.0)
                if r.status_code == 200:
                    return Response(content=r.content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="cctv_audit_logs.csv"'})
            except Exception:
                _mark_tunnel_failed(tun)
    data = audit_log.export_csv(limit=500)
    return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="cctv_audit_logs.csv"'})


@app.get("/api/camera/healer")
def camera_healer_status_ep(request: Request, user: dict = Depends(require_auth)):
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.get(f"{tun}/api/camera/healer", headers={"X-Bridge-Key": bkey}, timeout=8.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
    return cam_healer.get_state()


@app.post("/api/camera/heal-now")
def camera_heal_now_ep(request: Request, user: dict = Depends(require_admin)):
    audit_log.record(user.get("email", "admin"), user.get("role", "admin"), "camera_heal_now", "Pemicu pemburuan & pemulihan Wi-Fi + DeepSeek AI")
    if C.IS_VERCEL:
        tun, bkey = _tunnel_bridge_ready(request)
        if tun:
            try:
                r = httpx.post(f"{tun}/api/camera/heal-now", headers={"X-Bridge-Key": bkey}, timeout=40.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                _mark_tunnel_failed(tun)
        return {"ok": False, "message": "Pemulihan Wi-Fi membutuhkan PC server rumah yang sedang aktif."}
    return cam_healer.heal_camera_now(reason="manual_admin")
