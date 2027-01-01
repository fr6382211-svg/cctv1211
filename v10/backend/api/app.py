"""Backend API Modular CCTV Satpam v10 (FastAPI).
Menyajikan API REST + WebRTC SDP proxy + Google Drive Range streaming + Frontend Svelte 5 SPA."""
from __future__ import annotations

import asyncio
import datetime
import email
import email.policy
import re
import shutil
import subprocess
import threading
import time
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .. import db
from ..ai import deepseek_pool, plate_ocr
from ..services import audio as audio_svc
from ..services import auth as auth_svc
from ..services import ezviz_cloud as ezviz_svc
from ..services import notifier as notifier_svc
from ..services import perf_guard as perf_svc
from ..services import ptz as ptz_svc
from ..services import report as report_svc
from ..services import siren as siren_svc
from ..services import storage as storage_svc
from ..services import sweep180 as sweep_svc
from ..services import tg_bot as tg_bot_svc
from ..services import tg_live_page
from ..services import deps as deps_svc
from ..services import timelapse as timelapse_svc
from ..services import tunnel as tunnel_svc
from ..services import updater as updater_svc
from ..settings import BASE_DIR, IS_VERCEL, V10_DIR, cfg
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
    allow_origin_regex=r"^https?://(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|localhost|127\.0\.0\.1)(:\d+)?$|^https://[a-zA-Z0-9-]+\.trycloudflare\.com$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _FreshStatusAfterWrite:
    """Setelah perintah apa pun (POST/DELETE), /api/status harus langsung memuat keadaan baru, bukan cache."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
                global _status_cache_ts
                _status_cache_ts = 0.0


app.add_middleware(_FreshStatusAfterWrite)


def _via_tunnel(request: Request) -> bool:
    return bool(request.headers.get("cf-connecting-ip") or request.headers.get("cf-ray"))


def _client_ip(request: Request) -> str:
    # uvicorn sudah mengganti client.host dengan X-Forwarded-For, tetapi hanya untuk koneksi dari cloudflared (loopback)
    return request.client.host if request.client else ""


def _in_background(name: str, fn) -> None:
    def _run():
        try:
            fn()
        except Exception as e:
            print(f"[v10] {name} gagal: {str(e)[:200]}", flush=True)
    threading.Thread(target=_run, daemon=True, name=name).start()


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


def _only_sent(req: BaseModel, updates: dict[str, str], field_to_env: dict[str, str]) -> dict[str, str]:
    """Kolom yang tidak dikirim aplikasi dibiarkan apa adanya, bukan dikosongkan."""
    skip = {env for field, env in field_to_env.items() if field not in req.model_fields_set}
    return {k: v for k, v in updates.items() if k not in skip}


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
    mode: str = "view"


class AudioConfigReq(BaseModel):
    denoise_level: str = "strong"
    gain: float = 1.4
    denoise_record: bool = True
    two_way_enabled: bool = True


class PTZMoveReq(BaseModel):
    direction: str = "right"
    duration: float | None = None
    speed: float | None = None


class PTZPresetSaveReq(BaseModel):
    name: str
    is_home: bool = False
    note: str = ""


class PTZPresetGotoReq(BaseModel):
    preset_id: int | None = None
    name: str = ""


class PTZSpeedReq(BaseModel):
    speed: float = 0.45
    step_sec: float = 0.45


class FaceRegisterReq(BaseModel):
    name: str
    role: str = "Keluarga"


class PatrolConfigReq(BaseModel):
    enabled: bool = True
    time_start: str = "00:00"
    time_end: str = "23:59"
    interval_min: int = 30
    mode: str = "sweep"
    step_sec: float = 1.2
    send_photo: bool = True


class AlarmReq(BaseModel):
    enabled: bool | None = None
    instant_alarm: bool | None = None  # nama yang dipakai aplikasi Flutter

    def value(self) -> bool:
        v = self.enabled if self.enabled is not None else self.instant_alarm
        if v is None:
            raise HTTPException(422, "Isi 'enabled' dengan true atau false.")
        return v


class SirenTriggerReq(BaseModel):
    reason: str = "Sirine dinyalakan manual"
    turn_on_light: bool = True


class CameraLightReq(BaseModel):
    on: bool


class SirenConfigReq(BaseModel):
    auto_enabled: bool = True
    light_auto: bool = True
    push_camera: bool = True
    night_vision_mode: str = "auto"
    night_start: str = "18:00"
    night_end: str = "06:00"
    night_person_action: str = "siaga"
    camera_light_mode: str = "auto"


class EzvizConfigReq(BaseModel):
    enabled: bool = True
    account: str = ""
    password: str = ""
    region: str = "apiisgp.ezvizlife.com"
    serial: str = ""


class EzvizOtpReq(BaseModel):
    code: str


class CreateViewerReq(BaseModel):
    email: str
    password: str


class StorageConfigReq(BaseModel):
    gdrive_mode: str = "all_with_24h"
    gdrive_delete_local: bool = True
    gdrive_quota_gb: float = 100.0
    gdrive_quota_keep_pct: int = 85
    gdrive_folder_name: str = "CCTV-Satpam"
    r2_mode: str = "suspicious"
    r2_endpoint: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_public_url: str = ""


class NotifyConfigReq(BaseModel):
    telegram_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""
    fonnte_token: str = ""
    wa_target: str = ""
    daily_report_enabled: bool = True
    daily_report_time: str = "06:00"


class CameraConfigReq(BaseModel):
    rtsp_url: str = ""


class DangerZoneReq(BaseModel):
    danger_roi: str = ""
    loiter_seconds: float = 15.0
    quiet_start: str = ""
    quiet_end: str = ""


# --- Public & Auth ---
@app.get("/api/app-version")
def app_version():
    apk = BASE_DIR / "CCTV-Satpam.apk"
    return {
        "version": "20.0",
        "version_code": 19,
        "standalone": True,
        "download_url": "/CCTV-Satpam.apk",
        "size_kb": round(apk.stat().st_size / 1024, 1) if apk.is_file() else 0,
        "highlights": [
            "CCTV Satpam v19.0: Rombak Stabilitas 24/7 + Penyetelan Ulang Semua Fitur ke Default Optimal (.env, Wajah Keluarga & Preset PTZ Aman!)",
            "Perbaikan /api/status Anti-Timeout (cache go2rtc & status), Buffer RTSP=1 Anti-Delay & CPU Thread Cap",
            "PTZ Mutex Anti-Tabrakan + Auto-Anchor ONVIF agar Sweep 180° (45m) WAJIB Kembali Presisi ke Posisi Semula",
            "Pre-Warm Sirine 8kHz Instan (<50ms) + Auto-Retry Sesi EZVIZ Cloud + Mode Siaga Manual",
            "Auto-Update 100% Otomatis + Kotak Deteksi HUD + Caption 4-5 Baris Padat",
        ],
    }


@app.post("/api/auth/login")
def login_ep(req: LoginReq, response: Response, request: Request):
    ip = _client_ip(request)
    wait_s = auth_svc.login_retry_after(ip)
    if wait_s > 0:
        raise HTTPException(429, f"Terlalu banyak percobaan login. Coba lagi {max(1, round(wait_s / 60))} menit lagi.", headers={"Retry-After": str(wait_s)})
    if _via_tunnel(request) and req.password == auth_svc.PLACEHOLDER_WEB_PASS:
        auth_svc.record_login_result(ip, False)
        raise HTTPException(403, "Password bawaan tidak bisa dipakai dari internet. Ganti WEB_PASS di file .env laptop lebih dulu.")
    try:
        sess = auth_svc.sign_in(req.email, req.password)
    except PermissionError as e:
        auth_svc.record_login_result(ip, False)
        raise HTTPException(401, str(e))
    except ConnectionError as e:
        raise HTTPException(503, str(e))
    auth_svc.record_login_result(ip, True)
    response.set_cookie("cctv_token", sess["access_token"], httponly=True, samesite="lax", max_age=86400 * 7)
    db.record_audit(sess["email"], sess["role"], "login", "Login v10", request.client.host if request.client else "")
    return sess


@app.post("/api/auth/refresh")
def refresh_ep(req: RefreshReq):
    res = auth_svc.refresh_session(req.refresh_token)
    if not res:
        raise HTTPException(401, "Sesi berakhir, silakan login ulang.")
    return res


@app.get("/api/auth/state")
def auth_state_ep():
    """Dipanggil aplikasi Flutter sebelum login. Akun admin v10 selalu dibuat lewat .env / Supabase."""
    return {"ok": True, "needs_admin": False, "version": "20.0"}


@app.get("/api/auth/me")
def me_ep(user: dict = Depends(require_auth)):
    return {"ok": True, "email": user["email"], "role": user["role"]}


# --- Video Hub, WebRTC & Camera Watchdog ---
def _listen_only_sdp(sdp: str) -> str:
    """Buang hak mengirim suara dari SDP, supaya speaker kamera tidak bisa dipakai tanpa izin."""
    to_listen = {"sendrecv": "recvonly", "sendonly": "inactive"}
    sections = re.split(r"(?m)^(?=m=)", sdp)
    session = re.search(r"(?m)^a=(sendrecv|sendonly|recvonly|inactive)\r?$", sections[0])
    default = session.group(1) if session else "sendrecv"
    for i, sec in enumerate(sections):
        if not sec.startswith("m=audio"):
            continue
        found = re.search(r"(?m)^a=(sendrecv|sendonly|recvonly|inactive)\r?$", sec)
        want = found.group(1) if found else default
        body = re.sub(r"(?m)^a=(sendrecv|sendonly|recvonly|inactive)\r?\n?", "", sec)
        if body and not body.endswith("\n"):
            body += "\r\n"
        sections[i] = f"{body}a={to_listen.get(want, want)}\r\n"
    return "".join(sections)


@app.post("/api/webrtc/offer")
def webrtc_offer_ep(req: WebRTCOfferReq, user: dict = Depends(require_auth)):
    if req.mode == "talk" and user.get("role") != "admin":
        raise HTTPException(403, "Komunikasi dua arah khusus Admin.")
    may_talk = user.get("role") == "admin" and cfg.TWO_WAY_AUDIO_ENABLED
    ok, ans = hub.exchange_webrtc_sdp(req.sdp if may_talk else _listen_only_sdp(req.sdp))
    if not ok:
        raise HTTPException(503, ans)
    return {"ok": True, "sdp": ans, "audio_info": hub.stream_audio_info()}


@app.get("/api/audio/status")
def audio_status_ep(user: dict = Depends(require_auth)):
    return {
        "ok": True,
        **audio_svc.get_audio_settings(),
        "stream": hub.stream_audio_info(),
        "recorder_denoised": recorder.audio_denoised,
    }


@app.post("/api/audio/config")
def audio_config_ep(req: AudioConfigReq, user: dict = Depends(require_admin)):
    lv = audio_svc.normalize_level(req.denoise_level)
    gain = max(0.5, min(3.0, float(req.gain or 1.4)))
    cfg.update_env({
        "AUDIO_DENOISE_LEVEL": lv,
        "AUDIO_GAIN": f"{gain:.2f}",
        "AUDIO_DENOISE_RECORD": "1" if req.denoise_record else "0",
        "TWO_WAY_AUDIO_ENABLED": "1" if req.two_way_enabled else "0",
    })
    if hub.is_api_up(0.6):
        hub.reload_config()
    db.record_audit(user["email"], user["role"], "audio_config", f"denoise={lv}, gain={gain:.2f}, rec={req.denoise_record}, 2way={req.two_way_enabled}")
    notifier_svc.notify_app_sync_async(user["email"], "Pengaturan Audio & Interkom", f"Filter={lv}, Gain={gain:.1f}x, 2-Arah={'ON' if req.two_way_enabled else 'OFF'}")
    return {"ok": True, **audio_svc.get_audio_settings()}


@app.get("/api/audio/live.mp3")
async def audio_live_mp3_ep(request: Request, level: str = "", gain: float = 0.0, user: dict = Depends(require_auth)):
    from ..settings import find_ffmpeg

    ff = find_ffmpeg()
    if not ff:
        raise HTTPException(503, "FFmpeg belum tersedia di laptop server untuk stream audio anti-noise.")
    src = hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL
    if not src:
        raise HTTPException(503, "Sumber RTSP kamera belum tersedia.")
    lv = audio_svc.normalize_level(level or cfg.AUDIO_DENOISE_LEVEL)
    g = gain if gain > 0 else cfg.AUDIO_GAIN
    cmd = audio_svc.build_live_audio_cmd(src, ff, level=lv, gain=g)

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    async def _stream():
        try:
            while True:
                if request is not None and await request.is_disconnected():
                    break
                if proc.stdout is None:
                    break
                chunk = await asyncio.to_thread(proc.stdout.read, 4096)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                proc.terminate()
                await asyncio.to_thread(proc.wait, 2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    return StreamingResponse(
        _stream(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "X-Accel-Buffering": "no"},
    )


def _first_multipart_file(content_type: str, body: bytes) -> tuple[bytes, str]:
    """Ambil berkas pertama dari form multipart (tanpa paket python-multipart)."""
    msg = email.message_from_bytes(b"Content-Type: " + content_type.encode("latin-1", "ignore") + b"\r\n\r\n" + body, policy=email.policy.HTTP)
    for part in msg.iter_parts() if msg.is_multipart() else []:
        if part.get_filename():
            return part.get_payload(decode=True) or b"", part.get_content_type()
    return b"", ""


@app.post("/api/audio/talk")
@app.post("/api/audio/talk-clip")
async def audio_talk_clip_ep(request: Request, user: dict = Depends(require_admin)):
    if int(request.headers.get("content-length") or 0) > 9 * 1024 * 1024:
        raise HTTPException(413, "Ukuran pesan suara terlalu besar (maks 8 MB).")
    ct = request.headers.get("content-type") or ""
    data = await request.body()
    if ct.lower().startswith("multipart/form-data"):
        data, ct = _first_multipart_file(ct, data)
    ct = ct.lower()
    ext = ".webm"
    if "ogg" in ct:
        ext = ".ogg"
    elif "mp4" in ct or "m4a" in ct:
        ext = ".m4a"
    elif "wav" in ct:
        ext = ".wav"
    elif "mpeg" in ct or "mp3" in ct:
        ext = ".mp3"
    if len(data) < 64:
        raise HTTPException(400, "Rekaman suara terlalu pendek atau kosong.")
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "Ukuran pesan suara terlalu besar (maks 8 MB).")
    res = await asyncio.to_thread(audio_svc.send_talk_audio_to_camera, data, ext, cfg.RTSP_URL)
    db.record_audit(user["email"], user["role"], "audio_talk_clip", f"ok={res.get('ok')}, bytes={len(data)}")
    return res


@app.get("/live.jpg")
@app.get("/api/live.jpg")
def live_jpg_ep(user: dict = Depends(require_auth)):
    if detector.latest_jpg and (time.time() - detector.latest_jpg_ts) < 5.0:
        return Response(content=detector.latest_jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    jpg = hub.snapshot_jpeg(timeout=3.0) or detector.latest_jpg
    if not jpg:
        raise HTTPException(503, "Snapshot kamera belum tersedia.")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/live.mjpeg")
async def live_mjpeg_ep(request: Request, user: dict = Depends(require_auth)):
    async def _gen():
        detector.mjpeg_clients += 1
        last_sent_ts = 0.0
        try:
            while True:
                if request is not None and await request.is_disconnected():
                    break
                now = time.time()
                jpg = b""
                if detector.latest_jpg and (now - detector.latest_jpg_ts) < 4.0:
                    if detector.latest_jpg_ts > last_sent_ts or (now - last_sent_ts) >= 0.04:
                        jpg = detector.latest_jpg
                        last_sent_ts = now
                else:
                    snap = await asyncio.to_thread(hub.snapshot_jpeg, 2.5)
                    if snap:
                        jpg = snap
                        last_sent_ts = now
                    elif detector.latest_jpg:
                        jpg = detector.latest_jpg
                        last_sent_ts = now
                if jpg:
                    yield (
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(jpg)).encode("ascii")
                        + b"\r\n\r\n"
                        + jpg
                        + b"\r\n"
                    )
                    await asyncio.sleep(0.04)
                else:
                    await asyncio.sleep(0.5)
        finally:
            detector.mjpeg_clients = max(0, detector.mjpeg_clients - 1)

    return StreamingResponse(
        _gen(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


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
    res = watchdog.hunt_and_recover(reason="manual_admin")
    notifier_svc.notify_app_sync_async(user["email"], "Cari & Pulihkan Kamera", res.get("message") or res.get("status") or "Selesai")
    return res


@app.post("/api/ptz/patrol-test")
def ptz_patrol_test_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "ptz_patrol_test", "Tes putar kamera PTZ + kirim foto 3 kanal")
    return ptz_svc.ptz_patrol.run_cycle_once(send_photo=True)


@app.post("/api/ptz/move")
def ptz_move_ep(req: PTZMoveReq, user: dict = Depends(require_admin)):
    dur = cfg.PTZ_STEP_SEC if req.duration is None else req.duration
    sp = cfg.PTZ_SPEED if req.speed is None else req.speed
    db.record_audit(user["email"], user["role"], "ptz_move", f"{req.direction} (sp={sp:.2f}, dur={dur:.2f}s)")
    return ptz_svc.onvif_move(cfg.RTSP_URL, req.direction, speed=sp, duration=dur)


@app.post("/api/ptz/stop")
def ptz_stop_ep(user: dict = Depends(require_admin)):
    return ptz_svc.ptz_patrol.stop()


@app.get("/api/ptz/presets")
def ptz_presets_list_ep(user: dict = Depends(require_auth)):
    return {
        "ok": True,
        "presets": ptz_svc.list_saved_presets(),
        "speed": cfg.PTZ_SPEED,
        "step_sec": cfg.PTZ_STEP_SEC,
        "patrol_enabled": cfg.PTZ_PATROL_ENABLED,
    }


@app.post("/api/ptz/presets/save")
def ptz_presets_save_ep(req: PTZPresetSaveReq, user: dict = Depends(require_admin)):
    res = ptz_svc.save_named_preset(req.name, is_home=req.is_home, note=req.note)
    db.record_audit(user["email"], user["role"], "ptz_preset_save", f"{req.name} (home={req.is_home})")
    return res


@app.post("/api/ptz/presets/goto")
def ptz_presets_goto_ep(req: PTZPresetGotoReq, user: dict = Depends(require_admin)):
    target = req.preset_id if req.preset_id is not None else req.name
    res = ptz_svc.goto_named_preset(target)
    db.record_audit(user["email"], user["role"], "ptz_preset_goto", str(target))
    return res


@app.post("/api/ptz/presets/delete")
def ptz_presets_delete_ep(req: PTZPresetGotoReq, user: dict = Depends(require_admin)):
    target = req.preset_id if req.preset_id is not None else req.name
    res = ptz_svc.delete_named_preset(target)
    db.record_audit(user["email"], user["role"], "ptz_preset_delete", str(target))
    return res


@app.post("/api/ptz/home")
def ptz_home_ep(user: dict = Depends(require_admin)):
    res = ptz_svc.goto_home_preset()
    db.record_audit(user["email"], user["role"], "ptz_home", f"ok={res.get('ok')}")
    return res


@app.post("/api/ptz/speed")
def ptz_speed_ep(req: PTZSpeedReq, user: dict = Depends(require_admin)):
    sp = max(0.15, min(1.0, float(req.speed or 0.45)))
    st = max(0.15, min(2.5, float(req.step_sec or 0.45)))
    cfg.update_env({"PTZ_SPEED": f"{sp:.2f}", "PTZ_STEP_SEC": f"{st:.2f}"})
    db.record_audit(user["email"], user["role"], "ptz_speed", f"speed={sp:.2f}, step={st:.2f}s")
    return {"ok": True, "speed": cfg.PTZ_SPEED, "step_sec": cfg.PTZ_STEP_SEC}


@app.get("/api/faces")
def faces_list_ep(user: dict = Depends(require_auth)):
    from ..ai import face_registry
    items = [
        {"id": f["id"], "name": f["name"], "role": f.get("role", "Keluarga"), "photo_path": f.get("photo_path", ""), "created_ts": f.get("created_ts", ""), "needs_reregister": len(f.get("embedding") or []) != face_registry.EMBEDDING_SIZE}
        for f in db.list_known_faces()
    ]
    return {"ok": True, "faces": items}


@app.post("/api/faces/register")
def faces_register_ep(req: FaceRegisterReq, user: dict = Depends(require_admin)):
    from ..ai import face_registry
    jpg = hub.snapshot_jpeg(timeout=2.5) or b""
    res = face_registry.register_face_from_image(req.name, bgr_img=detector._last_frame, jpg_bytes=jpg, role=req.role)
    db.record_audit(user["email"], user["role"], "face_register", f"{req.name} (ok={res.get('ok')})")
    return res


@app.delete("/api/faces/{face_id}")
def faces_delete_ep(face_id: int, user: dict = Depends(require_admin)):
    ok = db.delete_known_face(face_id)
    db.record_audit(user["email"], user["role"], "face_delete", f"id={face_id}, ok={ok}")
    return {"ok": ok}


@app.get("/api/camera/health")
def camera_health_ep(limit: int = 20, user: dict = Depends(require_auth)):
    return {"ok": True, "logs": db.list_camera_health(limit=limit)}


@app.get("/api/system/updater")
def updater_status_ep(user: dict = Depends(require_auth)):
    return {"ok": True, **updater_svc.updater.status()}


@app.post("/api/update/run")
@app.post("/api/system/update-now")
def updater_run_now_ep(user: dict = Depends(require_admin)):
    res = updater_svc.updater.check_and_apply()
    db.record_audit(user["email"], user["role"], "auto_update_now", res.get("message", ""))
    return res


@app.get("/api/system/perf")
def perf_status_ep(user: dict = Depends(require_auth)):
    return {"ok": True, **perf_svc.perf_guard.status()}


@app.post("/api/system/perf/clean")
def perf_clean_ep(user: dict = Depends(require_admin)):
    res = perf_svc.perf_guard.run_maintenance()
    db.record_audit(user["email"], user["role"], "perf_clean", f"-{res.get('removed', 0)} file, {res.get('freed_mb', 0)} MB")
    return res


@app.post("/api/system/reset-defaults")
def system_reset_defaults_ep(user: dict = Depends(require_admin)):
    from ..settings import apply_optimal_v19_defaults
    res = apply_optimal_v19_defaults()
    db.record_audit(user["email"], user["role"], "system_reset_defaults", "Setel ulang semua fitur ke default optimal v19.0")
    return res


@app.post("/api/hud/toggle")
def hud_toggle_ep(req: AlarmReq, user: dict = Depends(require_admin)):
    cfg.update_env({"HUD_OVERLAY_ENABLED": "1" if req.value() else "0"})
    db.record_audit(user["email"], user["role"], "hud_toggle", f"enabled={req.value()}")
    return {"ok": True, "hud_enabled": cfg.HUD_OVERLAY_ENABLED}


@app.get("/api/sweep180/status")
def sweep180_status_ep(user: dict = Depends(require_auth)):
    return {"ok": True, **sweep_svc.sweep180.status(), "videos": sweep_svc.sweep180.list_videos(8)}


@app.post("/api/sweep180/run")
def sweep180_run_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "sweep180_manual", "Jalankan rekaman Sweep 180° manual")
    if sweep_svc.sweep180.status().get("running"):
        return {"ok": False, "message": "Sweep 180° sedang berlangsung, tunggu selesai."}
    _in_background("sweep180-manual", sweep_svc.sweep180.run_sweep_once)
    return {"ok": True, "message": "Sweep 180° dimulai. Video muncul di daftar setelah selesai (sekitar 30 detik)."}


class Sweep180CfgReq(BaseModel):
    enabled: bool = True
    interval_min: int = 45
    half_sec: float = 2.8
    send_discord: bool = True
    send_telegram: bool = True


@app.post("/api/sweep180/config")
def sweep180_cfg_ep(req: Sweep180CfgReq, user: dict = Depends(require_admin)):
    cfg.update_env({
        "SWEEP_180_ENABLED": "1" if req.enabled else "0",
        "SWEEP_180_INTERVAL_MIN": str(max(10, min(240, int(req.interval_min or 45)))),
        "SWEEP_180_HALF_SEC": str(max(1.0, min(8.0, float(req.half_sec or 2.8)))),
        "SWEEP_180_SEND_DISCORD": "1" if req.send_discord else "0",
        "SWEEP_180_SEND_TELEGRAM": "1" if req.send_telegram else "0",
    })
    db.record_audit(user["email"], user["role"], "sweep180_config", f"on={req.enabled}, {req.interval_min}m")
    return {"ok": True, "sweep180": sweep_svc.sweep180.status()}


@app.post("/api/ptz/patrol-config")
def ptz_patrol_cfg_ep(req: PatrolConfigReq, user: dict = Depends(require_admin)):
    st = ptz_svc.ptz_patrol.update_patrol(
        req.enabled, req.time_start, req.time_end, req.interval_min, req.mode, req.step_sec, send_photo=req.send_photo
    )
    db.record_audit(user["email"], user["role"], "ptz_patrol_config", f"{req.time_start}-{req.time_end} ({req.interval_min}m, foto={req.send_photo})")
    notifier_svc.notify_app_sync_async(
        user["email"],
        "Patroli Putar PTZ",
        f"{'AKTIF' if req.enabled else 'NONAKTIF'} ({req.time_start}–{req.time_end}, tiap {req.interval_min}m, foto 3 kanal={'ON' if req.send_photo else 'OFF'})",
    )
    return {"ok": True, "patrol": st}


@app.post("/api/alarm")
@app.post("/api/alarm/toggle")
def alarm_toggle_ep(req: AlarmReq, user: dict = Depends(require_admin)):
    cfg.update_env({"INSTANT_ALARM": "1" if req.value() else "0"})
    db.record_audit(user["email"], user["role"], "alarm_toggle", f"enabled={req.value()}")
    notifier_svc.notify_app_sync_async(user["email"], "Mode Siaga Penuh", "🔔 AKTIF" if cfg.INSTANT_ALARM else "Dimatikan")
    return {"ok": True, "instant_alarm": cfg.INSTANT_ALARM}


@app.get("/api/siren/status")
def siren_status_ep(user: dict = Depends(require_auth)):
    st = siren_svc.siren.status()
    st["night_active"] = detector.night_active or detector.is_night_vision_active()
    st["frame_luma"] = detector.frame_luma
    return {"ok": True, **st}


@app.get("/api/siren/sound.mp3")
def siren_sound_ep():
    p = siren_svc.siren.siren_file()
    if not p.is_file():
        raise HTTPException(404, "File audio sirine tidak ditemukan.")
    return FileResponse(str(p), media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/siren/loud.wav")
def siren_loud_wav_ep():
    p = siren_svc.ensure_loud_wav()
    if not p or not p.is_file():
        raise HTTPException(404, "File WAV sirine belum siap.")
    return FileResponse(str(p), media_type="audio/wav", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/audio/tmp-talk/{clip_name}")
def audio_tmp_talk_ep(clip_name: str, request: Request):
    """Endpoint khusus loopback (127.0.0.1) agar go2rtc dapat menarik audio push-to-talk tanpa spasi path."""
    client_host = (request.client.host if request.client else "").strip()
    if _via_tunnel(request) or client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Hanya untuk loopback lokal go2rtc.")
    found = audio_svc.get_tmp_talk_clip(clip_name)
    if not found:
        raise HTTPException(404, "Klip audio sementara sudah kedaluwarsa.")
    data, ctype = found
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "no-store"})


@app.post("/api/siren/trigger")
def siren_trigger_ep(req: SirenTriggerReq, user: dict = Depends(require_admin)):
    res = siren_svc.siren.trigger_alarm(
        reason=req.reason or "Sirine dinyalakan manual",
        by=user["email"],
        mode="manual",
        turn_on_light=req.turn_on_light,
    )
    return res


@app.post("/api/siren/stop")
def siren_stop_ep(user: dict = Depends(require_auth)):
    """User atau Admin dapat mematikan sirine darurat yang sedang berbunyi."""
    return siren_svc.siren.stop_alarm(by=user["email"], turn_off_auto_light=True)


@app.post("/api/camera/light")
def camera_light_ep(req: CameraLightReq, user: dict = Depends(require_admin)):
    res = siren_svc.siren.set_light(req.on, by=user["email"])
    notifier_svc.notify_app_sync_async(user["email"], "Lampu CCTV", "💡 MENYALA" if res.get("light_active") else f"Status: {res.get('message')}")
    return res


@app.get("/api/ezviz/status")
def ezviz_status_ep(user: dict = Depends(require_auth)):
    return {"ok": True, **ezviz_svc.ezviz_cloud.status()}


@app.post("/api/ezviz/config")
def ezviz_config_ep(req: EzvizConfigReq, user: dict = Depends(require_admin)):
    updates = {
        "EZVIZ_ENABLED": "1" if req.enabled else "0",
        "EZVIZ_REGION": ezviz_svc.normalize_region(req.region),
        "EZVIZ_SERIAL": req.serial.strip().upper(),
    }
    if req.account.strip():
        updates["EZVIZ_ACCOUNT"] = req.account.strip()
    if req.password.strip():
        updates["EZVIZ_PASSWORD"] = req.password.strip()
    cfg.update_env(_only_sent(req, updates, {"enabled": "EZVIZ_ENABLED", "region": "EZVIZ_REGION", "serial": "EZVIZ_SERIAL"}))
    ezviz_svc.ezviz_cloud.clear_session(delete_token=bool(req.account.strip() or req.password.strip()))
    db.record_audit(user["email"], user["role"], "ezviz_config", f"enabled={req.enabled}, region={updates['EZVIZ_REGION']}")
    return {"ok": True, "ezviz": ezviz_svc.ezviz_cloud.status()}


@app.post("/api/ezviz/test")
def ezviz_test_ep(user: dict = Depends(require_admin)):
    res = ezviz_svc.ezviz_cloud.test_connection()
    db.record_audit(user["email"], user["role"], "ezviz_test", f"ok={res.get('ok')}")
    return res


@app.post("/api/ezviz/otp")
def ezviz_otp_ep(req: EzvizOtpReq, user: dict = Depends(require_admin)):
    code = req.code.strip()
    if not code:
        raise HTTPException(400, "Kode OTP kosong.")
    res = ezviz_svc.ezviz_cloud.test_connection(mfa_code=code)
    db.record_audit(user["email"], user["role"], "ezviz_otp", f"ok={res.get('ok')}")
    return res


@app.post("/api/ezviz/silence")
def ezviz_silence_ep(user: dict = Depends(require_admin)):
    ok, msg = ezviz_svc.ezviz_cloud.silence_camera_beep()
    db.record_audit(user["email"], user["role"], "ezviz_silence", f"ok={ok} ({msg})")
    return {"ok": ok, "message": msg}


@app.post("/api/siren/config")
def siren_config_ep(req: SirenConfigReq, user: dict = Depends(require_admin)):
    nv = req.night_vision_mode if req.night_vision_mode in ("auto", "enhance", "ir", "color", "off") else "auto"
    npa = req.night_person_action if req.night_person_action in ("siaga", "normal") else "siaga"
    clm = req.camera_light_mode if req.camera_light_mode in ("auto", "on", "off") else "auto"
    cfg.update_env({
        "SIREN_AUTO_ENABLED": "1" if req.auto_enabled else "0",
        "SIREN_LIGHT_AUTO": "1" if req.light_auto else "0",
        "SIREN_PUSH_CAMERA": "1" if req.push_camera else "0",
        "NIGHT_VISION_MODE": nv,
        "NIGHT_START": (req.night_start or "18:00")[:5],
        "NIGHT_END": (req.night_end or "06:00")[:5],
        "NIGHT_PERSON_ACTION": npa,
        "CAMERA_LIGHT_MODE": clm,
    })
    siren_svc.apply_camera_night_vision(nv)
    if clm == "on":
        siren_svc.siren.set_light(True, by=user["email"])
    elif clm == "off":
        siren_svc.siren.set_light(False, by=user["email"])
    db.record_audit(user["email"], user["role"], "siren_config", f"auto={req.auto_enabled}, nv={nv}, action={npa}, light={clm}")
    notifier_svc.notify_app_sync_async(user["email"], "Sirine & Mode Malam", f"Auto={req.auto_enabled}, Malam={nv}, Aksi={npa}, Lampu={clm}")
    return {"ok": True, "siren": siren_svc.siren.status()}


@app.post("/api/privacy")
@app.post("/api/privacy/toggle")
def privacy_toggle_ep(req: AlarmReq, user: dict = Depends(require_admin)):
    cfg.update_env({"PRIVACY_MODE": "1" if req.value() else "0"})
    db.record_audit(user["email"], user["role"], "privacy_toggle", f"enabled={req.value()}")
    notifier_svc.notify_app_sync_async(user["email"], "Mode Privasi", "🙈 AKTIF (dijeda)" if cfg.PRIVACY_MODE else "👁️ Dimatikan")
    return {"ok": True, "privacy_mode": cfg.PRIVACY_MODE}


@app.post("/api/config/danger-zone")
def config_danger_zone_ep(req: DangerZoneReq, user: dict = Depends(require_admin)):
    roi_clean = req.danger_roi.strip()
    loit = max(5.0, float(req.loiter_seconds or 15.0))
    cfg.update_env(_only_sent(req, {
        "DANGER_ROI": roi_clean,
        "LOITER_SECONDS": str(int(loit)),
        "QUIET_START": req.quiet_start.strip()[:5],
        "QUIET_END": req.quiet_end.strip()[:5],
    }, {"danger_roi": "DANGER_ROI", "loiter_seconds": "LOITER_SECONDS", "quiet_start": "QUIET_START", "quiet_end": "QUIET_END"}))
    db.record_audit(user["email"], user["role"], "danger_zone_config", f"roi={roi_clean or 'clear'}, loiter={int(loit)}s")
    notifier_svc.notify_app_sync_async(user["email"], "Zona Terlarang & Anti Mondar-Mandir", f"ROI={roi_clean or 'Hapus'}, Mondar={int(loit)}d")
    return {"ok": True, "danger_roi": cfg.DANGER_ROI, "loiter_seconds": cfg.LOITER_SECONDS}


@app.get("/api/timelapse/list")
def timelapse_list_ep(user: dict = Depends(require_auth)):
    return {"ok": True, **timelapse_svc.timelapse.list_timelapses()}


@app.post("/api/timelapse/build")
def timelapse_build_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "timelapse_build", "Buat timelapse harian")
    res = timelapse_svc.timelapse.build_async()
    notifier_svc.notify_app_sync_async(user["email"], "Timelapse Harian", res.get("message") or "Diproses")
    return res


@app.get("/api/report/daily.html")
def report_daily_html_ep(day: str = "", user: dict = Depends(require_auth)):
    return HTMLResponse(content=report_svc.render_daily_report_html(day=day))


@app.get("/api/report/daily.pdf")
def report_daily_pdf_ep(day: str = "", window_hours: int = 24, user: dict = Depends(require_auth)):
    pdf_b, d, _ = report_svc.render_daily_report_pdf(day=day, window_hours=window_hours, save_copy=True)
    fname = f"Laporan_CCTV_{d['day']}.pdf"
    return Response(
        content=pdf_b,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# --- Events, Media & Analytics ---
def _media_url(rel_path: str) -> str:
    return f"/api/media/{rel_path}" if rel_path else ""


def _event_public(ev: dict) -> dict:
    """Bentuk v10 + nama kolom yang dipakai aplikasi Flutter."""
    prof = ev.get("person_profile") or {}
    return {
        **ev,
        "detected_at": ev.get("ts") or "",
        "photo_url": _media_url(ev.get("photo_path") or ""),
        "clip_url": _media_url(ev.get("clip_path") or ""),
        "colors": [c for c in (prof.get("upper_color"), prof.get("lower_color")) if c],
    }


@app.get("/api/events")
def events_ep(
    limit: int = 50,
    suspicious_only: bool = False,
    q: str = "",
    suspicious: bool = False,
    category: str = "",
    offset: int = 0,
    user: dict = Depends(require_auth),
):
    rows, total = db.query_events(limit=limit, suspicious_only=suspicious_only or suspicious, q=q, category=category, offset=offset)
    items = [_event_public(e) for e in rows]
    return {"ok": True, "events": items, "items": items, "total": total, "has_more": max(0, offset) + len(items) < total}


@app.delete("/api/events/{uid}")
def event_delete_ep(uid: str, user: dict = Depends(require_admin)):
    row = db.delete_event(uid)
    if not row:
        raise HTTPException(404, "Kejadian tidak ditemukan.")
    root = cfg.DATA_DIR.resolve()
    for rel in (row.get("photo_path"), row.get("clip_path")):
        p = (root / rel).resolve() if rel else None
        if p and root in p.parents and p.parent.name in ("foto", "klip"):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
    db.record_audit(user["email"], user["role"], "event_delete", uid)
    return {"ok": True}


@app.get("/api/person/latest")
def person_latest_ep(user: dict = Depends(require_auth)):
    prof = dict(detector.latest_person_profile or {})
    age = round(max(0.0, time.time() - detector.latest_person_profile_ts), 1) if detector.latest_person_profile_ts else None
    return {
        "ok": True,
        "has_profile": bool(prof),
        "age_sec": age,
        "person_active": detector.is_person_active(),
        "profile": prof,
    }


@app.post("/api/person/analyze-now")
def person_analyze_now_ep(user: dict = Depends(require_auth)):
    res, _ = detector.analyze_live_frame(use_deepseek=True)
    return res


@app.post("/api/ai/analyze-live")
def ai_analyze_live_ep(user: dict = Depends(require_auth)):
    res, _ = detector.analyze_live_frame(use_deepseek=True)
    prof = res.get("profile") or {}
    return {
        **res,
        "analysis": {**prof, "summary": res.get("summary") or prof.get("activity") or res.get("message") or ""},
        "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
    }


@app.get("/api/analytics")
def analytics_ep(days: int = 7, user: dict = Depends(require_auth)):
    an = db.compute_analytics(days=days)
    per_day = {d["day"]: d for d in an["daily"]}
    today = datetime.date.today()
    by_day = []
    for back in range(max(1, min(366, days)) - 1, -1, -1):
        d = today - datetime.timedelta(days=back)
        row = per_day.get(d.isoformat()) or {}
        by_day.append({"date": d.isoformat(), "label": d.strftime("%d/%m"), "total": row.get("total", 0), "suspicious": row.get("suspicious", 0)})
    return {
        "ok": True,
        **an,
        "days": days,
        "by_day": by_day,
        "by_hour": [{"hour": h, "total": t, "suspicious": s} for h, (t, s) in enumerate(zip(an["hourly"], an["hourly_suspicious"]))],
        "top_tags": [{"name": k, "count": v} for k, v in sorted(an["by_category"].items(), key=lambda kv: -kv[1])],
    }


@app.get("/api/media/clean/{kind}/{filename}")
def media_clean_file_ep(kind: str, filename: str, level: str = "", user: dict = Depends(require_auth)):
    if kind not in ("klip", "rekaman", "timelapse"):
        raise HTTPException(400, "Tipe media tidak valid untuk pembersihan audio.")
    safe_name = filename.replace("/", "").replace("\\", "").replace("..", "")
    src = (cfg.DATA_DIR / kind / safe_name).resolve()
    if not str(src).startswith(str((cfg.DATA_DIR / kind).resolve())) or not src.is_file():
        raise HTTPException(404, "File media belum tersedia.")
    cleaned = audio_svc.clean_media_file(src, kind, level=level or cfg.AUDIO_DENOISE_LEVEL)
    return FileResponse(str(cleaned), media_type="video/mp4", headers={"X-Audio-Denoised": "1" if cleaned != src else "0"})


@app.get("/api/media/{kind}/{filename}")
def media_file_ep(kind: str, filename: str, user: dict = Depends(require_auth)):
    if kind == "event":  # alamat foto yang dipakai APK versi 20 ke bawah
        kind = "foto"
    if kind not in ("foto", "klip", "rekaman", "timelapse", "sweep180"):
        raise HTTPException(400, "Tipe media tidak valid.")
    safe_name = filename.replace("/", "").replace("\\", "").replace("..", "")
    target = (cfg.DATA_DIR / kind / safe_name).resolve()
    if not str(target).startswith(str((cfg.DATA_DIR / kind).resolve())) or not target.is_file():
        raise HTTPException(404, "File media belum tersedia.")
    ctype = "image/jpeg" if kind == "foto" else "video/mp4"
    return FileResponse(str(target), media_type=ctype)


@app.get("/api/recordings")
@app.get("/api/recordings/local")
def local_recordings_ep(limit: int = 60, user: dict = Depends(require_auth)):
    files = storage_svc.list_local_recordings(limit=limit)
    return {"ok": True, "files": files, "recordings": files}


@app.get("/api/plates")
def plates_ep(limit: int = 100, q: str = "", sort: str = "frequent", user: dict = Depends(require_auth)):
    rows = db.list_plates(limit=300)
    needle = re.sub(r"\s+", "", q).upper()
    if needle:
        rows = [r for r in rows if needle in str(r["plate"]).replace(" ", "").upper()]
    if sort == "recent":
        rows.sort(key=lambda r: str(r["last_seen"]), reverse=True)
    rows = rows[:max(1, limit)]
    return {"ok": True, "plates": rows, "items": rows, "total": len(rows), "ocr": plate_ocr.ocr_status()}


@app.post("/api/plates/scan-live")
def plates_scan_live_ep(user: dict = Depends(require_admin)):
    frame = detector._last_frame
    if frame is None:
        raise HTTPException(503, "Kamera belum mengirim gambar.")
    plate = plate_ocr.extract_plate_from_image(frame)
    if plate:
        db.upsert_plate(plate, vehicle_type="Kendaraan")
        return {"ok": True, "plate": plate, "plates": [plate], "message": f"Plat terbaca: {plate}"}
    ocr = plate_ocr.ocr_status()
    msg = "Tidak ada plat yang terbaca di gambar saat ini." if ocr["ready"] else "Paket pembaca plat (rapidocr-onnxruntime) belum terpasang di laptop."
    return {"ok": ocr["ready"], "plate": "", "plates": [], "message": msg}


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
    if not storage_svc.gdrive_configured():
        return {"ok": False, "error": "Google Drive belum dihubungkan."}

    def _sync():
        res = storage_svc.sync_local_to_drive()
        notifier_svc.notify_app_sync_async(user["email"], "Sync Google Drive", f"+{res.get('uploaded', 0)} upload, -{res.get('deleted', 0)} hapus lokal")
    _in_background("gdrive-sync-manual", _sync)
    return {"ok": True, "message": "Sync Google Drive berjalan di background."}


@app.post("/api/gdrive/cleanup")
def gdrive_cleanup_ep(user: dict = Depends(require_admin)):
    db.record_audit(user["email"], user["role"], "gdrive_cleanup", "Pembersihan kuota Google Drive")
    return storage_svc.cleanup_drive_quota(force=True)


@app.post("/api/r2/test")
def r2_test_ep(user: dict = Depends(require_admin)):
    ok, msg = storage_svc.r2_test_connection()
    return {"ok": ok, "message": msg}


@app.get("/api/config/all")
def config_all_ep(user: dict = Depends(require_admin)):
    return {
        "rtsp_url": cfg.RTSP_URL,
        "instant_alarm": cfg.INSTANT_ALARM,
        "privacy_mode": cfg.PRIVACY_MODE,
        "danger_roi": cfg.DANGER_ROI,
        "loiter_seconds": cfg.LOITER_SECONDS,
        "quiet_start": cfg.QUIET_START,
        "quiet_end": cfg.QUIET_END,
        "gdrive": {
            "mode": cfg.GDRIVE_BACKUP_MODE,
            "delete_local": cfg.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD,
            "quota_gb": cfg.GDRIVE_QUOTA_GB,
            "quota_keep_pct": cfg.GDRIVE_QUOTA_KEEP_PCT,
            "folder_name": cfg.GDRIVE_FOLDER_NAME,
        },
        "r2": storage_svc.r2_summary(),
        "notify": {
            "has_telegram": bool(cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID),
            "telegram_chat_id": cfg.TELEGRAM_CHAT_ID,
            "discord_webhook_url": cfg.DISCORD_WEBHOOK_URL,
            "wa_target": cfg.WA_TARGET,
            "has_fonnte": bool(cfg.FONNTE_TOKEN),
            "daily_report_enabled": cfg.DAILY_REPORT_ENABLED,
            "daily_report_time": cfg.DAILY_REPORT_TIME,
        },
        "roles": auth_svc.list_roles(),
        "audio": audio_svc.get_audio_settings(),
        "siren": siren_svc.siren.status(),
        "ezviz": ezviz_svc.ezviz_cloud.status(),
    }


@app.post("/api/config/camera")
def config_camera_ep(req: CameraConfigReq, user: dict = Depends(require_admin)):
    url = req.rtsp_url.strip()
    if not url.lower().startswith("rtsp://"):
        raise HTTPException(400, "URL harus diawali rtsp://")
    cfg.update_env({"RTSP_URL": url})
    hub.reload_source(url)
    db.record_audit(user["email"], user["role"], "camera_config", "Update RTSP URL")
    return {"ok": True}


@app.post("/api/config/storage")
def config_storage_ep(req: StorageConfigReq, user: dict = Depends(require_admin)):
    updates = {
        "GDRIVE_BACKUP_MODE": req.gdrive_mode if req.gdrive_mode in ("off", "suspicious", "all_clips", "all_with_24h") else "all_with_24h",
        "GDRIVE_DELETE_LOCAL_AFTER_UPLOAD": "1" if req.gdrive_delete_local else "0",
        "GDRIVE_QUOTA_GB": str(max(5.0, float(req.gdrive_quota_gb or 100.0))),
        "GDRIVE_QUOTA_KEEP_PCT": str(max(50, min(98, int(req.gdrive_quota_keep_pct or 85)))),
        "GDRIVE_FOLDER_NAME": req.gdrive_folder_name.strip() or "CCTV-Satpam",
        "R2_BACKUP_MODE": req.r2_mode if req.r2_mode in ("off", "suspicious", "all_clips") else "suspicious",
        "R2_ENDPOINT": req.r2_endpoint.strip().rstrip("/"),
        "R2_BUCKET": req.r2_bucket.strip(),
        "R2_PUBLIC_URL": req.r2_public_url.strip().rstrip("/"),
    }
    if req.r2_access_key_id.strip():
        updates["R2_ACCESS_KEY_ID"] = req.r2_access_key_id.strip()
    if req.r2_secret_access_key.strip():
        updates["R2_SECRET_ACCESS_KEY"] = req.r2_secret_access_key.strip()
    cfg.update_env(_only_sent(req, updates, {
        "gdrive_mode": "GDRIVE_BACKUP_MODE", "gdrive_delete_local": "GDRIVE_DELETE_LOCAL_AFTER_UPLOAD", "gdrive_quota_gb": "GDRIVE_QUOTA_GB",
        "gdrive_quota_keep_pct": "GDRIVE_QUOTA_KEEP_PCT", "gdrive_folder_name": "GDRIVE_FOLDER_NAME", "r2_mode": "R2_BACKUP_MODE",
        "r2_endpoint": "R2_ENDPOINT", "r2_bucket": "R2_BUCKET", "r2_public_url": "R2_PUBLIC_URL",
    }))
    db.record_audit(user["email"], user["role"], "storage_config", f"gdrive={updates['GDRIVE_BACKUP_MODE']}, r2={updates['R2_BACKUP_MODE']}")
    return {"ok": True}


@app.post("/api/settings/notifications")
@app.post("/api/config/notify")
def config_notify_ep(req: NotifyConfigReq, user: dict = Depends(require_admin)):
    updates = {
        "TELEGRAM_CHAT_ID": req.telegram_chat_id.strip(),
        "DISCORD_WEBHOOK_URL": req.discord_webhook_url.strip(),
        "WA_TARGET": req.wa_target.strip(),
        "DAILY_REPORT_ENABLED": "1" if req.daily_report_enabled else "0",
        "DAILY_REPORT_TIME": (req.daily_report_time or "06:00")[:5],
    }
    if req.telegram_token.strip():
        updates["TELEGRAM_TOKEN"] = req.telegram_token.strip()
    if req.fonnte_token.strip():
        updates["FONNTE_TOKEN"] = req.fonnte_token.strip()
    cfg.update_env(_only_sent(req, updates, {
        "telegram_chat_id": "TELEGRAM_CHAT_ID", "discord_webhook_url": "DISCORD_WEBHOOK_URL", "wa_target": "WA_TARGET",
        "daily_report_enabled": "DAILY_REPORT_ENABLED", "daily_report_time": "DAILY_REPORT_TIME",
    }))
    db.record_audit(user["email"], user["role"], "notify_config", "Update integrasi Telegram/Discord/WA")
    return {"ok": True}


@app.post("/api/notify/test")
def notify_test_ep(user: dict = Depends(require_admin)):
    jpg = (detector.latest_jpg if detector.latest_jpg else None) or hub.snapshot_jpeg(timeout=2.5) or b""
    return {"ok": True, "results": notifier_svc.send_test_all(jpg_bytes=jpg)}


@app.post("/api/telegram/send-menu")
def telegram_send_menu_ep(user: dict = Depends(require_admin)):
    ok = tg_bot_svc.tg_bot.send_dashboard()
    db.record_audit(user["email"], user["role"], "telegram_send_menu", f"ok={ok}")
    return {"ok": ok, "message": "Panel Kontrol Interaktif dikirim ke Telegram!" if ok else "Telegram Token/Chat ID belum terpasang."}


@app.get("/api/users/roles")
def users_roles_ep(user: dict = Depends(require_admin)):
    return auth_svc.list_roles()


@app.post("/api/users/create-viewer")
def users_create_viewer_ep(req: CreateViewerReq, user: dict = Depends(require_admin)):
    ok, msg = auth_svc.create_viewer_account(req.email, req.password)
    if not ok:
        raise HTTPException(400, msg)
    db.record_audit(user["email"], user["role"], "create_viewer", req.email.strip().lower())
    return {"ok": True, "message": msg, "roles": auth_svc.list_roles()}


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
    cfg.update_env(_only_sent(req, updates, {"deepseek_model": "DEEPSEEK_MODEL", "deepseek_base_url": "DEEPSEEK_BASE_URL"}))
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


_disk_counts: dict = {"ts": 0.0, "isi": {}}


def _media_counts() -> dict:
    """Jumlah berkas per folder untuk aplikasi Flutter; dihitung paling sering semenit sekali."""
    now = time.time()
    if now - _disk_counts["ts"] > 60.0:
        isi = {}
        for kind, pattern in (("foto", "*.jpg"), ("klip", "*.mp4"), ("rekaman", "*.mp4")):
            folder = cfg.DATA_DIR / kind
            isi[kind] = {"n": sum(1 for _ in folder.glob(pattern)) if folder.is_dir() else 0}
        _disk_counts.update(ts=now, isi=isi)
    return _disk_counts["isi"]


_status_cache: dict = {}
_status_cache_ts: float = 0.0


# --- System Metrics & Audit Trail ---
@app.get("/api/status")
def status_ep(user: dict = Depends(require_auth)):
    global _status_cache, _status_cache_ts
    now_t = time.time()
    if _status_cache and (now_t - _status_cache_ts) < 1.5:
        out = dict(_status_cache)
        out["user_email"] = user["email"]
        out["user_role"] = user["role"]
        return out
    du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
    uptime_s = max(0, int(now_t - _BOOT_TS))
    online = detector.is_stream_online()
    ai_state = deepseek_pool.get_status()
    tunnel_state = tunnel_svc.tunnel.status()
    res = {
        # Nama kolom yang dipakai aplikasi web & APK v20
        "camera_online": online,
        "camera_id": cfg.CAMERA_ID,
        "notify": {"daily_report_enabled": cfg.DAILY_REPORT_ENABLED, "daily_report_time": cfg.DAILY_REPORT_TIME},
        # Nama kolom yang dipakai aplikasi Flutter
        "is_vercel": IS_VERCEL,
        "stream": online,
        "perekam": recorder.running,
        "detektor": online and detector._model is not None,
        "gemini_on": bool(cfg.DEEPSEEK_API_KEY or cfg.DEEPSEEK_API_KEY_2),
        "last_person": (detector.latest_person_profile or {}).get("ts"),
        "retensi_hari": cfg.RETENTION_DAYS,
        "tunnel_active": bool(tunnel_svc.tunnel.get_url()),
        "web_port": cfg.V10_PORT,
        "isi": _media_counts(),
        "detector_error": detector.last_error,
        "plate_ocr": plate_ocr.ocr_status(),
        "deps": dict(deps_svc.state),
        "version": "20.0",
        "user_email": user["email"],
        "user_role": user["role"],
        "uptime_human": f"{uptime_s // 3600}j {(uptime_s % 3600) // 60}m",
        "disk_free_gb": round(du.free / (1024 ** 3), 1),
        "disk_total_gb": round(du.total / (1024 ** 3), 1),
        "instant_alarm": cfg.INSTANT_ALARM,
        "privacy_mode": cfg.PRIVACY_MODE,
        "danger_roi": cfg.DANGER_ROI,
        "loiter_seconds": cfg.LOITER_SECONDS,
        "timelapse_frames_today": timelapse_svc.timelapse.frames_today_count(),
        "hub": hub.stream_stats(),
        "detector_online": online,
        "fps": detector.fps,
        "recorder_running": recorder.running,
        "watchdog": watchdog.snapshot(),
        "patrol": ptz_svc.ptz_patrol.status(),
        "ptz_presets": ptz_svc.list_saved_presets(),
        "ptz_speed": cfg.PTZ_SPEED,
        "ptz_step_sec": cfg.PTZ_STEP_SEC,
        "siaga_manual_only": cfg.SIAGA_MANUAL_ONLY,
        "known_faces_count": len(db.list_known_faces()),
        "camera_health": db.list_camera_health(limit=8),
        "updater": updater_svc.updater.status(),
        "perf": perf_svc.perf_guard.status(),
        "sweep180": sweep_svc.sweep180.status(),
        "hud_enabled": cfg.HUD_OVERLAY_ENABLED,
        "motion_detect_enabled": cfg.MOTION_DETECT_ENABLED,
        "last_motion_pct": detector.last_motion_pct,
        "ai": ai_state,
        "tunnel": tunnel_state,
        "tg_bot_active": tg_bot_svc.tg_bot.running,
        "tg_bot": {
            "active": tg_bot_svc.tg_bot.running,
            "last_command": tg_bot_svc.tg_bot.last_command,
            "last_command_ts": tg_bot_svc.tg_bot.last_command_ts,
            "last_error": tg_bot_svc.tg_bot.last_error,
        },
        "gdrive_configured": storage_svc.gdrive_configured(),
        "r2_configured": storage_svc.r2_configured(),
        "audio": {
            **audio_svc.get_audio_settings(),
            "stream": hub.stream_audio_info(),
            "recorder_denoised": recorder.audio_denoised,
        },
        "siren": siren_svc.siren.status(),
        "siren_active": siren_svc.siren.status()["active"],
        "ezviz": ezviz_svc.ezviz_cloud.status(),
        "latest_person": detector.latest_person_profile or None,
        "night_active": detector.night_active or detector.is_night_vision_active(),
        "frame_luma": detector.frame_luma,
    }
    _status_cache = dict(res)
    _status_cache_ts = now_t
    return res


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


@app.get("/tg-live")
def tg_live_ep():
    """Halaman Telegram Mini App Live Video Ultra-Smooth (WebRTC + 25fps MJPEG + Kontrol Cepat)."""
    return HTMLResponse(
        content=tg_live_page.render_tg_live_html(),
        headers={"Cache-Control": "no-store"},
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
        if full_path and target.is_file() and DIST_DIR.resolve() in target.parents:
            return FileResponse(str(target))
        idx = DIST_DIR / "index.html"
        if idx.is_file():
            return FileResponse(str(idx))
    return Response(content="<h1>CCTV Satpam v10 API Aktif</h1><p>Jalankan build frontend Svelte 5 di v10/frontend.</p>", media_type="text/html")
