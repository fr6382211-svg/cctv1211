"""Pengiriman pesan. Semua masuk antrean di database, jadi tidak hilang saat internet atau laptop mati."""
from __future__ import annotations

import html
from http.client import HTTPException
import json
import pathlib
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .core import cfg, in_window, log, mask
from .store import db

MAX_AGE = 24 * 3600
_done: set[tuple] = set()      # sudah terkirim tetapi belum bisa dihapus dari antrean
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


def send(text: str, file: pathlib.Path | str = "", kind: str = "", level: str = "normal", buttons: list | None = None, only: str = "", card: dict | None = None):
    """kind: '' (teks), photo, video, document. Saat jam tenang, pesan biasa dilewati."""
    if level == "normal" and kind in ("photo", "video") and not only and in_window(cfg.quiet_start, cfg.quiet_end):
        return
    for ch in channels():
        if only and ch != only:
            continue
        row = {"channel": ch, "kind": kind, "text": text, "file": str(file or ""), "created": time.time(),
               "extra": json.dumps({"buttons": buttons or [], "level": level, "card": card}, ensure_ascii=False)}
        try:
            db.x("INSERT INTO outbox(channel,kind,text,file,extra,created,next) VALUES(?,?,?,?,?,?,?)", ch, kind, text, row["file"], row["extra"], row["created"], row["created"])
        except sqlite3.Error as e:      # disk penuh atau catatan rusak: kabarnya tetap dikirim, langsung
            log.error("Antrean pesan tidak bisa ditulis (%s), dikirim langsung", e)
            threading.Thread(target=_direct, args=(row,), daemon=True).start()
            continue
        _wake[ch].set()


def _direct(row: dict):
    for wait in (5, 30, 0):
        try:
            return _deliver(row)
        except Exception as e:
            log.warning("Pesan langsung %s gagal: %s", row["channel"], mask(e)[:160])
            time.sleep(wait)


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
        return json.loads(http(url, body, h, timeout=max(90, len(body) / 40_000)))      # batasnya untuk seluruh kiriman, jadi ikut besar filenya
    return json.loads(http(url, params, timeout=timeout))


def keyboard(rows: list | None) -> dict | None:
    def key(t, d):
        if d.startswith("app:"):   # membuka aplikasi di dalam Telegram
            return {"text": t, "web_app": {"url": d[4:]}}
        return {"text": t, "url" if d.startswith("http") else "callback_data": d}
    return {"inline_keyboard": [[key(t, str(d)) for t, d in row] for row in rows]} if rows else None


COLORS = {"normal": 0x6CA0FF, "waspada": 0xF2A93B, "bahaya": 0xE5484D, "laporan": 0x4CB782}
LEVEL_TEXT = {"waspada": "Waspada", "bahaya": "Bahaya"}


def rich(text: str) -> str:
    """Judul tebal untuk Telegram: baris pertama. Sisanya apa adanya, dengan tanda HTML dimatikan."""
    head, sep, rest = text.partition("\n")
    return f"<b>{html.escape(head, False)}</b>{sep}{html.escape(rest, False)}" if head.strip() else html.escape(text, False)


