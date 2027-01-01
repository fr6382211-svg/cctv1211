"""Bot Telegram: remote untuk laptop tanpa keyboard. Semua perintah cukup dengan tombol."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse

from . import ai, alerts, auth, camera, report, tunnel, updater
from .alerts import keyboard, tg
from .core import cfg, log, mask
from .detect import detector
from .record import media_path
from .siren import siren
from .store import db

MODES = {"normal": "🏠 Normal", "siaga": "🛡 Siaga", "privasi": "🙈 Privasi"}
state = {"ok": 0.0, "error": ""}


def menu() -> list:
    return [[("📷 Foto", "photo"), ("🎬 Klip terakhir", "clip:last")],
            [(("• " if cfg.mode == m else "") + t, f"mode:{m}") for m, t in MODES.items()],
            [("⬅️", "ptz:kiri"), ("⬆️", "ptz:atas"), ("⬇️", "ptz:bawah"), ("➡️", "ptz:kanan"), ("🎯", "ptz:home")],
            [("🚨 Sirine", "siren:ask"), ("🔕 Matikan", "siren:off"), ("💡 Lampu", "light:on"), ("🌑 Lampu", "light:off")],
            [("📊 Status", "status"), ("📋 Laporan", "report"), ("🔗 Buka aplikasi", "link")],
            [("⬆️ Perbarui", "update:yes"), ("♻️ Mulai ulang", "restart:ask")]]


def status_text() -> str:
    from .app import status
    s = status()
    ic = lambda ok: "✅" if ok else "❌"
    return "\n".join([
        f"📊 {cfg.camera_name}", f"{ic(s['camera']['online'])} Kamera: {s['camera']['state']}" + (f" ({s['camera']['detail']})" if s['camera']['detail'] else ""),
        f"{ic(s['recorder']['running'])} Rekaman", f"{ic(s['detector']['ready'])} Deteksi orang" + (f": {s['detector']['error']}" if s['detector']['error'] else ""),
        f"Mode: {MODES[cfg.mode]}", f"💾 Sisa disk {s['disk']['free']} GB", f"⏱ Menyala {s['uptime'] // 3600} jam {s['uptime'] % 3600 // 60} menit",
        *(f"⚠️ {p}" for p in s["problems"])])


class Bot:
    def __init__(self):
        self.offset = 0
        self.told: dict = {}

    def allowed(self, chat) -> bool:
        return str(chat) in [c.strip() for c in cfg.telegram_chat.split(",") if c.strip()]

    def say(self, chat, text, rows=None):
        tg("sendMessage", chat_id=chat, text=text[:4000], reply_markup=keyboard(rows))

    def photo(self, chat):
        raw = camera.hub.photo()
        if not raw:
            return self.say(chat, "Gambar belum ada, kamera sedang tidak tersambung.")
        tg("sendPhoto", file=("photo", "cctv.jpg", raw), chat_id=chat, caption=time.strftime("%d/%m/%Y %H:%M:%S"), reply_markup=keyboard([[("🔄 Foto lagi", "photo"), ("☰ Menu", "menu")]]))

    def clip(self, chat, eid):
        ev = next((e for e in db.events(limit=30) if e["clip"]), None) if eid == "last" else db.event(eid)
        p = media_path(ev["clip"]) if ev else None
        if not p:
            return self.say(chat, "Klip belum ada. Klip selesai sekitar 20 detik setelah kejadian berakhir.")
        tg("sendVideo", file=("video", p.name, p.read_bytes()), chat_id=chat, caption=f"{ev['who'] or ev['label']} · {time.strftime('%d/%m %H:%M', time.localtime(ev['start']))}", supports_streaming="true")

    def act(self, chat, data: str, who: str) -> str:
        """Jalankan satu tombol. Hasilnya muncul sebagai teks singkat di Telegram."""
        cmd, _, arg = data.partition(":")
        if cmd == "photo":
            self.photo(chat)
        elif cmd == "clip":
            self.clip(chat, arg)
        elif cmd == "menu":
            self.say(chat, "Pilih perintah:", menu())
        elif cmd == "mode" and arg in MODES:
            cfg.update({"mode": arg})
            db.audit(who, "ganti mode", arg)
            self.say(chat, f"Mode sekarang: {MODES[arg]}", menu())
        elif cmd == "ptz":
            if arg == "home":
                camera.ptz.goto()
            else:
                camera.ptz.move(arg)
            time.sleep(0.8)
            self.photo(chat)
        elif cmd == "siren":
            if arg == "ask":
                self.say(chat, "Nyalakan sirine sekarang?", [[("🚨 Ya, nyalakan", "siren:on"), ("Batal", "menu")]])
            elif arg == "on":
                siren.start(f"Dinyalakan {who} lewat Telegram", who)
            else:
                siren.stop(who)
                return "Sirine dimatikan"
        elif cmd == "light":
            return camera.light(arg == "on")[1]
        elif cmd == "status":
            self.say(chat, status_text(), [[("☰ Menu", "menu")]])
        elif cmd == "report":
            self.say(chat, "Laporan hari ini sedang dibuat...")
            report.send_today()
        elif cmd == "link":
            from .server import base_urls
            code = auth.new_code()
            urls = base_urls()
            self.say(chat, "Tautan masuk sekali pakai, berlaku 10 menit. Jangan diteruskan ke orang lain.\n\n" + "\n\n".join(f"{n}:\n{u}/#kode={code}" for n, u in urls), [[("☰ Menu", "menu")]])
        elif cmd == "update":
            self.say(chat, updater.apply(force=True))
        elif cmd == "restart":
            from . import app
            if arg == "ask":
                self.say(chat, "Mulai ulang yang mana?", [[("Aplikasi CCTV", "restart:app"), ("Laptop", "restart:pc")], [("Batal", "menu")]])
            elif arg == "app":
                db.audit(who, "mulai ulang aplikasi")
                threading.Timer(2, app.shutdown, (10,)).start()
                return "Dimulai ulang, tunggu sekitar 30 detik"
            elif arg == "pc":
                return app.reboot(who)
        return ""

    def voice(self, chat, file_id: str):
        path = tg("getFile", file_id=file_id)["result"]["file_path"]
        raw = alerts.http(f"https://api.telegram.org/file/bot{cfg.telegram_token}/{urllib.parse.quote(path)}", timeout=60)
        ok, msg = camera.hub.play(camera.publish_sound(camera.to_wav(raw)))
        self.say(chat, ("🔊 " if ok else "⚠️ ") + msg)

    def face(self, chat, sizes, name):
        path = tg("getFile", file_id=sizes[-1]["file_id"])["result"]["file_path"]
        raw = alerts.http(f"https://api.telegram.org/file/bot{cfg.telegram_token}/{urllib.parse.quote(path)}", timeout=60)
        self.say(chat, detector.faces.add(name, raw)[1])

    def handle(self, u: dict):
        cb, msg = u.get("callback_query"), u.get("message")
        chat = ((cb or {}).get("message") or msg or {}).get("chat", {}).get("id")
        if chat is None:
            return
        user = (cb or msg).get("from") or {}
        who = f"telegram:{user.get('first_name', '?')}"[:60]
        if not self.allowed(chat):
            # Dijawab paling sering sekali sejam per chat, supaya pemilik tahu sebabnya dan orang lain tidak bisa membanjiri.
            if msg and (msg.get("text") or "").startswith("/") and time.time() - self.told.get(chat, 0) > 3600 and len(self.told) < 50:
                self.told[chat] = time.time()
                log.warning("Perintah Telegram dari chat %s ditolak karena bukan chat yang terdaftar", chat)
                self.say(chat, f"Chat ini belum terdaftar, jadi perintahnya tidak dijalankan.\nID chat ini: {chat}\nKalau ini HP pemilik CCTV, isi di aplikasi: Atur > Notifikasi > ID chat Telegram.")
            return
        try:
            if cb:
                note = ""
                try:
                    note = self.act(chat, cb.get("data", ""), who)
                finally:
                    try:
                        tg("answerCallbackQuery", callback_query_id=cb["id"], text=note[:190] or None)
                    except Exception:
                        pass  # tombol lama: Telegram menolak jawaban setelah beberapa menit
                if note and cb.get("data", "").split(":")[0] in ("light", "restart"):
                    self.say(chat, note)
                return
            voice = msg.get("voice") or msg.get("audio")
            text = (msg.get("text") or "").strip()
            if voice:
                self.voice(chat, voice["file_id"])
            elif msg.get("photo") and (msg.get("caption") or "").lower().startswith("wajah "):
                self.face(chat, msg["photo"], msg["caption"][6:])
            elif text.startswith("/"):
                word = text[1:].split("@")[0].split()[0].lower() if len(text) > 1 else ""
                quick = {"foto": "photo", "klip": "clip:last", "status": "status", "siaga": "mode:siaga", "normal": "mode:normal", "privasi": "mode:privasi",
                         "sirine": "siren:ask", "stop": "siren:off", "link": "link", "laporan": "report", "update": "update:yes", "restart": "restart:ask"}
                self.act(chat, quick.get(word, "menu"), who)
            elif text:
                if ai.ready():
                    self.say(chat, ai.question(text), [[("☰ Menu", "menu")]])
                else:
                    self.act(chat, "menu", who)
        except Exception as e:
            log.warning("Perintah Telegram gagal: %s", e)
            try:
                self.say(chat, f"⚠️ {mask(e)[:200]}")
            except Exception:
                pass

    def loop(self, stop: threading.Event):
        token = ""
        while not stop.is_set():
            if not cfg.telegram_token:
                stop.wait(5)
                continue
            try:
                if token != cfg.telegram_token:
                    tg("deleteWebhook")  # webhook yang tertinggal membuat Telegram tidak pernah memberi perintah ke sini
                    tg("setMyCommands", commands=[{"command": c, "description": d} for c, d in (("menu", "Semua tombol"), ("foto", "Foto sekarang"), ("status", "Keadaan CCTV"), ("siaga", "Mode siaga"), ("normal", "Mode normal"), ("stop", "Matikan sirine"), ("link", "Buka aplikasi"))])
                    token, self.offset = cfg.telegram_token, 0
                body = {"offset": self.offset, "timeout": 30, "limit": 20, "allowed_updates": ["message", "callback_query"]}
                r = json.loads(alerts.http(f"https://api.telegram.org/bot{cfg.telegram_token}/getUpdates", body, timeout=45))
                state.update(ok=time.time(), error="")
                for u in r["result"]:
                    self.offset = u["update_id"] + 1
                    at = (u.get("message") or {}).get("date") or 0
                    if at and time.time() - at > 300:
                        continue  # perintah yang menumpuk saat laptop mati tidak dijalankan belakangan
                    threading.Thread(target=self.handle, args=(u,), daemon=True).start()
                    time.sleep(0.1)
            except Exception as e:
                text = {"409": "Bot ini juga sedang dipakai program lain, jadi perintah bisa tidak terjawab", "401": "Token bot Telegram salah"}.get(str(getattr(e, "code", "")), mask(e)[:160])
                if text != state["error"]:
                    log.warning("Bot Telegram: %s", text)
                state["error"] = text
                stop.wait(30 if "Token" in text else 6)


bot = Bot()
