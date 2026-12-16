"""Layanan Notifikasi Non-Blocking v10 (Telegram, Discord, WhatsApp Fonnte).
Selalu terkirim cepat dengan hasil detektor lokal — tidak pernah menunggu AI cloud."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from ..settings import cfg

_last_sent = 0.0
_lock = threading.Lock()


def send_alert_async(event: dict, jpg_bytes: bytes | None = None):
    global _last_sent
    now = time.time()
    with _lock:
        if not event.get("suspicious") and (now - _last_sent) < cfg.NOTIFY_COOLDOWN:
            return
        _last_sent = now
    threading.Thread(target=_dispatch, args=(event, jpg_bytes), daemon=True).start()


def _dispatch(event: dict, jpg_bytes: bytes | None):
    title = f"{'🚨 MENCURIGAKAN' if event.get('suspicious') else '📌 Deteksi'}: {event.get('label', 'Aktivitas')}"
    text = f"{title}\nWaktu: {event.get('ts', '')}\nKamera: {cfg.CAMERA_ID}"
    if cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
        try:
            url = f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendMessage"
            data = urllib.parse.urlencode({"chat_id": cfg.TELEGRAM_CHAT_ID, "text": text}).encode("utf-8")
            urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST"), timeout=10.0).read()
        except Exception:
            pass
    if cfg.DISCORD_WEBHOOK_URL:
        try:
            req = urllib.request.Request(
                cfg.DISCORD_WEBHOOK_URL,
                data=json.dumps({"content": text}).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-v10"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10.0).read()
        except Exception:
            pass
    if cfg.FONNTE_TOKEN and cfg.WA_TARGET:
        try:
            data = urllib.parse.urlencode({"target": cfg.WA_TARGET, "message": text}).encode("utf-8")
            req = urllib.request.Request("https://api.fonnte.com/send", data=data, headers={"Authorization": cfg.FONNTE_TOKEN}, method="POST")
            urllib.request.urlopen(req, timeout=10.0).read()
        except Exception:
            pass
