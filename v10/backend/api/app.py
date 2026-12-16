"""Backend API Modular CCTV Satpam v10 (FastAPI).
Menyajikan API REST + WebRTC SDP proxy + Google Drive Range streaming + Frontend Svelte 5 SPA."""
from __future__ import annotations

import shutil
import time
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .. import db
from ..ai import deepseek_pool
from ..services import auth as auth_svc
from ..services import ptz as ptz_svc
from ..services import storage as storage_svc
from ..settings import BASE_DIR, V10_DIR, cfg
from ..video.detector import detector
from ..video.hub import hub
from ..video.recorder import recorder
from ..video.watchdog import watchdog

_BOOT_TS = time.time()
DIST_DIR = V10_DIR / "frontend" / "dist"

app = FastAPI(title="CCTV Satpam v10 API", version="10.0.0", docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://app.cctvsatpam.local",
        "https://cctv1211.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    ],
    allow_origin_regex=r"^https?://(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _extract_token(request: Request) -> str:
    hdr = request.headers.get("authorization") or ""
    if hdr.lower().startswith("bearer "):
        return hdr[7:].strip()
    return (request.cookies.get("cctv_token") or request.query_params.get("access_token") or "").strip()


def require_auth(request: Request) -> dict:
    tok = _extract_token(request)
    user = auth_svc.verify_token(tok)
    if not user:
        raise HTTPException(401, "Silakan login terlebih dahulu.")
    return user


def require_admin(user: dict = Depends(require_auth)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(403, "Akses khusus Admin. Akun Anda dalam mode View-Only.")
    return user


# --- Models ---
class LoginReq(BaseModel):
    email: str
    password: str


class RefreshReq(BaseModel):
    refresh_token: str


class AskAIReq(BaseModel):
    question: str


class AIConfigReq(BaseModel):
    deepseek_model: str = "deepseek-hemat:v4-flash"
    deepseek_base_url: str = "https://tokenai.lingkarmaya.id/v1"
    deepseek_api_key: str = ""
    deepseek_api_key_2: str = ""


class WebRTCOfferReq(BaseModel):
    sdp: str


# --- Public & Auth ---
@app.get("/api/app-version")
def app_version():
    apk = BASE_DIR / "CCTV-Satpam.apk"
    return {
        "version": "10.0",
        "version_code": 11,
        "standalone": True,
        "download_url": "/CCTV-Satpam.apk",
        "size_kb": round(apk.stat().st_size / 1024, 1) if apk.is_file() else 0,
        "highlights": [
            "Arsitektur v10 dari Nol: go2rtc 1-Koneksi Kamera EZVIZ (bebas putus-sambung & delay < 1 detik WebRTC)",
            "Penjaga Kamera Berlapis + Pencari Wi-Fi (ARP/LAN) + DeepSeek AI Advisor otomatis",
            "Pool DeepSeek Tahan Banting (2 API Key x 5 Model + antrean non-blocking + cadangan lokal)",
            "Frontend Svelte 5 + TypeScript + Tailwind CSS modern, cepat, & terbundel di APK Standalone",
            "Google Drive Cloud-First (upload semua + auto-hapus lokal + pemutar video Drive) & R2 10 GB",
        ],
    }


@app.post("/api/auth/login")
def login_ep(req: LoginReq, response: Response, request: Request):
    try:
        sess = auth_svc.sign_in(req.email, req.password)
    except PermissionError as e:
        raise HTTPException(401, str(e))
    response.set_cookie("cctv_token", sess["access_token"], httponly=True, samesite="lax", max_age=86400 * 7)
    db.record_audit(sess["email"], sess["role"], "login", "Login v10", request.client.host if request.client else "")
    return sess


@app.post("/api/auth/refresh")
def refresh_ep(req: RefreshReq):
    res = auth_svc.refresh_session(req.refresh_token)
    if not res:
        raise HTTPException(401, "Sesi berakhir, silakan login ulang.")
    return res


@app.get("/api/auth/me")
def me_ep(user: dict = Depends(require_auth)):
    return {"ok": True, "email": user["email"], "role": user["role"]}


# --- Video Hub, WebRTC & Camera Watchdog ---
@app.post("/api/webrtc/offer")
def webrtc_offer_ep(req: WebRTCOfferReq, user: dict = Depends(require_auth)):
    ok, ans = hub.exchange_webrtc_sdp(req.sdp)
    if not ok:
        raise HTTPException(503, ans)
    return {"ok": True, "sdp": ans}


@app.get("/api/live.jpg")
def live_jpg_ep(user: dict = Depends(require_auth)):
    jpg = hub.snapshot_jpeg(timeout=3.0)
    if not jpg:
        raise HTTPException(503, "Snapshot kamera belum tersedia.")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/camera/status")
def camera_status_ep(user: dict = Depends(require_auth)):
    return {
        "hub": hub.stream_stats(),
        "detector_online": detector.is_stream_online(),
        "fps": detector.fps,
        "recorder_running": recorder.running,
        "watchdog": watchdog.snapshot(),
        "patrol": ptz_svc.ptz_patrol.status(),
    }


@app.post("/api/camera/heal-now")
def camera_heal_ep(request: Request, user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "camera_heal_now", "Pencarian Wi-Fi + DeepSeek AI", request.client.host if request.client else "")
    return watchdog.hunt_and_recover(reason="manual_admin")


@app.post("/api/ptz/patrol-test")
def ptz_patrol_test_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "ptz_patrol_test", "Tes putar kamera PTZ")
    return ptz_svc.ptz_patrol.run_cycle_once()


# --- Events & Plates ---
@app.get("/api/events")
def events_ep(limit: int = 50, suspicious_only: bool = False, q: str = "", user: dict = Depends(require_auth)):
    return {"ok": True, "events": db.list_events(limit=limit, suspicious_only=suspicious_only, q=q)}


@app.get("/api/plates")
def plates_ep(limit: int = 100, user: dict = Depends(require_auth)):
    return {"ok": True, "plates": db.list_plates(limit=limit)}


# --- Google Drive Cloud-First & R2 ---
@app.get("/api/gdrive/quota")
def gdrive_quota_ep(user: dict = Depends(require_auth)):
    return storage_svc.get_quota()


@app.get("/api/gdrive/files")
def gdrive_files_ep(folder: str = "rekaman", limit: int = 50, user: dict = Depends(require_auth)):
    sub = folder if folder in ("rekaman", "clips", "photos", "database") else "rekaman"
    return storage_svc.list_drive_files(subfolder=sub, limit=limit)


@app.get("/api/gdrive/stream/{file_id}")
def gdrive_stream_ep(file_id: str, request: Request, user: dict = Depends(require_auth)):
    try:
        upstream = storage_svc.open_drive_stream(file_id, range_header=request.headers.get("range", ""))
    except Exception as e:
        raise HTTPException(502, f"Gagal streaming dari Google Drive: {e}")
    status_code = getattr(upstream, "status", 200) or 200
    ctype = upstream.headers.get("Content-Type") or "video/mp4"
    hdrs = {"Accept-Ranges": "bytes"}
    for hk in ("Content-Range", "Content-Length"):
        if upstream.headers.get(hk):
            hdrs[hk] = upstream.headers.get(hk)

    def _chunks():
        try:
            while True:
                c = upstream.read(256 * 1024)
                if not c:
                    break
                yield c
        finally:
            try:
                upstream.close()
            except Exception:
                pass

    return StreamingResponse(_chunks(), status_code=status_code, media_type=ctype, headers=hdrs)


@app.post("/api/gdrive/sync-now")
def gdrive_sync_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "gdrive_sync_now", "Sync manual ke Google Drive")
    return storage_svc.sync_local_to_drive()