def embed(text: str, extra: dict, created: float, photo: str = "") -> dict:
    """Pesan Discord berwarna sesuai tingkat bahaya, dengan rincian yang dipilah."""
    level, c = extra.get("level") or "normal", extra.get("card") or {}
    late = next((x for x in text.split("\n") if x.startswith("(terlambat ")), "")
    if c:
        title, body = c["title"], "\n".join(x for x in (c.get("note") or "", late) if x)
    else:
        title, _, body = text.partition("\n")
    out = {"title": title[:250] or "CCTV", "color": COLORS.get(level, COLORS["normal"]), "footer": {"text": " · ".join(x for x in (cfg.camera_name, LEVEL_TEXT.get(level, "")) if x)[:200]},
           "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(c.get("at") or created))}
    if body.strip():
        out["description"] = body.strip()[:3900]
    if c.get("rows"):
        out["fields"] = [{"name": k[:250], "value": v[:1000], "inline": len(v) < 30} for k, v in c["rows"][:12]]
    if photo:
        out["image"] = {"url": f"attachment://{photo}"}
    return out


def _deliver(row: dict, plain: bool = False):
    """plain: hanya teks, tanpa foto, tombol, dan huruf tebal. Dipakai bila bentuk lengkapnya ditolak."""
    text, kind = row["text"], "" if plain else row["kind"]
    late = time.time() - row["created"]
    if late > 180:
        text += f"\n(terlambat {round(late / 60)} menit, dikirim setelah internet pulih)"
    path = pathlib.Path(row["file"]) if row["file"] and not plain else None
    raw = path.read_bytes() if path and path.is_file() else b""
    if kind and not raw:
        kind = ""
    if len(raw) > 48_000_000:
        kind, raw, text = "", b"", text + "\n(Video terlalu besar, lihat di aplikasi.)"
    extra = json.loads(row["extra"])
    ch = row["channel"]
    if plain and ch == "telegram":
        tg("sendMessage", chat_id=cfg.telegram_chat.split(",")[0].strip(), text=text[:4000])
    elif plain and ch == "discord":
        http(cfg.discord_webhook, {"content": text[:1900], "allowed_mentions": {"parse": []}})
    elif ch == "telegram":
        base = {"chat_id": cfg.telegram_chat.split(",")[0].strip(), "reply_markup": keyboard(extra.get("buttons"))}
        if kind:
            tg({"photo": "sendPhoto", "video": "sendVideo"}.get(kind, "sendDocument"), file=(kind, path.name, raw), caption=rich(text[:1000]), parse_mode="HTML", **{k: v for k, v in base.items() if v})
        else:
            tg("sendMessage", text=rich(text[:4000]), parse_mode="HTML", **base)
    elif ch == "discord":
        small = raw and len(raw) < 9_500_000
        msg = {"embeds": [embed(text, extra, row["created"], path.name if small and kind == "photo" else "")], "allowed_mentions": {"parse": []}}
        if small:
            body, h = multipart({"payload_json": json.dumps(msg)}, "files[0]", path.name, raw)
            http(cfg.discord_webhook, body, h, timeout=90)
        else:
            http(cfg.discord_webhook, msg)
    elif ch == "wa":
        if kind == "video":
            return  # Fonnte gratis tidak menerima video
        r = json.loads(http("https://api.fonnte.com/send", urllib.parse.urlencode({"target": cfg.wa_target, "message": text[:3000]}).encode(), {"Authorization": cfg.fonnte_token}))
        if not r.get("status"):
            raise ValueError(str(r.get("reason") or "ditolak Fonnte"))


def _cut_off(err: str) -> bool:
    """Nomor WhatsApp terputus dari Fonnte: semua kiriman ditolak sampai orang menyambungkannya lagi."""
    return "disconnected device" in err.lower()


def _wa_down(row: dict, err: str):
    """Cukup diberi tahu sekali seminggu. Pesannya sendiri sudah sampai lewat Telegram dan Discord."""
    db.x("DELETE FROM outbox WHERE id=?", row["id"])
    db.set_meta("err_wa", "nomor WhatsApp terputus dari Fonnte, sambungkan lagi di fonnte.com")
    db.set_meta("wa_putus", str(time.time()))
    if time.time() - float(db.meta("ingat_wa") or 0) > 7 * 86400:
        db.set_meta("ingat_wa", str(time.time()))
        log.warning("WhatsApp: %s", err)
        send("📵 Nomor WhatsApp terputus dari Fonnte, jadi notifikasi WhatsApp berhenti. Telegram tetap jalan.\nBuka fonnte.com, masuk, pilih Device lalu Connect, dan pindai kode QR dari WhatsApp di HP.", only="telegram" if "telegram" in channels() else "discord")


def _sent(row: dict, ch: str):
    key = (row["id"], row["created"], ch)
    _done.add(key)
    db.x("DELETE FROM outbox WHERE id=?", row["id"])
    _done.discard(key)
    db.set_meta(f"ok_{ch}", str(time.time()))
    db.set_meta(f"err_{ch}", "")


def _plain(row: dict, err: str) -> bool:
    """Foto atau tombol yang ditolak tidak boleh ikut menghilangkan kabarnya."""
    try:
        _deliver(row, True)
    except Exception:
        return False
    log.warning("Pesan %s dikirim sebagai teks saja: %s", row["channel"], err)
    _sent(row, row["channel"])
    return True


def worker(ch: str, stop: threading.Event):
    while not stop.is_set():
        for i, at, c in [x for x in _done if x[2] == ch]:      # disk penuh: hapus dulu yang sudah terkirim, supaya tidak terkirim dua kali
            db.x("DELETE FROM outbox WHERE id=? AND created=?", i, at)
            _done.discard((i, at, c))
        row = db.one("SELECT * FROM outbox WHERE channel=? AND next<=? ORDER BY id LIMIT 1", ch, time.time())
        if not row:
            _wake[ch].wait(5)
            _wake[ch].clear()
            continue
        if ch not in channels():
            db.x("DELETE FROM outbox WHERE id=?", row["id"])
            continue
        if ch == "wa" and time.time() - float(db.meta("wa_putus") or 0) < 1800:      # dicoba lagi tiap setengah jam
            db.x("DELETE FROM outbox WHERE id=?", row["id"])
            continue
        try:
            _deliver(row)
            _sent(row, ch)
        except sqlite3.Error:
            raise
        except Exception as e:
            wait, final = min(900, 10 * 2 ** row["tries"]), False
            err = mask(e)
            if isinstance(e, urllib.error.HTTPError):
                try:
                    detail = e.read().decode(errors="ignore")
                except (OSError, HTTPException):
                    detail = ""
                err = f"HTTP {e.code} {mask(detail)[:120]}"
                if e.code == 429:
                    try:
                        d = json.loads(detail)
                        wait = float(d.get("retry_after") or (d.get("parameters") or {}).get("retry_after") or 30) + 1
                    except (ValueError, TypeError):
                        wait = 30
                else:
                    final = e.code in (400, 403, 404, 413)  # mengulang tidak akan membantu
                    if e.code in (400, 413) and _plain(row, err):
                        continue
            elif ch == "wa" and _cut_off(err):
                _wa_down(row, err)
                continue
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
