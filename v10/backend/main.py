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
from .services import notifier, ptz, storage, tg_bot, timelapse, tunnel
from .settings import IS_VERCEL, cfg
from .video.detector import detector
from .video.hub import hub
from .video.recorder import recorder
from .video.watchdog import watchdog


def boot_services():
    db.init_db()
    if not IS_VERCEL and os.getenv("PTZ_PATROL_30M_PHOTO_MIGRATED") != "1":
        cfg.update_env({
            "PTZ_PATROL_ENABLED": "1",
            "PTZ_PATROL_START": "00:00",
            "PTZ_PATROL_END": "23:59",
            "PTZ_PATROL_INTERVAL_MIN": "30",
            "PTZ_PATROL_SEND_PHOTO": "1",
            "PTZ_PATROL_30M_PHOTO_MIGRATED": "1",
        })
    hub_ok = hub.start(cfg.RTSP_URL)
    print(f"[v11] go2rtc Video Hub: {'AKTIF' if hub_ok else 'OFFLINE (fallback RTSP langsung)'}", flush=True)
    ai_worker.start()
    detector._notifier_fn = notifier.send_alert_async
    watchdog._is_online_fn = detector.is_stream_online
    ptz.ptz_patrol._is_person_active_fn = detector.is_person_active
    ptz.ptz_patrol._grab_photo_fn = lambda: hub.snapshot_jpeg(timeout=4.0) or detector.latest_jpg or None
    ptz.ptz_patrol._send_photo_fn = notifier.send_patrol_photo_all
    recorder.start()
    detector.start()
    watchdog.start()
    ptz.ptz_patrol.start()
    storage.start_sync_thread()
    tunnel.tunnel.start()
    tg_bot.tg_bot.start()
    tg_bot.tg_bot.start_daily_report()
    timelapse.timelapse.start()
    if not IS_VERCEL and ezviz_svc.ezviz_cloud.is_configured() and not cfg.EZVIZ_CLOUD_SIREN:
        threading.Thread(target=ezviz_svc.ezviz_cloud.silence_camera_beep, daemon=True, name="v14-ezviz-silence").start()
    db.record_audit("system", "system", "v12_boot", f"port={cfg.V10_PORT}, hub={hub_ok}")


def main():
    boot_services()
    uvicorn.run(app, host="0.0.0.0", port=cfg.V10_PORT, log_level="warning")


if __name__ == "__main__":
    main()