# --- DeepSeek AI Pool ---
@app.get("/api/ai/status")
def ai_status_ep(user: dict = Depends(require_admin)):
    return deepseek_pool.get_status()


@app.post("/api/ai/test")
def ai_test_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "ai_test", "Uji 2 API Key DeepSeek")
    return deepseek_pool.test_all_keys()


@app.post("/api/ai/config")
def ai_config_ep(req: AIConfigReq, user: dict = Depends(require_admin)):
    updates = {
        "DEEPSEEK_MODEL": req.deepseek_model.strip() or "deepseek-hemat:v4-flash",
        "DEEPSEEK_BASE_URL": req.deepseek_base_url.strip().rstrip("/") or "https://tokenai.lingkarmaya.id/v1",
    }
    if req.deepseek_api_key.strip():
        updates["DEEPSEEK_API_KEY"] = req.deepseek_api_key.strip()
    if req.deepseek_api_key_2.strip():
        updates["DEEPSEEK_API_KEY_2"] = req.deepseek_api_key_2.strip()
    cfg.update_env(updates)
    deepseek_pool.reset_cooldowns()
    db.record_audit(user["email"], user["role"], "ai_config", f"model={updates['DEEPSEEK_MODEL']}")
    return {"ok": True, "status": deepseek_pool.get_status()}


