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

import uvicorn
from . import db
from .ai.worker import ai_worker
from .api.app import app
from .services import notifier, ptz, storage, tg_bot, timelapse, tunnel
from .settings import cfg
from .video.detector import detector
from .video.hub import hub
from .video.recorder import recorder
from .video.watchdog import watchdog


def boot_services():
    db.init_db()
    hub_ok = hub.start(cfg.RTSP_URL)
    print(f"[v11] go2rtc Video Hub: {'AKTIF' if hub_ok else 'OFFLINE (fallback RTSP langsung)'}", flush=True)
    ai_worker.start()
    detector._notifier_fn = notifier.send_alert_async
    watchdog._is_online_fn = detector.is_stream_online
    ptz.ptz_patrol._is_person_active_fn = detector.is_person_active
    recorder.start()
    detector.start()
    watchdog.start()
    ptz.ptz_patrol.start()
    storage.start_sync_thread()
    tunnel.tunnel.start()
    tg_bot.tg_bot.start()
    tg_bot.tg_bot.start_daily_report()
    timelapse.timelapse.start()
    db.record_audit("system", "system", "v12_boot", f"port={cfg.V10_PORT}, hub={hub_ok}")


def main():
    boot_services()
    uvicorn.run(app, host="0.0.0.0", port=cfg.V10_PORT, log_level="warning")


if __name__ == "__main__":
    main()
