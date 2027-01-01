"""Bot Telegram: remote untuk laptop tanpa keyboard. Semua perintah cukup dengan tombol."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse

from . import ai, alerts, auth, camera, core, report, tunnel, updater
from .alerts import keyboard, tg
from .core import cfg, log, mask
from .detect import detector
from .record import Shot, media_path
from .siren import siren
from .store import db

MODES = {"normal": "🏠 Normal", "siaga": "🛡 Siaga", "privasi": "🙈 Privasi"}
state = {"ok": 0.0, "error": ""}


def menu() -> list:
    return [[("📺 Live video", "live"), ("📷 Foto", "photo")],
            [("🕵️ Analisa", "analyze"), ("🎞 Video 6 dtk", "video"), ("🎧 Dengar", "listen:10")],
            [("🎬 Klip terakhir", "clip:last"), ("🗂 Kejadian", "events")],
            [(("• " if cfg.mode == m else "") + t, f"mode:{m}") for m, t in MODES.items()],
            [("⬅️", "ptz:kiri"), ("⬆️", "ptz:atas"), ("⬇️", "ptz:bawah"), ("➡️", "ptz:kanan"), ("🎯", "ptz:home")],
            [("📍 Posisi", "presets"), ("🔄 Putaran 180°", "sweep")],
            [("🚨 Sirine", "siren:ask"), ("🔕 Matikan", "siren:off"), ("💡 Lampu", "light:on"), ("🌑 Lampu", "light:off")],
            [("👪 Keluarga", "faces"), ("🚗 Plat", "plates"), ("👁 Sensor gerak", "motion:")],
            [("📊 Status", "status"), ("📋 Laporan PDF", "report"), ("⏩ Timelapse", "flash")],
            [("🔗 Buka aplikasi", "link")],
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


COMMANDS = (("menu", "Semua tombol"), ("live", "Live video di dalam Telegram"), ("foto", "Foto sekarang"), ("analisa", "Siapa dan sedang apa sekarang"), ("video", "Video 6 detik"), ("dengar", "Dengar suara sekitar kamera"),
            ("klip", "Klip kejadian terakhir"), ("kejadian", "Kejadian terbaru"), ("siaga", "Mode siaga"), ("normal", "Mode normal"), ("privasi", "Mode privasi"), ("sirine", "Nyalakan sirine"), ("stop", "Matikan sirine"),
            ("lampu", "Lampu kamera: /lampu atau /lampu mati"), ("ptz", "Geser kamera: /ptz kiri"), ("preset", "Posisi tersimpan"), ("sweep", "Putaran 180° sambil merekam"), ("keluarga", "Wajah yang dikenal"), ("plat", "Plat yang terlihat"),
            ("motion", "Sensor gerak: on, off, sensitif, normal"), ("pdf", "Laporan PDF hari ini"), ("timelapse", "Hari ini dalam video singkat"), ("status", "Keadaan CCTV"), ("ai", "Tanya AI"), ("link", "Buka aplikasi"), ("update", "Periksa pembaruan"), ("reset", "Kembalikan setelan deteksi"))
QUICK = {"foto": "photo", "cek": "photo", "klip": "clip:last", "video": "video", "live": "live", "analisa": "analyze", "kejadian": "events", "terakhir": "events", "status": "status", "siaga": "mode:siaga", "normal": "mode:normal",
         "privasi": "mode:privasi", "sirine": "siren:ask", "stop": "siren:off", "link": "link", "laporan": "report", "pdf": "report", "timelapse": "flash", "update": "update:yes", "restart": "restart:ask", "sweep": "sweep",
         "putar": "sweep", "keluarga": "faces", "wajah": "faces", "plat": "plates", "reset": "reset:ask", "home": "ptz:home", "preset": "presets", "posisi": "presets"}


def command(text: str) -> str:
    """Ubah perintah ketikan menjadi perintah tombol yang sama."""
    head, _, arg = text[1:].partition(" ")
    word, arg = head.split("@")[0].lower(), arg.strip()
    low = arg.lower()
    if word == "dengar":
        return f"listen:{arg if arg.isdigit() else 10}"
    if word == "lampu":
        return "light:off" if low in ("mati", "off") else "light:on"
    if word == "ptz":
        return f"ptz:{low}" if low in camera.Ptz.DIRS or low == "home" else "menu"
    if word == "motion":
        return f"motion:{low}"
    if word == "sirine" and low in ("mati", "off", "stop"):
        return "siren:off"
    if word in ("ai", "tanya"):
        return f"ai:{arg}"
    if word in ("preset", "posisi") and arg:
        p = db.one("SELECT id FROM presets WHERE lower(name)=?", low)
        return f"preset:{p['id']}" if p else "presets"
    return QUICK.get(word, "menu")


def live_button() -> dict | None:
    """Tombol yang membuka aplikasi di dalam Telegram. Telegram hanya menerima alamat https."""
    url = tunnel.link() if cfg.tunnel else ""
    return {"text": "📺 Buka live", "web_app": {"url": url + "/"}} if url.startswith("https://") else None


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
        elif cmd == "live":
            b = live_button()
            if b and not str(chat).startswith("-"):  # Telegram hanya mengizinkan tombol ini di chat pribadi
                tg("sendMessage", chat_id=chat, text="Live video siap. Tekan tombol di bawah.", reply_markup={"inline_keyboard": [[b], [{"text": "☰ Menu", "callback_data": "menu"}]]})
            elif b:
                self.act(chat, "link", who)
            else:
                self.say(chat, "Link luar rumah belum siap, jadi live belum bisa dibuka di Telegram. Ini video singkatnya dulu.")
                self.act(chat, "video", who)
        elif cmd == "video":
            self.clip_now(chat)
        elif cmd == "listen":
            self.listen(chat, min(30, max(3, int(arg or 10))))
        elif cmd == "analyze":
            self.analyze(chat)
        elif cmd == "events":
            rows = [e for e in db.events(limit=12) if e["kind"] != "sistem"][:8]
            self.say(chat, "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(e['start']))} {e['who'] or e['label']}" + (f" ({', '.join(e['reasons'])})" if e["reasons"] else "") for e in rows) or "Belum ada kejadian.",
                     [[(f"🎬 {time.strftime('%H:%M', time.localtime(e['start']))} {e['who'] or e['label']}"[:40], f"clip:{e['id']}")] for e in rows if e["clip"]][:5] + [[("☰ Menu", "menu")]])
        elif cmd == "presets":
            ps = db.q("SELECT id,name,home FROM presets ORDER BY home DESC,name")
            self.say(chat, "Pilih posisi kamera:" if ps else "Belum ada posisi tersimpan. Arahkan kamera, lalu tekan Simpan posisi ini di aplikasi.", [[(p["name"] + (" ★" if p["home"] else ""), f"preset:{p['id']}")] for p in ps[:12]] + [[("☰ Menu", "menu")]])
        elif cmd == "preset":
            camera.ptz.goto(int(arg))
            time.sleep(4)
            self.photo(chat)
        elif cmd == "sweep":
            from .app import sweep
            self.say(chat, "🔄 Kamera berputar sambil merekam, sekitar 30 detik...")
            db.audit(who, "putaran 180°")
            why = sweep()
            if why:
                self.say(chat, f"⚠️ {why}")
        elif cmd == "faces":
            names = [f["name"] for f in db.q("SELECT DISTINCT name FROM faces ORDER BY name")]
            self.say(chat, ("👪 Wajah yang dikenal: " + ", ".join(names) if names else "Belum ada wajah yang dikenal.") + "\n\nUntuk menambah: kirim foto wajah dari depan ke chat ini dengan keterangan, contoh: wajah Budi", [[("☰ Menu", "menu")]])
        elif cmd == "plates":
            ps = db.q("SELECT * FROM plates ORDER BY seen DESC, last DESC LIMIT 15")
            self.say(chat, "🚗 Plat yang paling sering terlihat:\n" + "\n".join(f"{p['plate']}{' · ' + p['owner'] if p['owner'] else ''}: {p['seen']} kali, terakhir {time.strftime('%d/%m %H:%M', time.localtime(p['last']))}" for p in ps) if ps else "Belum ada plat yang terbaca.", [[("☰ Menu", "menu")]])
        elif cmd == "motion":
            change = {"on": {"notify_motion": True}, "off": {"notify_motion": False}, "sensitif": {"notify_motion": True, "motion_area": 0.15}, "normal": {"notify_motion": True, "motion_area": 0.35}}.get(arg)
            if change:
                cfg.update(change)
                db.audit(who, "sensor gerak", arg)
            self.say(chat, f"👁 Sensor gerak {'aktif' if cfg.notify_motion else 'mati'}, gerakan terkecil {cfg.motion_area:g}% gambar.", [[("Aktif", "motion:on"), ("Mati", "motion:off")], [("Sensitif", "motion:sensitif"), ("Normal", "motion:normal")], [("☰ Menu", "menu")]])
        elif cmd == "flash":
            self.say(chat, "⏩ Video hari ini sedang dibuat, sekitar satu menit...")
            p = report.flash_video(time.strftime("%Y-%m-%d"))
            if p:
                tg("sendVideo", file=("video", p.name, p.read_bytes()), chat_id=chat, caption="Hari ini sampai sekarang", supports_streaming="true")
            else:
                self.say(chat, "Gambar hari ini belum cukup. Butuh sekitar 30 menit sejak kamera menyala.")
        elif cmd == "ai":
            self.say(chat, ai.question(arg) if arg else ("🤖 AI siap. Ketik pertanyaan apa saja, contoh: siapa yang datang semalam?" if ai.ready() else "AI belum diatur. Isi API key di aplikasi: Atur > Asisten AI.") + (f"\nKendala terakhir: {ai.last_error}" if ai.last_error and not arg else ""), [[("☰ Menu", "menu")]])
        elif cmd == "reset":
            if arg == "ask":
                self.say(chat, "Kembalikan semua setelan deteksi ke bawaan? Zona, wajah, dan rekaman tidak berubah.", [[("Ya, kembalikan", "reset:yes"), ("Batal", "menu")]])
            elif arg == "yes":
                cfg.update({f.key: f.default for f in core.FIELDS if f.group == "Deteksi"})
                db.audit(who, "setelan deteksi dikembalikan")
                self.say(chat, "Setelan deteksi sudah kembali ke bawaan.", [[("☰ Menu", "menu")]])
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

    def clip_now(self, chat):
        if cfg.mode == "privasi":
            return self.say(chat, "Mode privasi aktif, kamera ditutup.")
        p = Shot(core.TMP / f"video-{time.time_ns()}.mp4", 6).done()
        if not p:
            return self.say(chat, "Video gagal direkam. Coba lagi sebentar.")
        tg("sendVideo", file=("video", p.name, p.read_bytes()), chat_id=chat, caption=time.strftime("%d/%m/%Y %H:%M:%S"), supports_streaming="true", reply_markup=keyboard([[("🎞 Lagi", "video"), ("☰ Menu", "menu")]]))
        p.unlink(missing_ok=True)

    def listen(self, chat, sec: int):
        if cfg.mode == "privasi":
            return self.say(chat, "Mode privasi aktif, kamera ditutup.")
        p = Shot(core.TMP / f"suara-{time.time_ns()}.mp3", sec, audio_only=True).done()
        if not p:
            return self.say(chat, "Suara tidak terekam. Pastikan mikrofon kamera menyala di aplikasi EZVIZ.")
        tg("sendAudio", file=("audio", "suara-cctv.mp3", p.read_bytes()), chat_id=chat, caption=f"🎧 {sec} detik, {time.strftime('%H:%M:%S')}", reply_markup=keyboard([[("🎧 Lagi", f"listen:{sec}"), ("☰ Menu", "menu")]]))
        p.unlink(missing_ok=True)

    def analyze(self, chat):
        d = detector.analyze()
        lines = [f"• {i['label']}{' ' + i['plate'] if i['plate'] else ''}: {i['text'] or 'terlihat'}" + (f" (skor ancaman {i['score']}/100)" if i["kind"] == "orang" else "") for i in d["items"]]
        tg("sendPhoto", file=("photo", "analisa.jpg", d["photo"]), chat_id=chat, caption=(f"🕵️ {time.strftime('%d/%m %H:%M:%S')}\n" + ("\n".join(lines) or "Tidak ada orang, kendaraan, atau hewan yang terlihat."))[:1000],
           reply_markup=keyboard([[("🔄 Ulangi", "analyze"), ("🚨 Sirine", "siren:ask"), ("☰ Menu", "menu")]]))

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
                do = command(text)
                note = self.act(chat, do, who)
                if note:
                    self.say(chat, note)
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
        token = shown = ""
        while not stop.is_set():
            if not cfg.telegram_token:
                stop.wait(5)
                continue
            try:
                if token != cfg.telegram_token:
                    tg("deleteWebhook")  # webhook yang tertinggal membuat Telegram tidak pernah memberi perintah ke sini
                    tg("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS])
                    token, self.offset = cfg.telegram_token, 0
                b = live_button()
                if b and b["web_app"]["url"] != shown:  # tombol Live di samping kolom ketik, mengikuti link yang berubah
                    shown = b["web_app"]["url"]
                    try:
                        tg("setChatMenuButton", menu_button={"type": "web_app", "text": "Live", "web_app": b["web_app"]})
                    except Exception as e:
                        log.info("Tombol Live Telegram belum terpasang: %s", mask(e)[:120])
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