@app.post("/api/ai/ask")
def ai_ask_ep(req: AskAIReq, user: dict = Depends(require_auth)):
    q = req.question.strip()
    if not q:
        raise HTTPException(400, "Pertanyaan kosong.")
    ev_recent = db.list_events(limit=8)
    ctx = {"status": camera_status_ep(user), "recent_events": ev_recent}
    ok, txt, mod = deepseek_pool.chat([
        {"role": "system", "content": "Anda Asisten Keamanan CCTV Satpam v10 berbahasa Indonesia. Jawab singkat & faktual berdasarkan data."},
        {"role": "user", "content": f"Data:\n{ctx}\n\nPertanyaan: {q}"},
    ], max_tokens=400)
    if not ok:
        return {"ok": False, "answer": f"DeepSeek sementara tidak merespons ({mod}). Status kamera lokal tetap aman.", "model": "fallback"}
    return {"ok": True, "answer": txt, "model": mod}


# --- System Metrics & Audit Trail ---
@app.get("/api/status")
def status_ep(user: dict = Depends(require_auth)):
    du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
    uptime_s = max(0, int(time.time() - _BOOT_TS))
    return {
        "version": "10.0",
        "user_email": user["email"],
        "user_role": user["role"],
        "uptime_human": f"{uptime_s // 3600}j {(uptime_s % 3600) // 60}m",
        "disk_free_gb": round(du.free / (1024 ** 3), 1),
        "disk_total_gb": round(du.total / (1024 ** 3), 1),
        "hub": hub.stream_stats(),
        "detector_online": detector.is_stream_online(),
        "fps": detector.fps,
        "recorder_running": recorder.running,
        "watchdog": watchdog.snapshot(),
        "patrol": ptz_svc.ptz_patrol.status(),
        "ai": deepseek_pool.get_status(),
        "gdrive_configured": storage_svc.gdrive_configured(),
        "r2_configured": storage_svc.r2_configured(),
    }


@app.get("/api/audit/logs")
def audit_logs_ep(limit: int = 80, user: dict = Depends(require_admin)):
    return {"ok": True, "logs": db.list_audit(limit=limit)}


@app.get("/api/audit/export.csv")
def audit_csv_ep(user: dict = Depends(require_admin)):
    return Response(
        content=db.export_audit_csv(limit=500),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cctv_v10_audit.csv"'},
    )


@app.get("/CCTV-Satpam.apk")
def apk_ep():
    p = BASE_DIR / "CCTV-Satpam.apk"
    if not p.is_file():
        raise HTTPException(404, "APK belum tersedia.")
    return FileResponse(str(p), media_type="application/vnd.android.package-archive", filename="CCTV-Satpam.apk")


# --- Frontend Svelte 5 SPA Static Serving ---
@app.get("/{full_path:path}")
def spa_fallback(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "Endpoint tidak ditemukan.")
    if DIST_DIR.is_dir():
        target = (DIST_DIR / full_path).resolve()
        if full_path and target.is_file() and str(target).startswith(str(DIST_DIR.resolve())):
            return FileResponse(str(target))
        idx = DIST_DIR / "index.html"
        if idx.is_file():
            return FileResponse(str(idx))
    return Response(content="<h1>CCTV Satpam v10 API Aktif</h1><p>Jalankan build frontend Svelte 5 di v10/frontend.</p>", media_type="text/html")
