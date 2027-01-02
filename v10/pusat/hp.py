"""Pintu khusus aplikasi Android: membuktikan laptop yang benar, kabar bahaya untuk alarm di HP, dan laporan aktivitas dari HP."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import pathlib
import re
import threading
import time
import urllib.parse
from http.client import HTTPException as BadReply

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import VERSION, aktivitas, alerts, auth, tunnel, vault
from .core import DATA, atomic_write, cfg, log, mask
from .siren import siren
from .store import db

KEEP = 7 * 86400
_guard: dict[str, float] = {}      # HP yang sedang menunggu kabar, untuk tahu siapa yang akan berbunyi bila laptop mati


def guards() -> int:
    return sum(time.time() - t < 900 for t in list(_guard.values()))


def kit_taken() -> bool:
    return bool(db.meta("bekal_diambil") or db.one("SELECT 1 FROM audit WHERE action='siapkan kamera tanpa laptop' LIMIT 1"))


UI = ("index.html", "app.js", "style.css", "icon.svg", "huruf.ttf", "judul.ttf")
UI_APP = 2               # kode aplikasi terendah yang mengerti tampilan ini; naikkan bila app.js memakai kemampuan HP yang baru
_loading = threading.Lock()


def paper() -> dict:
    """Keterangan aplikasi Android yang cocok dengan versi ini: {code, name, bytes, sha256, commit}."""
    from .server import WEB
    try:
        return json.loads((WEB / "aplikasi.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def apk_file() -> pathlib.Path | None:
    """File pemasangnya puluhan MB, jadi tidak ikut di tiap pembaruan: diambil sekali dari GitHub dan dicocokkan sidiknya."""
    a = paper()
    if not a.get("sha256"):
        return None
    p = DATA / f"aplikasi-{a['sha256'][:16]}.apk"
    if p.is_file() and p.stat().st_size == a["bytes"]:
        return p
    if not _loading.acquire(blocking=False):
        return None
    try:
        raw = alerts.http(f"https://api.github.com/repos/{cfg.update_repo}/contents/CCTV-Satpam.apk?ref={a['commit']}", headers={"Accept": "application/vnd.github.raw+json"}, timeout=180)
        if hashlib.sha256(raw).hexdigest() != a["sha256"]:
            raise OSError("file aplikasi rusak")
        atomic_write(p, raw)
        for old in DATA.glob("aplikasi-*.apk"):
            if old != p:
                old.unlink(missing_ok=True)
        return p
    except (OSError, BadReply) as e:
        log.warning("Aplikasi Android belum bisa diambil: %s", mask(e))
        return None
    finally:
        _loading.release()


def apk() -> dict:
    """Aplikasi Android yang siap dikirim: {code, name}. Kosong bila filenya belum ada di laptop."""
    a = paper()
    return {"code": a["code"], "name": a["name"]} if a.get("sha256") and (DATA / f"aplikasi-{a['sha256'][:16]}.apk").is_file() else {}


def send_apk(chat: str = "", tg=None) -> bool:
    """Kirim file pemasang ke chat Telegram."""
    a, p = paper(), apk_file()
    chat = chat or cfg.telegram_chat.split(",")[0].strip()
    if not p or not chat:
        return False
    text = (f"📲 Aplikasi CCTV untuk Android, versi {a['name']} ({a['bytes'] / 1e6:.0f} MB)\n1. Ketuk file ini, lalu Pasang. Aplikasi lama tidak perlu dihapus. Bila Android bertanya, izinkan pemasangan dari Telegram.\n"
            "2. Buka aplikasinya. Di Wi-Fi rumah, laptop CCTV dicari sendiri.\n3. Dari luar rumah, ketik /link di sini lalu bagikan pesannya ke aplikasi CCTV Satpam.")
    (tg or alerts.tg)("sendDocument", file=("document", f"CCTV-Satpam-{a['name']}.apk", p.read_bytes()), chat_id=chat, caption=alerts.rich(text), parse_mode="HTML")
    return True


def offer_apk():
    """Sekali untuk tiap versi aplikasi, dikirim sendiri ke pemilik."""
    a = paper()
    if a and db.meta("apk_terkirim") != str(a["code"]) and send_apk():
        db.set_meta("apk_terkirim", str(a["code"]))
        log.info("Aplikasi Android versi %s dikirim ke Telegram", a["name"])


_offer = {"next": 0.0, "n": 0}


def offer_soon():
    """Di jalur sendiri, karena mengirim puluhan MB tidak boleh menahan perintah bot. Yang gagal dicoba lagi 10 menit kemudian,
    lalu makin jarang sampai tiap 6 jam: satu kali kirim menghabiskan puluhan MB."""
    if time.time() < _offer["next"] or db.meta("apk_terkirim") == str(paper().get("code")):
        return
    _offer["next"] = time.time() + min(6 * 3600, 600 * 2 ** _offer["n"])
    _offer["n"] += 1

    def go():
        try:
            offer_apk()
        except (OSError, BadReply, ValueError, KeyError) as e:
            log.warning("Aplikasi Android belum terkirim: %s", mask(e)[:120])
            if getattr(e, "code", 0) in (400, 403):
                db.set_meta("apk_terkirim", str(paper().get("code")))
    threading.Thread(target=go, daemon=True, name="aplikasi").start()


def drive_link() -> str:
    """Folder rekaman di Google Drive, bisa dibuka dari HP walau laptop mati."""
    if cfg.gdrive_folder_id:
        return "https://drive.google.com/drive/folders/" + cfg.gdrive_folder_id
    return "https://drive.google.com/drive/search?q=" + urllib.parse.quote(cfg.gdrive_folder) if vault.on() else ""


def news(since: float, seen: set) -> dict:
    """Kejadian penting setengah jam terakhir yang belum pernah dikabarkan ke HP itu. Tingkatnya ikut di kunci, karena waspada bisa naik jadi bahaya."""
    now = time.time()
    rows = db.q("SELECT id,start,kind,level,label,who,photo FROM events WHERE start>? AND level!='normal' ORDER BY start DESC LIMIT 40", max(since, now - 1800))
    items = [{"id": e["id"], "key": f"{e['id']}:{e['level'][0]}", "start": e["start"], "kind": e["kind"], "level": e["level"], "title": e["who"] or e["label"], "photo": bool(e["photo"])} for e in rows]
    return {"now": now, "siren": siren.active, "mode": cfg.mode, "items": [e for e in items if e["key"] not in seen][:10][::-1]}


def mount(a: FastAPI):
    from .server import WEB, admin, base_urls, body, text, token_of, via_tunnel, viewer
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

    @a.get("/api/app/ui")
    def ui(s=V):
        """Tampilan versi ini, supaya perubahan kecil sampai ke aplikasi tanpa memasang ulang."""
        return {"version": VERSION, "app": UI_APP, "files": {n: hashlib.sha256((WEB / n).read_bytes()).hexdigest() for n in UI}}

    @a.post("/api/app/bekal")
    def kit(r: Request, s=Depends(admin)):
        """Untuk membuka kamera langsung dari HP saat laptop mati. Berisi password kamera dan token bot, jadi hanya untuk admin dan hanya lewat https."""
        if not (via_tunnel(r) or r.url.scheme == "https"):
            raise HTTPException(403, "Hanya bisa lewat link luar rumah yang terkunci (https)")
        if not cfg.rtsp_url:
            raise HTTPException(409, "Kamera belum diatur di laptop")
        db.set_meta("bekal_diambil", str(time.time()))
        db.audit(s["name"], "siapkan kamera tanpa laptop", s["device"][:80])
        return {"rtsp": cfg.rtsp_url, "telegram_token": cfg.telegram_token, "telegram_chat": cfg.telegram_chat.split(",")[0].strip()}

    @a.get("/api/app/info")
    def info(r: Request, s=V):
        urls = [u for _, u in base_urls()]
        old = "CCTVSatpamApp/1." in r.headers.get("user-agent", "")      # aplikasi 1.x tidak kuat mengunduh file sebesar ini, jadi diperbarui lewat Telegram
        return {"version": VERSION, "apk": {} if old else apk(), "role": s["role"], "name": s["name"], "camera": cfg.camera_name, "drive": drive_link() if s["role"] == "admin" else "",
                "urls": urls if s["role"] == "admin" else [u for u in urls if u != tunnel.link()]}

    @a.get("/api/app/feed")
    async def feed(r: Request, since: float = 0, seen: str = "", siren_was: int = 0, wait: int = 0, s=V):
        """Ditahan sampai ada kejadian penting atau sirine berubah, supaya HP tidak perlu bertanya terus."""
        since, known = since or time.time(), set(seen[:4000].split(","))
        _guard[hashlib.sha256(token_of(r)[0].encode()).hexdigest()] = time.time()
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
