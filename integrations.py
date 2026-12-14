"""Hub Integrasi Pihak Ketiga (tanpa dependensi eksternal):
Telegram Bot, Discord Webhook (dengan foto & embed), ntfy.sh Push, WhatsApp (Fonnte),
serta Custom Webhook (Home Assistant, n8n, IFTTT, Zapier)."""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import config as C


def _post_multipart(url: str, fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes, mime: str = "image/jpeg", headers: dict | None = None, timeout: float = 18.0):
    b = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    if file_bytes:
        parts.append(
            f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'.encode("utf-8") + file_bytes + b"\r\n"
        )
    parts.append(f"--{b}--\r\n".encode("utf-8"))
    hdrs = {"Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "CCTVSatpam/4.0"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=b"".join(parts), headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "ignore")


def send_telegram(caption: str, jpg_bytes: bytes = b"") -> tuple[bool, str]:
    if not (C.TG_TOKEN and C.TG_CHAT):
        return False, "Token/Chat ID Telegram belum diisi."
    try:
        if jpg_bytes:
            _post_multipart(
                f"https://api.telegram.org/bot{C.TG_TOKEN}/sendPhoto",
                {"chat_id": C.TG_CHAT, "caption": caption[:1000]},
                "photo", "cctv.jpg", jpg_bytes,
            )
        else:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{C.TG_TOKEN}/sendMessage",
                data=json.dumps({"chat_id": C.TG_CHAT, "text": caption[:3500]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=15).read()
        return True, "Telegram terkirim."
    except Exception as e:
        return False, f"Telegram gagal: {e}"


def send_discord(title: str, description: str, suspicious: bool = False, jpg_bytes: bytes = b"") -> tuple[bool, str]:
    url = C.DISCORD_WEBHOOK_URL
    if not url:
        return False, "Discord Webhook URL belum diisi."
    try:
        embed = {
            "title": title[:250],
            "description": description[:1800],
            "color": 0xEF4444 if suspicious else 0x3B82F6,
            "footer": {"text": f"CCTV Satpam · {C.CAMERA_ID}"},
        }
        if jpg_bytes:
            embed["image"] = {"url": "attachment://cctv.jpg"}
            payload_json = json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False)
            _post_multipart(url, {"payload_json": payload_json}, "files[0]", "cctv.jpg", jpg_bytes)
        else:
            req = urllib.request.Request(
                url,
                data=json.dumps({"username": "CCTV Satpam", "embeds": [embed]}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam/4.0"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=15).read()
        return True, "Discord Webhook terkirim."
    except Exception as e:
        return False, f"Discord gagal: {e}"


def send_ntfy(title: str, message: str, suspicious: bool = False) -> tuple[bool, str]:
    topic = C.NTFY_TOPIC
    if not topic:
        return False, "Topik ntfy.sh belum diisi."
    try:
        server = (C.NTFY_SERVER or "https://ntfy.sh").rstrip("/")
        url = f"{server}/{urllib.parse.quote(topic, safe='')}"
        hdrs = {
            "Title": title.encode("ascii", "ignore").decode("ascii") or "CCTV Satpam",
            "Priority": "urgent" if suspicious else "default",
            "Tags": "rotating_light,camera" if suspicious else "camera",
            "User-Agent": "CCTVSatpam/4.0",
        }
        req = urllib.request.Request(url, data=message.encode("utf-8"), headers=hdrs, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
        return True, f"ntfy terkirim ke topik '{topic}'."
    except Exception as e:
        return False, f"ntfy gagal: {e}"


def send_whatsapp_fonnte(message: str) -> tuple[bool, str]:
    if not (C.FONNTE_TOKEN and C.WA_TARGET):
        return False, "Token Fonnte atau nomor WhatsApp tujuan belum diisi."
    try:
        data = urllib.parse.urlencode({"target": C.WA_TARGET, "message": message[:2500]}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.fonnte.com/send",
            data=data,
            headers={"Authorization": C.FONNTE_TOKEN, "User-Agent": "CCTVSatpam/4.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=18) as r:
            body = json.loads(r.read().decode("utf-8", "ignore"))
            if body.get("status") is False:
                return False, f"Fonnte menolak: {body.get('reason') or body}"
        return True, f"WhatsApp terkirim ke {C.WA_TARGET}."
    except Exception as e:
        return False, f"WhatsApp Fonnte gagal: {e}"


def send_custom_webhook(event_payload: dict) -> tuple[bool, str]:
    url = C.CUSTOM_WEBHOOK_URL
    if not url:
        return False, "URL Custom Webhook belum diisi."
    try:
        raw = json.dumps(event_payload, ensure_ascii=False).encode("utf-8")
        hdrs = {"Content-Type": "application/json", "User-Agent": "CCTVSatpam/4.0"}
        if C.WEBHOOK_SECRET:
            sig = hmac.new(C.WEBHOOK_SECRET.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            hdrs["X-CCTV-Signature"] = f"sha256={sig}"
        req = urllib.request.Request(url, data=raw, headers=hdrs, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
        return True, "Custom Webhook terkirim."
    except Exception as e:
        return False, f"Webhook gagal: {e}"


def dispatch_alert(title: str, message: str, event_payload: dict, suspicious: bool = False, jpg_bytes: bytes = b""):
    """Kirim peringatan ke seluruh kanal pihak ketiga yang aktif."""
    if C.TG_TOKEN and C.TG_CHAT:
        ok, err = send_telegram(f"{title}\n{message}", jpg_bytes)
        if not ok:
            print(f"[integrasi] {err}", flush=True)
    if C.DISCORD_WEBHOOK_URL:
        ok, err = send_discord(title, message, suspicious=suspicious, jpg_bytes=jpg_bytes)
        if not ok:
            print(f"[integrasi] {err}", flush=True)
    if C.NTFY_TOPIC:
        ok, err = send_ntfy(title, message, suspicious=suspicious)
        if not ok:
            print(f"[integrasi] {err}", flush=True)
    if C.FONNTE_TOKEN and C.WA_TARGET and suspicious:
        # Hemat kuota WA: hanya kirim WhatsApp untuk kejadian mencurigakan
        ok, err = send_whatsapp_fonnte(f"{title}\n{message}")
        if not ok:
            print(f"[integrasi] {err}", flush=True)
    if C.CUSTOM_WEBHOOK_URL:
        ok, err = send_custom_webhook(event_payload)
        if not ok:
            print(f"[integrasi] {err}", flush=True)


def integration_summary() -> dict:
    return {
        "telegram": {"enabled": bool(C.TG_TOKEN and C.TG_CHAT), "chat_id": C.TG_CHAT, "has_token": bool(C.TG_TOKEN)},
        "discord": {"enabled": bool(C.DISCORD_WEBHOOK_URL), "webhook_url": C.DISCORD_WEBHOOK_URL},
        "ntfy": {"enabled": bool(C.NTFY_TOPIC), "topic": C.NTFY_TOPIC, "server": C.NTFY_SERVER},
        "whatsapp": {"enabled": bool(C.FONNTE_TOKEN and C.WA_TARGET), "target": C.WA_TARGET, "has_token": bool(C.FONNTE_TOKEN)},
        "webhook": {"enabled": bool(C.CUSTOM_WEBHOOK_URL), "url": C.CUSTOM_WEBHOOK_URL, "has_secret": bool(C.WEBHOOK_SECRET)},
    }


def test_channel(channel: str, jpg_bytes: bytes = b"") -> tuple[bool, str]:
    ch = (channel or "").strip().lower()
    now_s = time.strftime("%d-%m-%Y %H:%M:%S")
    title = "Tes Integrasi CCTV Satpam"
    msg = f"Koneksi kanal {ch.upper()} berhasil pada {now_s} (Kamera: {C.CAMERA_ID})."
    payload = {
        "event": "test",
        "camera_id": C.CAMERA_ID,
        "suspicious": False,
        "label": "Tes",
        "message": msg,
        "timestamp": now_s,
    }
    if ch == "telegram":
        return send_telegram(f"{title}\n{msg}", jpg_bytes)
    if ch == "discord":
        return send_discord(title, msg, suspicious=False, jpg_bytes=jpg_bytes)
    if ch == "ntfy":
        return send_ntfy(title, msg, suspicious=False)
    if ch == "whatsapp":
        return send_whatsapp_fonnte(f"{title}\n{msg}")
    if ch == "webhook":
        return send_custom_webhook(payload)
    return False, f"Kanal '{ch}' tidak dikenal."
