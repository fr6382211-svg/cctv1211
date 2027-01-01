"""Pengiriman pesan. Semua masuk antrean di database, jadi tidak hilang saat internet atau laptop mati."""
from __future__ import annotations

import json
import pathlib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .core import cfg, in_window, log, mask
from .store import db

MAX_AGE = 24 * 3600
_wake = {c: threading.Event() for c in ("telegram", "discord", "wa")}


def channels() -> list[str]:
    out = []
    if cfg.telegram_token and cfg.telegram_chat:
        out.append("telegram")
    if cfg.discord_webhook:
        out.append("discord")
    if cfg.fonnte_token and cfg.wa_target:
        out.append("wa")
    return out


def send(text: str, file: pathlib.Path | str = "", kind: str = "", level: str = "normal", buttons: list | None = None, only: str = ""):
    """kind: '' (teks), photo, video, document. Saat jam tenang, pesan biasa dilewati."""
    if level == "normal" and kind in ("photo", "video") and not only and in_window(cfg.quiet_start, cfg.quiet_end):
        return
    for ch in channels():
        if only and ch != only:
            continue
        db.x("INSERT INTO outbox(channel,kind,text,file,extra,created,next) VALUES(?,?,?,?,?,?,?)", ch, kind, text, str(file or ""),
             json.dumps({"buttons": buttons or []}), time.time(), time.time())
        _wake[ch].set()


def http(url: str, body=None, headers: dict | None = None, timeout: float = 25) -> bytes:
    if isinstance(body, (dict, list)):
        body, headers = json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, body, {"User-Agent": "satpam", **(headers or {})}), timeout=timeout) as r:
        return r.read()


def multipart(fields: dict, name: str, filename: str, raw: bytes) -> tuple[bytes, dict]:
    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + raw + b"\r\n")
    return b"".join(parts) + f"--{b}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={b}"}


def tg(method: str, timeout: float = 25, file: tuple | None = None, **params) -> dict:
    url = f"https://api.telegram.org/bot{cfg.telegram_token}/{method}"
    params = {k: v for k, v in params.items() if v is not None}
    if file:
        fields = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()}
        body, h = multipart(fields, *file)
        return json.loads(http(url, body, h, timeout=90))
    return json.loads(http(url, params, timeout=timeout))


def keyboard(rows: list | None) -> dict | None:
    def key(t, d):
        if d.startswith("app:"):   # membuka aplikasi di dalam Telegram
            return {"text": t, "web_app": {"url": d[4:]}}
        return {"text": t, "url" if d.startswith("http") else "callback_data": d}
    return {"inline_keyboard": [[key(t, str(d)) for t, d in row] for row in rows]} if rows else None


def _deliver(row: dict):
    text, kind = row["text"], row["kind"]
    late = time.time() - row["created"]
    if late > 180:
        text += f"\n(terlambat {round(late / 60)} menit, dikirim setelah internet pulih)"
    path = pathlib.Path(row["file"]) if row["file"] else None
    raw = path.read_bytes() if path and path.is_file() else b""
    if kind and not raw:
        kind = ""
    if len(raw) > 48_000_000:
        kind, raw, text = "", b"", text + "\n(Video terlalu besar, lihat di aplikasi.)"
    extra = json.loads(row["extra"])
    ch = row["channel"]
    if ch == "telegram":
        base = {"chat_id": cfg.telegram_chat.split(",")[0].strip(), "reply_markup": keyboard(extra.get("buttons"))}
        if kind:
            tg({"photo": "sendPhoto", "video": "sendVideo"}.get(kind, "sendDocument"), file=(kind, path.name, raw), caption=text[:1000], **{k: v for k, v in base.items() if v})
        else:
            tg("sendMessage", text=text[:4000], **base)
    elif ch == "discord":
        if raw and len(raw) < 9_500_000:
            body, h = multipart({"payload_json": json.dumps({"content": text[:1900], "allowed_mentions": {"parse": []}})}, "file", path.name, raw)
            http(cfg.discord_webhook, body, h, timeout=90)
        else:
            http(cfg.discord_webhook, {"content": text[:1900], "allowed_mentions": {"parse": []}})
    elif ch == "wa":
        if kind == "video":
            return  # Fonnte gratis tidak menerima video
        r = json.loads(http("https://api.fonnte.com/send", urllib.parse.urlencode({"target": cfg.wa_target, "message": text[:3000]}).encode(), {"Authorization": cfg.fonnte_token}))
        if not r.get("status"):
            raise ValueError(str(r.get("reason") or "ditolak Fonnte"))


def worker(ch: str, stop: threading.Event):
    while not stop.is_set():
        row = db.one("SELECT * FROM outbox WHERE channel=? AND next<=? ORDER BY id LIMIT 1", ch, time.time())
        if not row:
            _wake[ch].wait(5)
            _wake[ch].clear()
            continue
        if ch not in channels():
            db.x("DELETE FROM outbox WHERE id=?", row["id"])
            continue
        try:
            _deliver(row)
            db.x("DELETE FROM outbox WHERE id=?", row["id"])
            db.set_meta(f"ok_{ch}", str(time.time()))
            db.set_meta(f"err_{ch}", "")
        except Exception as e:
            wait, final = min(900, 10 * 2 ** row["tries"]), False
            err = mask(e)
            if isinstance(e, urllib.error.HTTPError):
                detail = e.read().decode(errors="ignore")
                err = f"HTTP {e.code} {mask(detail)[:120]}"
                if e.code == 429:
                    try:
                        d = json.loads(detail)
                        wait = float(d.get("retry_after") or (d.get("parameters") or {}).get("retry_after") or 30) + 1
                    except (ValueError, TypeError):
                        wait = 30
                else:
                    final = e.code in (400, 403, 404, 413)  # mengulang tidak akan membantu
            elif isinstance(e, (ValueError, KeyError)):
                final = row["tries"] >= 3
            db.set_meta(f"err_{ch}", err)
            if final or time.time() - row["created"] > MAX_AGE:
                log.warning("Pesan %s dibuang: %s", ch, err)
                db.x("DELETE FROM outbox WHERE id=?", row["id"])
            else:
                db.x("UPDATE outbox SET tries=tries+1,next=?,error=? WHERE id=?", time.time() + wait, err, row["id"])
                if row["tries"] == 0:
                    log.warning("Pesan %s ditunda: %s", ch, err)


def status() -> dict:
    return {ch: {"waiting": db.one("SELECT count(*) n FROM outbox WHERE channel=?", ch)["n"],
                 "last_ok": float(db.meta(f"ok_{ch}") or 0), "error": db.meta(f"err_{ch}")} for ch in channels()}
