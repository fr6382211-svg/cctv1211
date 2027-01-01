"""Entrypoint Terpadu CCTV Satpam v10.
Urutan startup yang terjamin stabil:
1. Init satu SQLite (v10.db)
2. Start go2rtc Single-Connection Video Hub (1 koneksi saja ke EZVIZ)
3. Start AI Worker (antrean DeepSeek non-blocking)
4. Start Perekam 24 Jam (menarik dari go2rtc lokal)
5. Start Detektor YOLO (menarik dari go2rtc lokal) + Notifier non-blocking
6. Start Penjaga Kamera Berlapis + Wi-Fi Hunter + DeepSeek Advisor
7. Start Patroli PTZ 21:00-05:00 & Google Drive Cloud-First Sync
8. Start FastAPI Server (WebRTC + REST API + Frontend Svelte 5)"""
from __future__ import annotations

import os
import threading
import uvicorn
from . import db
from .ai.worker import ai_worker
from .api.app import app
from .services import ezviz_cloud as ezviz_svc
from .services import deps, notifier, perf_guard, ptz, siren, storage, sweep180, tg_bot, timelapse, tunnel, updater
from .settings import IS_VERCEL, apply_optimal_v19_defaults, cfg
from .video.detector import detector
from .video.hub import hub
from .video.recorder import recorder
from .video.watchdog import watchdog


def boot_services():
    db.init_db()
    if not IS_VERCEL and os.getenv("V19_CLEAN_RESET") != "1":
        apply_optimal_v19_defaults()
    hub_ok = hub.start(cfg.RTSP_URL)
    print(f"[v19] go2rtc Video Hub: {'AKTIF' if hub_ok else 'OFFLINE (fallback RTSP langsung)'}", flush=True)
    ai_worker.start()
    detector._notifier_fn = notifier.send_alert_async
    watchdog._is_online_fn = detector.is_stream_online
    ptz.ptz_patrol._is_person_active_fn = detector.is_person_active
    ptz.ptz_patrol._grab_photo_fn = lambda: hub.snapshot_jpeg(timeout=4.0) or detector.latest_jpg or None
    ptz.ptz_patrol._send_photo_fn = notifier.send_patrol_photo_all
    sweep180.sweep180._is_busy_fn = lambda: detector.is_person_active()
    recorder.start()
    detector.start()
    watchdog.start()
    ptz.ptz_patrol.start()
    storage.start_sync_thread()
    tunnel.tunnel.start()
    tg_bot.tg_bot.start()
    tg_bot.tg_bot.start_daily_report()
    timelapse.timelapse.start()
    perf_guard.perf_guard.start()
    sweep180.sweep180.start()
    updater.updater.start()
    deps.start()
    # Pre-build WAV sirine 8kHz di background agar pemicu sirine pertama langsung instan (<50ms)
    if not IS_VERCEL:
        threading.Thread(target=siren.ensure_loud_wav, daemon=True, name="v19-siren-prewarm").start()
    if not IS_VERCEL and ezviz_svc.ezviz_cloud.is_configured() and not cfg.EZVIZ_CLOUD_SIREN:
        threading.Thread(target=ezviz_svc.ezviz_cloud.silence_camera_beep, daemon=True, name="v14-ezviz-silence").start()
    db.record_audit("system", "system", "v19_boot", f"port={cfg.V10_PORT}, hub={hub_ok}")


def main():
    boot_services()
    uvicorn.run(app, host="0.0.0.0", port=cfg.V10_PORT, log_level="warning")


if __name__ == "__main__":
    import sys

    if "--lama" in sys.argv or os.getenv("SATPAM_SISTEM") == "lama":
        main()
    else:
        # Sistem baru (v10/satpam). Bila tidak bisa menyala, pengawasnya sendiri yang menjalankan sistem lama ini.
        from v10.satpam.supervisor import main as run_new
        run_new()
