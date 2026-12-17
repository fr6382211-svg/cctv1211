"""Layanan Notifikasi Non-Blocking v11 (Telegram Foto+Teks, Discord, WhatsApp Fonnte).
Selalu terkirim cepat dengan hasil detektor lokal — tidak pernah menunggu AI cloud."""
from __future__ import annotations

import json
import pathlib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from ..settings import IS_VERCEL, cfg

_last_sent = 0.0
_lock = threading.Lock()


def alert_quick_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "📸 Foto Ulang", "callback_data": "cb:foto"},
                {"text": "🎬 Kirim Klip", "callback_data": "cb:klip"},
            ],
            [
                {"text": "🔔 Siaga Penuh", "callback_data": "cb:toggle_alarm"},
                {"text": "🙈 Privasi", "callback_data": "cb:toggle_privasi"},
                {"text": "🏠 Menu", "callback_data": "cb:menu"},
            ],
        ]
    }


def send_telegram_text(text: str, chat_id: str = "", reply_markup: dict | None = None) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and text):
        return False
    body: dict = {"chat_id": cid, "text": text[:4096]}
    if reply_markup:
        body["reply_markup"] = reply_markup
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendMessage",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=12.0).read()
        return True
    except Exception:
        return False


def edit_telegram_text(chat_id: str, message_id: int, text: str, reply_markup: dict | None = None) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and message_id and text):
        return send_telegram_text(text, chat_id=cid, reply_markup=reply_markup)
    body: dict = {"chat_id": cid, "message_id": int(message_id), "text": text[:4096]}
    if reply_markup:
        body["reply_markup"] = reply_markup
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/editMessageText",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=10.0).read()
        return True
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", "ignore").lower()
        except Exception:
            pass
        if "message is not modified" in err_body:
            return True
        return send_telegram_text(text, chat_id=cid, reply_markup=reply_markup)
    except Exception:
        return send_telegram_text(text, chat_id=cid, reply_markup=reply_markup)


def answer_callback_query(callback_query_id: str, text: str = "") -> bool:
    if not (cfg.TELEGRAM_TOKEN and callback_query_id):
        return False
    body: dict = {"callback_query_id": callback_query_id}
    if text:
        body["text"] = text[:180]
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/answerCallbackQuery",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=6.0).read()
        return True
    except Exception:
        return False


def send_telegram_photo(
    jpg_bytes: bytes, caption: str = "", chat_id: str = "", reply_markup: dict | None = None
) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and jpg_bytes):
        return False
    try:
        b = uuid.uuid4().hex
        def _fld(name: str, val: str) -> bytes:
            return f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode("utf-8")
        body = _fld("chat_id", cid) + _fld("caption", caption[:1000])
        if reply_markup:
            body += _fld("reply_markup", json.dumps(reply_markup))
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


def send_telegram_video(
    video_path: pathlib.Path, caption: str = "", chat_id: str = "", reply_markup: dict | None = None
) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and video_path and video_path.is_file()):
        return False
    try:
        if video_path.stat().st_size > 48 * 1024 * 1024 or video_path.stat().st_size == 0:
            return False
        b = uuid.uuid4().hex
        def _fld(name: str, val: str) -> bytes:
            return f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode("utf-8")
        body = _fld("chat_id", cid) + _fld("caption", caption[:1000]) + _fld("supports_streaming", "true")
        if reply_markup:
            body += _fld("reply_markup", json.dumps(reply_markup))
        fname = video_path.name.replace('"', "")
        body += (
            f'--{b}\r\nContent-Disposition: form-data; name="video"; filename="{fname}"\r\n'
            f'Content-Type: video/mp4\r\n\r\n'
        ).encode("utf-8") + video_path.read_bytes() + f"\r\n--{b}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendVideo",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={b}"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=45.0).read()
        return True
    except Exception:
        return False


def send_telegram_document(file_bytes: bytes, filename: str, caption: str = "", chat_id: str = "") -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and file_bytes):
        return False
    try:
        b = uuid.uuid4().hex
        def _fld(name: str, val: str) -> bytes:
            return f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode("utf-8")
        body = _fld("chat_id", cid) + _fld("caption", caption[:1000])
        fname = (filename or "dokumen.txt").replace('"', "")
        body += (
            f'--{b}\r\nContent-Disposition: form-data; name="document"; filename="{fname}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n'
        ).encode("utf-8") + file_bytes + f"\r\n--{b}--\r\n".encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendDocument",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={b}"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=25.0).read()
        return True
    except Exception:
        return False


def notify_app_sync_async(actor_email: str, action: str, detail: str = ""):
    if IS_VERCEL or not (cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID):
        return
    txt = f"📱 Sinkron dari Aplikasi ({actor_email})\n• {action}: {detail}".strip()
    kb = {"inline_keyboard": [[{"text": "🏠 Buka Panel Kontrol", "callback_data": "cb:menu"}]]}
    threading.Thread(
        target=send_telegram_text,
        kwargs={"text": txt, "reply_markup": kb},
        daemon=True,
        name="v12-tg-sync",
    ).start()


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
        kb = alert_quick_markup()
        sent_photo = bool(jpg_bytes) and send_telegram_photo(jpg_bytes, text, reply_markup=kb)
        if not sent_photo:
            send_telegram_text(text, reply_markup=kb)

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
