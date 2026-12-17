"""Layanan Notifikasi Non-Blocking v11 (Telegram Foto+Teks, Discord, WhatsApp Fonnte).
Selalu terkirim cepat dengan hasil detektor lokal — tidak pernah menunggu AI cloud."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
import uuid
from ..settings import cfg

_last_sent = 0.0
_lock = threading.Lock()


def send_telegram_text(text: str, chat_id: str = "") -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and text):
        return False
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendMessage",
            data=json.dumps({"chat_id": cid, "text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=12.0).read()
        return True
    except Exception:
        return False


def send_telegram_photo(jpg_bytes: bytes, caption: str = "", chat_id: str = "") -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and jpg_bytes):
        return False
    try:
        b = uuid.uuid4().hex
        def _fld(name: str, val: str) -> bytes:
            return f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode("utf-8")
        body = _fld("chat_id", cid) + _fld("caption", caption[:1000])
        body += (
            f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="cctv.jpg"\r\n'
            f'Content-Type: image/jpeg\r\n\r\n'
        ).encode("utf-8") + jpg_bytes + f"\r\n--{b}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendPhoto",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={b}"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=18.0).read()
        return True
    except Exception:
        return False


def send_alert_async(event: dict, jpg_bytes: bytes | None = None):
    global _last_sent
    now = time.time()
    with _lock:
        if not event.get("suspicious") and (now - _last_sent) < cfg.NOTIFY_COOLDOWN:
            return
        _last_sent = now
    threading.Thread(target=_dispatch, args=(event, jpg_bytes), daemon=True, name="v11-notify").start()


def _dispatch(event: dict, jpg_bytes: bytes | None):
    title = f"{'🚨 MENCURIGAKAN' if event.get('suspicious') else '📌 Deteksi'}: {event.get('label', 'Aktivitas')}"
    reasons = event.get("reasons") or []
    r_line = f"\nAlasan: {', '.join(reasons)}" if reasons else ""
    text = f"{title}\nWaktu: {event.get('ts', '')}\nKamera: {cfg.CAMERA_ID}{r_line}"

    if cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
        sent_photo = bool(jpg_bytes) and send_telegram_photo(jpg_bytes, text)
        if not sent_photo:
            send_telegram_text(text)

    if cfg.DISCORD_WEBHOOK_URL:
        try:
            req = urllib.request.Request(
                cfg.DISCORD_WEBHOOK_URL,
                data=json.dumps({"content": text}).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-v11"},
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


def send_test_all() -> dict:
    msg = "🔔 Tes Notifikasi CCTV Satpam v11 berhasil! Semua jalur siap."
    res = {"telegram": False, "discord": False, "whatsapp": False}
    if cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
        res["telegram"] = send_telegram_text(msg)
    if cfg.DISCORD_WEBHOOK_URL:
        try:
            req = urllib.request.Request(
                cfg.DISCORD_WEBHOOK_URL,
                data=json.dumps({"content": msg}).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-v11"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10.0).read()
            res["discord"] = True
        except Exception:
            pass
    if cfg.FONNTE_TOKEN and cfg.WA_TARGET:
        try:
            data = urllib.parse.urlencode({"target": cfg.WA_TARGET, "message": msg}).encode("utf-8")
            req = urllib.request.Request("https://api.fonnte.com/send", data=data, headers={"Authorization": cfg.FONNTE_TOKEN}, method="POST")
            urllib.request.urlopen(req, timeout=10.0).read()
            res["whatsapp"] = True
        except Exception:
            pass
    return res
