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


def _plain(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def send_telegram_text(text: str, chat_id: str = "", reply_markup: dict | None = None) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and text):
        return False
    body: dict = {"chat_id": cid, "text": _plain(text)[:4096]}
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
    body: dict = {"chat_id": cid, "message_id": int(message_id), "text": _plain(text)[:4096]}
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


def _post_multipart(
    url: str,
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    mime: str = "image/jpeg",
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> bytes:
    b = uuid.uuid4().hex
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    if file_bytes and file_field:
        clean_fn = (filename or "file.bin").replace('"', "")
        parts.append(
            f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{clean_fn}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode("utf-8")
            + file_bytes
            + b"\r\n"
        )
    parts.append(f"--{b}--\r\n".encode("utf-8"))
    hdrs = {"Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "CCTVSatpam-v12"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=b"".join(parts), headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def send_telegram_photo(
    jpg_bytes: bytes, caption: str = "", chat_id: str = "", reply_markup: dict | None = None
) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and jpg_bytes):
        return False
    fields = {"chat_id": cid, "caption": _plain(caption)[:1000]}
    if reply_markup:
        fields["reply_markup"] = json.dumps(reply_markup)
    try:
        _post_multipart(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendPhoto",
            fields, "photo", "cctv.jpg", jpg_bytes, "image/jpeg", timeout=18.0,
        )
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
        sz = video_path.stat().st_size
        if sz > 48 * 1024 * 1024 or sz == 0:
            return False
        fields = {"chat_id": cid, "caption": _plain(caption)[:1000], "supports_streaming": "true"}
        if reply_markup:
            fields["reply_markup"] = json.dumps(reply_markup)
        _post_multipart(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendVideo",
            fields, "video", video_path.name, video_path.read_bytes(), "video/mp4", timeout=45.0,
        )
        return True
    except Exception:
        return False


def send_telegram_document(file_bytes: bytes, filename: str, caption: str = "", chat_id: str = "") -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and file_bytes):
        return False
    fn = filename or "dokumen.txt"
    mime = "application/pdf" if fn.lower().endswith(".pdf") else "application/octet-stream"
    try:
        _post_multipart(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendDocument",
            {"chat_id": cid, "caption": _plain(caption)[:1000]},
            "document", fn, file_bytes, mime, timeout=30.0,
        )
        return True
    except Exception:
        return False


def send_telegram_audio(
    mp3_bytes: bytes, filename: str = "suara_cctv.mp3", caption: str = "", chat_id: str = "", title: str = "Audio Jernih CCTV"
) -> bool:
    cid = (chat_id or cfg.TELEGRAM_CHAT_ID or "").strip()
    if not (cfg.TELEGRAM_TOKEN and cid and mp3_bytes):
        return False
    try:
        _post_multipart(
            f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/sendAudio",
            {"chat_id": cid, "caption": _plain(caption)[:1000], "title": title[:64]},
            "audio", filename or "suara_cctv.mp3", mp3_bytes, "audio/mpeg", timeout=30.0,
        )
        return True
    except Exception:
        return False


def download_telegram_file(file_id: str) -> tuple[bytes, str]:
    if not (cfg.TELEGRAM_TOKEN and file_id):
        return b"", ""
    try:
        meta_url = f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/getFile?file_id={urllib.parse.quote(file_id)}"
        with urllib.request.urlopen(meta_url, timeout=12.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        fp = str((d.get("result") or {}).get("file_path") or "")
        if not fp:
            return b"", ""
        dl_url = f"https://api.telegram.org/file/bot{cfg.TELEGRAM_TOKEN}/{fp}"
        with urllib.request.urlopen(dl_url, timeout=25.0) as r2:
            raw = r2.read()
        ext = pathlib.Path(fp).suffix or ".ogg"
        return raw, ext
    except Exception:
        return b"", ""


def send_discord_document(
    file_bytes: bytes, filename: str, title: str, description: str
) -> tuple[bool, str]:
    url = (cfg.DISCORD_WEBHOOK_URL or "").strip()
    if not url or not file_bytes:
        return False, "Discord Webhook belum diisi"
    embed: dict = {
        "title": title[:250],
        "description": description[:1800],
        "color": 0x10B981,
        "footer": {"text": f"CCTV Satpam · {cfg.CAMERA_ID}"},
    }
    fn = filename or "laporan.pdf"
    mime = "application/pdf" if fn.lower().endswith(".pdf") else "application/octet-stream"
    try:
        pj = json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False)
        _post_multipart(url, {"payload_json": pj}, "files[0]", fn, file_bytes, mime, timeout=25.0)
        return True, "Terkirim ke Discord"
    except Exception as e:
        return False, f"Gagal kirim file Discord: {e}"


