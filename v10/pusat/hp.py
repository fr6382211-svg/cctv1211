"""Pintu khusus aplikasi Android: membuktikan laptop yang benar, kabar bahaya untuk alarm di HP, dan laporan aktivitas dari HP."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import VERSION, aktivitas, auth, tunnel
from .core import cfg, log
from .siren import siren
from .store import db

KEEP = 7 * 86400


def apk() -> dict:
    """Aplikasi Android yang ikut di versi ini: {code, name}. Kosong bila belum ada."""
    from .server import WEB
    try:
        d = json.loads((WEB / "aplikasi.json").read_text(encoding="utf-8"))
        return d if (WEB / "aplikasi.apk").is_file() else {}
    except (OSError, ValueError):
        return {}


def send_apk(chat: str = "", tg=None) -> bool:
    """Kirim file pemasang ke chat Telegram."""
    from . import alerts
    from .server import WEB
    a = apk()
    chat = chat or cfg.telegram_chat.split(",")[0].strip()
    if not a or not chat:
        return False
    text = (f"📲 Aplikasi CCTV untuk Android, versi {a['name']}\n1. Ketuk file ini, lalu Pasang. Bila Android bertanya, izinkan pemasangan dari Telegram.\n"
            "2. Buka aplikasinya. Di Wi-Fi rumah, laptop CCTV dicari sendiri.\n3. Dari luar rumah, ketik /link di sini lalu bagikan pesannya ke aplikasi CCTV Satpam.")
    (tg or alerts.tg)("sendDocument", file=("document", f"CCTV-Satpam-{a['name']}.apk", (WEB / "aplikasi.apk").read_bytes()), chat_id=chat, caption=alerts.rich(text), parse_mode="HTML")
    return True


def offer_apk():
    """Sekali untuk tiap versi aplikasi, dikirim sendiri ke pemilik."""
    a = apk()
    if a and db.meta("apk_terkirim") != str(a["code"]) and send_apk():
        db.set_meta("apk_terkirim", str(a["code"]))
        log.info("Aplikasi Android versi %s dikirim ke Telegram", a["name"])


def news(since: float, seen: set) -> dict:
    """Kejadian penting setengah jam terakhir yang belum pernah dikabarkan ke HP itu. Tingkatnya ikut di kunci, karena waspada bisa naik jadi bahaya."""
    now = time.time()
    rows = db.q("SELECT id,start,level,label,who,photo FROM events WHERE start>? AND level!='normal' ORDER BY start DESC LIMIT 40", max(since, now - 1800))
    items = [{"id": e["id"], "key": f"{e['id']}:{e['level'][0]}", "start": e["start"], "level": e["level"], "title": e["who"] or e["label"], "photo": bool(e["photo"])} for e in rows]
    return {"now": now, "siren": siren.active, "mode": cfg.mode, "items": [e for e in items if e["key"] not in seen][:10][::-1]}


def mount(a: FastAPI):
    from .server import base_urls, body, text, token_of, viewer
    V = Depends(viewer)

    @a.get("/api/app/hello")
    def hello(id: str = "", n: str = ""):
        """Laptop membuktikan dirinya kenal sesi HP ini tanpa HP mengirim kuncinya. Alamat IP yang sama di Wi-Fi lain,
        atau link lama yang sudah jadi milik orang lain, tidak akan bisa menjawab."""
        proof = ""
        if re.fullmatch(r"[0-9a-f]{16}", id) and re.fullmatch(r"[0-9a-f]{32}", n):
            s = db.one("SELECT hash FROM sessions WHERE substr(hash,1,16)=? AND expires>?", id, time.time())
            proof = hmac.new(s["hash"].encode(), n.encode(), hashlib.sha256).hexdigest() if s else ""
        return {"app": "cctv-satpam", "version": VERSION, "proof": proof}

    @a.get("/api/app/info")
    def info(s=V):
        urls = [u for _, u in base_urls()]
        return {"version": VERSION, "apk": apk(), "role": s["role"], "name": s["name"], "camera": cfg.camera_name,
                "urls": urls if s["role"] == "admin" else [u for u in urls if u != tunnel.link()]}

    @a.get("/api/app/feed")
    async def feed(r: Request, since: float = 0, seen: str = "", siren_was: int = 0, wait: int = 0, s=V):
        """Ditahan sampai ada kejadian penting atau sirine berubah, supaya HP tidak perlu bertanya terus."""
        since, known = since or time.time(), set(seen[:4000].split(","))
        tok, end = token_of(r)[0], time.time() + min(50, max(0, wait))
        while True:
            d = await run_in_threadpool(news, since, known)
            if d["items"] or d["siren"] != bool(siren_was) or time.time() >= end:
                return d
            await asyncio.sleep(1)
            if await r.is_disconnected() or not await run_in_threadpool(auth.session, tok):
                raise HTTPException(401, "Silakan masuk dulu")

    @a.post("/api/activity")
    async def activity(r: Request, s=V):
        """Yang dilakukan pengguna di HP tanpa lewat perintah ke server. HP menyimpan dulu bila sedang tidak tersambung."""
        d = await body(r)
        rows = d.get("items") if isinstance(d.get("items"), list) else [d]
        how, n = token_of(r)[1], 0
        via = "Telegram" if s["device"].startswith("Telegram") else aktivitas.via_of(r.headers.get("user-agent", ""), how)
        for x in rows[:100]:
            title = aktivitas.TOLD.get(x.get("what")) if isinstance(x, dict) and isinstance(x.get("what"), str) else None
            if not title:
                continue
            at = x.get("at")
            now = time.time()
            at = float(at) if isinstance(at, (int, float)) and now - KEEP < at <= now else now
            given = text(x, "value", 200)
            if at < now - 120:
                title += time.strftime(" (%d/%m, dikirim setelah tersambung)", time.localtime(at))
            aktivitas.add(s["name"], via, title, given, text(x, "result", 300), at=at)
            n += 1
        return {"ok": True, "n": n}