def send_discord_message(
    title: str, description: str, suspicious: bool = False, jpg_bytes: bytes = b""
) -> tuple[bool, str]:
    url = (cfg.DISCORD_WEBHOOK_URL or "").strip()
    if not url:
        return False, "Discord Webhook belum diisi"
    embed: dict = {
        "title": title[:250],
        "description": description[:1800],
        "color": 0xEF4444 if suspicious else 0x10B981,
        "footer": {"text": f"CCTV Satpam · {cfg.CAMERA_ID}"},
    }
    try:
        if jpg_bytes:
            embed["image"] = {"url": "attachment://cctv.jpg"}
            pj = json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False)
            _post_multipart(url, {"payload_json": pj}, "files[0]", "cctv.jpg", jpg_bytes, "image/jpeg", timeout=15.0)
        else:
            req = urllib.request.Request(
                url,
                data=json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-v12"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=12.0).read()
        return True, "Discord terkirim"
    except Exception as e:
        return False, str(e)


def send_whatsapp_fonnte(message: str, jpg_bytes: bytes = b"") -> tuple[bool, str]:
    tok = (cfg.FONNTE_TOKEN or "").strip()
    target = (cfg.WA_TARGET or "").strip()
    if not (tok and target):
        return False, "Token Fonnte/WA belum diisi"
    if jpg_bytes:
        try:
            raw = _post_multipart(
                "https://api.fonnte.com/send",
                {"target": target, "message": message[:2500], "countryCode": "62"},
                "file", "cctv.jpg", jpg_bytes, "image/jpeg",
                headers={"Authorization": tok}, timeout=18.0,
            )
            resp = json.loads(raw.decode("utf-8", "ignore"))
            if resp.get("status") is not False:
                return True, "WhatsApp foto terkirim"
        except Exception:
            pass
    try:
        data = urllib.parse.urlencode({"target": target, "message": message[:2500], "countryCode": "62"}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.fonnte.com/send",
            data=data,
            headers={"Authorization": tok, "User-Agent": "CCTVSatpam-v12"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12.0) as r:
            resp = json.loads(r.read().decode("utf-8", "ignore"))
            if resp.get("status") is False:
                return False, str(resp.get("reason") or resp)
        return True, "WhatsApp teks terkirim"
    except Exception as e:
        return False, str(e)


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


def siren_stop_markup() -> dict:
    return {
        "inline_keyboard": [
            [{"text": "🛑 MATIKAN SIRINE & LAMPU", "callback_data": "cb:siren_stop"}],
            [
                {"text": "📸 Live Foto", "callback_data": "cb:foto"},
                {"text": "🎧 Dengar Jernih", "callback_data": "cb:dengar"},
                {"text": "🏠 Menu", "callback_data": "cb:menu"},
            ],
        ]
    }


def send_siren_alarm_all(text: str, jpg_bytes: bytes = b"") -> dict:
    """Kirim peringatan darurat sirine aktif ke Telegram (dengan tombol MATIKAN), Discord & WA."""
    res = {"telegram": False, "discord": False, "whatsapp": False}
    img = jpg_bytes or b""

    def _tg():
        if not (cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID):
            return
        kb = siren_stop_markup()
        ok = bool(img) and send_telegram_photo(img, text, reply_markup=kb)
        if not ok:
            ok = send_telegram_text(text, reply_markup=kb)
        res["telegram"] = ok

    def _dc():
        ok, _ = send_discord_message("🚨 ALARM SIRINE DARURAT AKTIF!", text, suspicious=True, jpg_bytes=img)
        res["discord"] = ok

    def _wa():
        ok, _ = send_whatsapp_fonnte(text + "\n\nBalas /sirine off di Telegram atau buka aplikasi untuk mematikan sirine.", jpg_bytes=img)
        res["whatsapp"] = ok

    ts = [
        threading.Thread(target=_tg, daemon=True),
        threading.Thread(target=_dc, daemon=True),
        threading.Thread(target=_wa, daemon=True),
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=18.0)
    return res


def send_patrol_photo_all(jpg_bytes: bytes | None, caption: str) -> dict:
    """Kirim foto + laporan patroli 30 menit ke Telegram, Discord, dan WhatsApp secara paralel."""
    res = {"telegram": False, "discord": False, "whatsapp": False, "details": {}}
    img = jpg_bytes or b""

    def _tg():
        if not (cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID):
            res["details"]["telegram"] = "Telegram belum diisi"
            return
        kb = alert_quick_markup()
        ok = bool(img) and send_telegram_photo(img, caption, reply_markup=kb)
        if not ok:
            ok = send_telegram_text(caption, reply_markup=kb)
        res["telegram"] = ok
        res["details"]["telegram"] = "OK" if ok else "Gagal"

    def _dc():
        ok, msg = send_discord_message("🔄 Patroli Lokasi CCTV", caption, suspicious=False, jpg_bytes=img)
        res["discord"] = ok
        res["details"]["discord"] = msg

    def _wa():
        ok, msg = send_whatsapp_fonnte(caption, jpg_bytes=img)
        res["whatsapp"] = ok
        res["details"]["whatsapp"] = msg

    threads = [
        threading.Thread(target=_tg, daemon=True, name="v12-patrol-tg"),
        threading.Thread(target=_dc, daemon=True, name="v12-patrol-dc"),
        threading.Thread(target=_wa, daemon=True, name="v12-patrol-wa"),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20.0)
    return res


_last_sent = 0.0
_last_sent_by_bucket: dict[str, float] = {}


def send_alert_async(event: dict, jpg_bytes: bytes | None = None):
    global _last_sent
    now = time.time()
    prof = event.get("person_profile") if isinstance(event.get("person_profile"), dict) else {}
    is_sus = bool(event.get("suspicious"))
    is_family = prof.get("identity_status") == "known" and not is_sus
    bucket = "suspicious" if is_sus else ("family" if is_family else "normal")
    min_gap = 15.0 if is_sus else (180.0 if is_family else float(cfg.NOTIFY_COOLDOWN))
    with _lock:
        prev = _last_sent_by_bucket.get(bucket, 0.0)
        if (now - prev) < min_gap:
            return
        _last_sent_by_bucket[bucket] = now
        _last_sent = now
    threading.Thread(target=_dispatch, args=(event, jpg_bytes), daemon=True, name="v11-notify").start()


def _dispatch(event: dict, jpg_bytes: bytes | None):
    from ..video import hud_overlay
    from ..video.detector import detector

    prof = event.get("person_profile") if isinstance(event.get("person_profile"), dict) else {}
    verdict = str(prof.get("danger_verdict") or "").upper()
    if verdict in ("KRITIS", "BERBAHAYA"):
        title = f"🚨 {verdict} ({int(prof.get('threat_score') or 0)}/100): {event.get('label', 'Orang')}"
    elif prof.get("identity_status") == "known":
        title = f"✅ Keluarga ({prof.get('identity_name', 'Dikenal')}): {event.get('label', 'Orang')}"
    else:
        title = f"{'🚨 SIAGA' if event.get('suspicious') else '📌 Deteksi'}: {event.get('label', 'Aktivitas')}"
    dets = detector.latest_detections if (time.time() - detector.latest_detections_ts) < 10.0 else [{"label": event.get("label", "Objek")}]
    text = hud_overlay.build_concise_caption(
        title_prefix=title,
        ts=str(event.get("ts", "")),
        detections=dets,
        profile=prof,
        reasons=event.get("reasons") or [],
        plate=str(event.get("plate_number") or ""),
        fps=detector.fps,
        siaga_on=cfg.INSTANT_ALARM,
    )
    img = jpg_bytes or b""

    if cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
        kb = {
            "inline_keyboard": [
                [{"text": "📺 Live Smooth", "callback_data": "cb:live"}, {"text": "🕵️ Analisa", "callback_data": "cb:analisa"}],
                [
                    {"text": "🚨 Sirine", "callback_data": "cb:siren_on"},
                    {"text": "🛡️ Siaga: ON" if cfg.INSTANT_ALARM else "🛡️ Siaga: OFF", "callback_data": "cb:toggle_alarm"},
                    {"text": "🏠 Menu", "callback_data": "cb:menu"},
                ],
            ]
        }
        if not (img and send_telegram_photo(img, text, reply_markup=kb)):
            send_telegram_text(text, reply_markup=kb)

    if cfg.DISCORD_WEBHOOK_URL:
        send_discord_message(title, text, suspicious=bool(event.get("suspicious")), jpg_bytes=img)

    if cfg.FONNTE_TOKEN and cfg.WA_TARGET:
        send_whatsapp_fonnte(text, jpg_bytes=img)


def send_discord_video(video_path: pathlib.Path, title: str, description: str = "") -> tuple[bool, str]:
    """Kirim video MP4 (misal Sweep 180° otomatis) ke webhook Discord (batas aman 24MB)."""
    url = (cfg.DISCORD_WEBHOOK_URL or "").strip()
    if not (url and video_path and video_path.is_file()):
        return False, "Discord Webhook atau video tidak tersedia"
    try:
        sz = video_path.stat().st_size
        if sz == 0 or sz > 24 * 1024 * 1024:
            return False, f"Ukuran video di luar batas Discord ({round(sz / (1024 * 1024), 1)} MB)"
        embed = {
            "title": title[:250],
            "description": description[:1500],
            "color": 0x0EA5E9,
            "footer": {"text": f"CCTV Satpam · {cfg.CAMERA_ID}"},
        }
        pj = json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False)
        _post_multipart(url, {"payload_json": pj}, "files[0]", video_path.name, video_path.read_bytes(), "video/mp4", timeout=45.0)
        return True, "Video terkirim ke Discord"
    except Exception as e:
        return False, str(e)[:140]


def send_test_all(jpg_bytes: bytes = b"") -> dict:
    msg = "🔔 Tes Notifikasi CCTV Satpam v12.5 berhasil! Telegram, Discord & WhatsApp siap."
    ok_tg = False
    if cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
        ok_tg = (bool(jpg_bytes) and send_telegram_photo(jpg_bytes, msg)) or send_telegram_text(msg)
    ok_dc, _ = send_discord_message("🔔 Tes Notifikasi CCTV Satpam", msg, jpg_bytes=jpg_bytes)
    ok_wa, _ = send_whatsapp_fonnte(msg, jpg_bytes=jpg_bytes)
    return {"telegram": ok_tg, "discord": ok_dc, "whatsapp": ok_wa}
