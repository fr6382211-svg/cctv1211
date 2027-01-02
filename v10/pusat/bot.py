"""Bot Telegram: remote untuk laptop tanpa keyboard.

Satu layar yang berubah di tempat: Beranda berisi gambar kamera dan keadaan, lalu tujuh kelompok tombol. Tombol cepat
menetap di bawah kolom ketik. Pesan peringatan tidak pernah ditimpa; tombolnya membuka layar baru."""
from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.parse

from . import VERSION, ai, aktivitas, alerts, auth, backup, benda, berkas, camera, cari, ciri, core, cuaca, diagnosa, hp, ketelitian, komando, pagi, periksa, pulih, ramai, report, tunnel, updater, vault
from .alerts import keyboard, tg
from .core import cfg, log, mask
from .detect import detector
from .record import Shot, media_path, recorder
from .pintu import doors
from .siren import siren
from .store import db
from .profile import describe

MODES = {"normal": "🏠 Normal", "siaga": "🛡 Siaga", "privasi": "🙈 Privasi"}
state = {"ok": 0.0, "error": ""}


GROUPS = {
    "lihat": "👁 Lihat", "kamera": "🎮 Gerakkan kamera", "aman": "🛡 Keamanan", "kejadian": "🧭 Kejadian", "laporan": "📋 Laporan", "rumah": "👪 Rumah", "sistem": "⚙️ Sistem"}
# Layar asal tiap perintah, untuk tombol Kembali.
GROUP_OF = {**dict.fromkeys(("photo", "video", "listen", "analyze", "clip", "flash", "live", "find"), "lihat"), **dict.fromkeys(("ptz", "presets", "preset", "savepos", "droppos", "sweep"), "kamera"),
            **dict.fromkeys(("mode", "flip", "siren", "light", "sos", "contacts"), "aman"), **dict.fromkeys(("events", "ev", "command", "inc", "kpi", "duty", "nilai", "acc", "who", "seek"), "kejadian"),
            **dict.fromkeys(("report", "stats", "recap", "brief", "heat"), "laporan"), **dict.fromkeys(("faces", "plates", "weather", "city", "ai", "tall", "doors", "pintu"), "rumah"),
            **dict.fromkeys(("status", "settings", "set", "patrol", "auto", "drive", "sync", "pulih", "clean", "hunt", "audit", "audio", "hud", "ezviz", "help", "check", "disk", "log", "motion", "reset", "link", "apk", "update", "restart"), "sistem")}


def group_keys(g: str) -> list:
    if g == "lihat":
        return [[("📷 Gambar terbaru", "photo"), ("🕵️ Analisa", "analyze")], [("🎞 Video 6 detik", "video"), ("🎧 Dengar 10 detik", "listen:10")], [("🎬 Klip terakhir", "clip:last"), ("⏩ Timelapse", "flash")], [("🔎 Cari benda di gambar", "find:")]]
    if g == "kamera":
        ps = db.q("SELECT id,name,home FROM presets ORDER BY home DESC,name LIMIT 6")
        return [[("➖ Jauh", "ptz:jauh"), ("⬆️", "ptz:atas"), ("➕ Dekat", "ptz:dekat")], [("⬅️", "ptz:kiri"), ("🎯 Utama", "ptz:home"), ("➡️", "ptz:kanan")], [("⏹ Berhenti", "ptz:stop"), ("⬇️", "ptz:bawah"), ("🔄 180°", "sweep")],
                *[[(("★ " if p["home"] else "📍 ") + p["name"], f"preset:{p['id']}") for p in ps[i:i + 3]] for i in range(0, len(ps), 3)], [("💾 Simpan posisi ini", "savepos:")]]
    if g == "aman":
        return [[(("✅ " if cfg.mode == m else "") + t, f"mode:{m}") for m, t in MODES.items()], [("🔕 Matikan sirine", "siren:off")] if siren.active else [("🚨 Sirine", "siren:ask"), ("🔕 Matikan", "siren:off")],
                [("💡 Lampu nyala", "light:on"), ("🌑 Lampu mati", "light:off")], [("🆘 Darurat", "sos:ask"), ("☎️ Kontak", "contacts")]]
    if g == "kejadian":
        return [[("🔎 Cari dengan kalimat", "seek:")], [("🖼 Lihat satu per satu", "ev:last"), ("🗂 Daftar", "events")], [("⚠️ Yang penting", "events:penting"), ("🧭 Belum ditangani", "command")], [("📈 Angka kinerja", "kpi"), ("👮 Giliran jaga", "duty")], [("🧥 Cari ciri orang", "who:"), ("🎯 Ketelitian", "acc")]]
    if g == "laporan":
        return [[("☀️ Kabar pagi", "brief"), ("🗺 Peta ramai", "heat")], [("📊 Angka hari ini", "stats"), ("📝 Ringkasan", "recap")], [("📋 PDF hari ini", "report")], [("📋 PDF 7 hari", "report:mingguan"), ("📋 PDF 30 hari", "report:bulanan")]]
    if g == "rumah":
        return [[("👪 Keluarga", "faces"), ("🚗 Plat", "plates")], [("🌦 Cuaca & gempa", "weather"), ("🤖 Tanya AI", "ai:")], [("🚪 Pintu & pagar", "doors"), ("📏 Ukur tinggi", "tall")]]
    return [[("📊 Status lengkap", "status"), ("🔗 Buka aplikasi", "link")], [("🎚 Saklar fitur", "settings"), ("👁 Sensor gerak", "motion:")], [("☁️ Google Drive", "drive"), ("🔍 Cari kamera", "hunt")], [("🩺 Periksa diri", "check")],
            [("⬆️ Perbarui", "update:yes"), ("♻️ Mulai ulang", "restart:ask")], [("📲 Aplikasi Android", "apk")], [("📜 Riwayat", "audit"), ("❔ Bantuan", "help")]]


HOME_KEY = ("🏠 Beranda", "menu")
# Tombol cepat yang menetap di bawah kolom ketik.
QUICK_KEYS = {"📷 Foto": "photo", "📺 Live": "live", "🎮 Kamera": "go:kamera", "🧭 Kejadian": "go:kejadian", "🚨 Sirine": "siren:ask", "🏠 Beranda": "menu"}


def home_text() -> str:
    from .app import status
    s = status()
    on, rec, n, d = s["camera"]["online"], s["recorder"]["running"], s["open"], komando.on_duty()
    lines = [f"🏠 {cfg.camera_name}", ("🟢 Kamera tersambung" if on else "🔴 Kamera terputus") + (", sedang merekam" if rec else ", tidak merekam"), f"Mode: {MODES[cfg.mode]}"]
    lines += ["🚨 SIRINE SEDANG MENYALA"] if siren.active else []
    lines += [f"🧭 {n} kejadian menunggu diperiksa" if n else "✅ Tidak ada kejadian yang menunggu"]
    lines += [f"👮 Yang berjaga: {d['who']}"] if d else []
    lines += [f"🌦 {cuaca.state['now']['text']}, {cuaca.state['now']['temp']:g}°C"] if cuaca.state["now"] else []
    lines += [f"⚠️ {p}"[:140] for p in s["problems"][:3] if not p.startswith("Kamera terputus")]
    return "\n".join(lines + [f"{time.strftime('%H:%M:%S')} · versi {VERSION}"])


def home_keys() -> list:
    b = live_button()
    g = [(t, f"go:{k}") for k, t in GROUPS.items()]
    return [[("📺 Buka live", "app:" + b["web_app"]["url"] if b else "live")]] + [g[i:i + 2] for i in range(0, 6, 2)] + [[g[6], ("🔄 Segarkan", "menu")]]


def status_text() -> str:
    from .app import status
    s = status()
    ic = lambda ok: "✅" if ok else "❌"
    return "\n".join([
        f"📊 {cfg.camera_name}", f"{ic(s['camera']['online'])} Kamera: {s['camera']['state']}" + (f" ({s['camera']['detail']})" if s['camera']['detail'] else ""),
        f"{ic(s['recorder']['running'])} Rekaman", f"{ic(s['detector']['ready'])} Deteksi orang" + (f": {s['detector']['error']}" if s['detector']['error'] else ""),
        f"Mode: {MODES[cfg.mode]}", f"🧩 Versi {VERSION}, " + (f"pembaruan diperiksa {time.strftime('%H:%M', time.localtime(updater.state['checked']))}" if updater.state["checked"] else "pembaruan belum diperiksa"), f"💾 Sisa disk {s['disk']['free']} GB", f"⏱ Menyala {s['uptime'] // 3600} jam {s['uptime'] % 3600 // 60} menit",
        *(f"⚠️ {p}" for p in s["problems"])])


def drive_text() -> str:
    s = vault.state
    if not vault.on():
        return "☁️ Google Drive belum diatur, jadi rekaman masih tersimpan di laptop. Isi di aplikasi: Atur > Google Drive."
    gb = lambda n: f"{n / 1e9:.1f} GB"
    n = db.one("SELECT count(*) n, coalesce(sum(bytes),0) b FROM vault WHERE dead=0")
    lines = ["☁️ Google Drive", f"❌ {s['error'].capitalize()}" if s["error"] else "✅ Tersambung", f"Milik CCTV: {n['n']} file, {gb(n['b'])}"]
    lines += [f"Sisa tempat: {gb(s['free'])} dari {gb(s['limit'])}"] if s["limit"] else []
    lines += [f"Rekaman bisa disimpan sekitar {s['days']:.0f} hari"] if s["days"] >= 1 else []
    lines += [f"Menunggu dikirim: {s['waiting']} file, {gb(s['waiting_bytes'])}" if s["waiting"] else "Semua sudah terkirim"]
    day = lambda t: time.strftime("%d/%m/%Y", time.localtime(t))
    lines += [f"Kosong sejak awal (0 byte), dilewati: {n} file di {k.replace('lama/', 'data/')}, dibuat {day(a)} sampai {day(b)}" for k, (n, a, b) in s["empty"].items()]
    lines += [f"Gagal dikirim, dicoba lagi: {more} file"] if (more := s["skipped"] - sum(x[0] for x in s["empty"].values())) > 0 else []
    lines += [f"Terakhir mengirim {time.strftime('%d/%m %H:%M', time.localtime(s['last']))}"] if s["last"] else []
    return "\n".join(lines + ([f"Cloudflare R2: {backup.state['error'] or 'aktif'}"] if backup.r2_ready() else []))


COMMANDS = (("menu", "Semua tombol"), ("live", "Live video di dalam Telegram"), ("foto", "Foto sekarang"), ("analisa", "Siapa dan sedang apa sekarang"), ("video", "Video 6 detik"), ("dengar", "Dengar suara sekitar kamera"),
            ("klip", "Klip kejadian terakhir"), ("kejadian", "Kejadian terbaru"), ("siaga", "Mode siaga"), ("normal", "Mode normal"), ("privasi", "Mode privasi"), ("sirine", "Nyalakan sirine"), ("komando", "Kejadian yang belum ditangani dan kondisi sistem"), ("darurat", "Tombol darurat"), ("kinerja", "Angka kinerja 7 hari"), ("jaga", "Mulai jaga: /jaga Budi"), ("serah", "Selesai jaga dan serah terima"), ("cuaca", "Cuaca dan gempa"), ("kota", "Kota rumah: /kota Bandung"), ("kontak", "Nomor darurat"), ("mingguan", "Laporan 7 hari"), ("bulanan", "Laporan 30 hari"), ("stop", "Matikan sirine"),
            ("lampu", "Lampu kamera: /lampu atau /lampu mati"), ("ptz", "Geser kamera: /ptz kiri"), ("preset", "Posisi tersimpan"), ("sweep", "Putaran 180° sambil merekam"), ("keluarga", "Wajah yang dikenal"), ("plat", "Plat yang terlihat"),
            ("motion", "Sensor gerak: on, off, sensitif, normal"), ("pdf", "Laporan PDF hari ini"), ("timelapse", "Hari ini dalam video singkat"), ("status", "Keadaan CCTV"), ("periksa", "Periksa semua bagian sekarang"), ("disk", "Apa yang memenuhi disk laptop"), ("log", "Catatan sistem untuk mencari gangguan"), ("pengaturan", "Nyalakan atau matikan fitur"), ("analitik", "Angka hari ini"), ("ringkas", "Ringkasan hari ini"), ("drive", "Isi dan antrean Google Drive"), ("pulihkan", "Ambil catatan dari Google Drive"), ("cari", "Cari kejadian: /cari motor merah kemarin sore"), ("pagi", "Kabar pagi"), ("peta", "Peta ramai: /peta 30"), ("hunt", "Cari kamera di Wi-Fi"), ("benda", "Cari benda di gambar: /benda sepeda"), ("ciri", "Cari orang dari cirinya: /ciri baju merah topi"), ("ketelitian", "Nilai ketelitian dari penilaianmu"), ("tinggi", "Ukur tinggi orang lewat kamera"), ("pintu", "Keadaan pintu dan pagar"), ("audit", "Tindakan terakhir"), ("patroli", "Putaran otomatis: on, off, atau menit"), ("ai", "Tanya AI"), ("link", "Buka aplikasi"), ("aplikasi", "Pasang aplikasi Android"), ("update", "Periksa pembaruan"), ("restart", "Mulai ulang"), ("reset", "Kembalikan setelan deteksi"), ("help", "Semua perintah"))
MAIN = ("menu", "foto", "live", "analisa", "kejadian", "komando", "siaga", "normal", "sirine", "stop", "darurat", "ptz", "pdf", "status", "link", "aplikasi", "help")   # yang tampil di daftar "/"; sisanya tetap berfungsi
QUICK = {"start": "menu", "menu": "menu", "help": "help", "bantuan": "help", "foto": "photo", "cek": "photo", "klip": "clip:last", "video": "video", "live": "live", "analisa": "analyze", "profil": "analyze", "orang": "analyze",
         "kejadian": "events", "events": "events", "terakhir": "clip:last", "status": "status", "link": "link", "aplikasi": "apk", "apk": "apk", "android": "apk", "remote": "link", "luar": "link", "laporan": "report", "pdf": "report", "timelapse": "flash", "restart": "restart:ask",
         "sweep": "sweep", "putaran": "sweep", "keluarga": "faces", "wajah": "faces", "plat": "plates", "reset": "reset:ask", "home": "ptz:home", "stop": "siren:off", "matikan": "siren:off", "analitik": "stats", "analytics": "stats",
         "ringkas": "recap", "summary": "recap", "drive": "drive", "pulihkan": "pulih:ask", "sync": "sync", "cari": "seek:", "temu": "seek:", "hunt": "hunt", "carikamera": "hunt", "audit": "audit", "bersih": "clean", "perf": "clean", "audio": "audio", "hud": "hud", "pengaturan": "settings", "setelan": "settings", "atur": "settings",
         "normal": "mode:normal", "komando": "command", "insiden": "command", "darurat": "sos:ask", "sos": "sos:ask", "kinerja": "kpi", "kpi": "kpi", "cuaca": "weather", "gempa": "weather", "kontak": "contacts",
         "pagi": "brief", "periksa": "check", "tes": "check", "disk": "disk", "log": "log", "sehat": "check", "kabar": "brief", "peta": "heat", "ramai": "heat", "ketelitian": "acc", "akurasi": "acc", "pintu": "doors", "pagar": "doors", "mingguan": "report:mingguan", "bulanan": "report:bulanan"}
ON, OFF = ("on", "1", "aktif", "nyala", "hidup", "bunyi"), ("off", "0", "mati", "stop", "henti", "berhenti")
# Tombol pada pesan dari sistem lama yang masih ada di riwayat chat.
OLD = {"menu": "menu", "siren_on": "siren:ask", "siren_stop": "siren:off", "light_on": "light:on", "light_off": "light:off", "foto": "photo", "live": "live", "video": "video", "analisa": "analyze", "dengar": "listen:10", "klip": "clip:last",
       "ptz_up": "ptz:atas", "ptz_down": "ptz:bawah", "ptz_left": "ptz:kiri", "ptz_right": "ptz:kanan", "ptz_stop": "ptz:stop", "ptz_home": "ptz:home", "sweep_now": "sweep", "ptz_patrol": "sweep", "events": "events", "events_sus": "events:penting",
       "analytics": "stats", "report": "report", "drive": "drive", "sync": "sync", "timelapse": "flash", "plates": "plates", "ringkas": "recap", "heal": "hunt", "ai_test": "ai:", "audit": "audit", "link": "link", "ptz": "presets", "settings": "settings",
       "toggle_alarm": "flip:siaga", "toggle_privasi": "flip:privasi", "toggle_patrol": "set:patrol", "toggle_siren_auto": "set:siren_auto", "toggle_night_action": "set:night_siaga", "cleanup": "clean"}
SWITCHES = (("siren_auto", "Sirine otomatis"), ("siren_hold", "Sirine terus"), ("night_siaga", "Siaga di jam rawan"), ("arm_schedule", "Siaga terjadwal"), ("night_light", "Lampu otomatis"), ("patrol", "Putaran otomatis"), ("patrol_follow", "Ikuti orang saat putaran"), ("daily_check", "Periksa diri harian"), ("notify_motion", "Sensor gerak"),
            ("detect_vehicle", "Deteksi kendaraan"), ("detect_animal", "Deteksi hewan"), ("detect_fall", "Deteksi jatuh"), ("daily_report", "Laporan harian"), ("morning_brief", "Kabar pagi"), ("ai_events", "Ringkasan AI"), ("detect_fire", "Indikasi api"), ("weather_alert", "Peringatan cuaca"), ("weekly_report", "Laporan mingguan"), ("detect_sound", "Deteksi suara"), ("detect_package", "Deteksi paket"), ("detect_gesture", "Gerak-gerik"), ("detect_trial", "Gerak-gerik percobaan"), ("detect_age", "Perkiraan umur"), ("double_check", "Periksa dua kali"), ("detect_again", "Orang bolak-balik"))
BACK = [("☰ Menu", "menu")]   # diganti tombol Kembali dan Beranda saat dikirim
DOT = ("⚪", "🔵", "🟡", "🟠", "🔴")


def command(text: str) -> str:
    """Ubah perintah ketikan menjadi perintah tombol yang sama. Kosong berarti tidak dikenal."""
    head, _, arg = text.lstrip("/").partition(" ")
    word, arg = head.split("@")[0].lower(), arg.strip()
    low = arg.lower()
    onoff = "on" if low in ON else "off" if low in OFF else ""
    if word == "jaga":
        return f"duty:on:{arg}" if arg else "duty"
    if word in ("serah", "selesaijaga"):
        return f"duty:off:{arg}"
    if word == "kota":
        return f"city:{arg}"
    if word in ("benda", "temukan"):
        return f"find:{arg}"
    if word in ("cari", "temu"):
        return f"seek:{arg}"
    if word == "peta":
        return f"heat:{arg}" if arg in ("1", "7", "30") else "heat"
    if word == "ciri":
        return f"who:{arg}"
    if word == "tinggi":
        return f"tall:{arg}" if arg.isdigit() else "tall"
    if word == "dengar":
        return f"listen:{arg if arg.isdigit() else 10}"
    if word in ("lampu", "light"):
        return "set:night_light:on" if low == "auto" else f"light:{onoff}" if onoff else "light:ask"
    if word in ("ptz", "putar"):
        side = {"left": "kiri", "right": "kanan", "up": "atas", "down": "bawah", **{d: d for d in camera.Ptz.DIRS}, "home": "home"}.get(low)
        return f"ptz:{side}" if side else "ptz:stop" if onoff == "off" else "sweep" if low in ("patroli", "tes") else "presets"
    if word == "motion":
        return f"motion:{onoff or {'tinggi': 'sensitif', 'sedang': 'normal'}.get(low, low)}"
    if word in ("siaga", "alarm", "privasi"):
        mode = "privasi" if word == "privasi" else "siaga"
        return "mode:normal" if onoff == "off" else f"mode:{mode}"
    if word in ("sirine", "siren"):
        return {"auto": "set:siren_auto:on", "manual": "set:siren_auto:off"}.get(low) or ("siren:off" if onoff == "off" else "siren:ask")
    if word in ("malam", "night"):
        return {"siaga": "set:night_siaga:on", "biasa": "set:night_siaga:off", "normal": "set:night_siaga:off"}.get(low, "settings")
    if word == "patroli" or (word == "sweep" and onoff):
        return f"set:patrol:{onoff}" if onoff else f"patrol:{low}" if low.isdigit() else "set:patrol:on" if low in ("24jam", "malam") else "settings"
    if word == "update":
        return f"auto:{onoff}" if onoff else "update:yes"
    if word == "ezviz":
        return f"ezviz:{arg}"
    if word in ("ai", "tanya"):
        return f"ai:{arg}"
    if word == "kejadian" and low in ("bahaya", "penting"):
        return "events:penting"
    if word in ("preset", "posisi") :
        first, _, name = arg.partition(" ")
        if first.lower() in ("simpan", "save"):
            return f"savepos:{name.strip()}"
        if first.lower() in ("hapus", "delete"):
            return f"droppos:{name.strip()}"
        name = name.strip() if first.lower() in ("ke", "goto") else arg
        p = db.one("SELECT id FROM presets WHERE lower(name)=?", name.lower()) if name else None
        return f"preset:{p['id']}" if p else "presets"
    return QUICK.get(word, "")


def live_button() -> dict | None:
    """Tombol yang membuka aplikasi di dalam Telegram. Telegram hanya menerima alamat https."""
    url = tunnel.link() if cfg.tunnel else ""
    return {"text": "📺 Buka live", "web_app": {"url": url + "/"}} if url.startswith("https://") else None


QUIET = 5 * 86400


class Bot:
    def __init__(self):
        self.offset = 0
        self.stale = False      # laptop lama tidak tersambung: tombol yang ditekan waktu itu tidak dijalankan belakangan
        self._noted = 0.0
        self.got = time.time()      # kapan terakhir ada perintah masuk
        self.told: dict = {}
        self.ctx, self.lock = threading.local(), threading.Lock()
        self.wait: dict[str, tuple] = {}   # chat -> (waktu, yang ditunggu, isinya): jawaban ketikan berikutnya

    def allowed(self, chat) -> bool:
        return str(chat) in [c.strip() for c in cfg.telegram_chat.split(",") if c.strip()]

    def _own(self, chat, mid: int) -> bool:
        """Apakah pesan ini layar milik bot? Hanya layar yang boleh diubah di tempat."""
        key = f"{chat}:{mid}"
        with self.lock:
            try:
                ids = json.loads(db.meta("layar_bot") or "[]")
            except ValueError:
                ids = []
            return key in ids

    def _claim(self, chat, mid: int):
        with self.lock:
            try:
                ids = json.loads(db.meta("layar_bot") or "[]")
            except ValueError:
                ids = []
            db.set_meta("layar_bot", json.dumps((ids + [f"{chat}:{mid}"])[-60:]))

    def _rows(self, chat, rows: list | None) -> list:
        """Ganti tombol Menu dengan Kembali ke kelompoknya dan Beranda."""
        g = getattr(self.ctx, "group", "")
        foot = ([("⬅️ Kembali", f"go:{g}")] if g else []) + [HOME_KEY]
        out = [r for r in ([b for b in row if b[1] != "menu" or b[0] == "Batal" or "Segarkan" in b[0]] for row in rows or []) if r]
        if not any(b[1] == "menu" for r in out for b in r):
            out.append(foot)
        group = str(chat).startswith("-")   # Telegram menolak tombol aplikasi di dalam grup, jadi di sana dibuka sebagai link
        return [[(t, f"go:{g}" if t == "Batal" and g else d[4:] if group and d.startswith("app:") else d) for t, d in r] for r in out]

    def say(self, chat, text, rows=None, raw: bytes = b""):
        """Tampilkan satu layar: mengubah layar yang sedang dipakai, atau mengirim pesan baru."""
        self.ctx.said = text
        keys, c = keyboard(self._rows(chat, rows)), self.ctx
        mid = getattr(c, "mid", 0)
        if mid:
            try:
                if c.photo and raw:
                    tg("editMessageMedia", file=("photo", "cctv.jpg", raw), chat_id=chat, message_id=mid, media={"type": "photo", "media": "attach://photo", "caption": alerts.rich(text[:1000]), "parse_mode": "HTML"}, reply_markup=keys)
                    return
                if c.photo and len(text) <= 1000:
                    tg("editMessageCaption", chat_id=chat, message_id=mid, caption=alerts.rich(text), parse_mode="HTML", reply_markup=keys)
                    return
                if not c.photo and not raw:
                    tg("editMessageText", chat_id=chat, message_id=mid, text=alerts.rich(text[:4000]), parse_mode="HTML", reply_markup=keys)
                    return
            except urllib.error.HTTPError as e:
                if b"not modified" in e.read():
                    return
            except OSError:
                pass  # tidak bisa diubah: kirim yang baru
        photo = bool(raw) and len(text) <= 1000
        r = tg("sendPhoto", file=("photo", "cctv.jpg", raw), chat_id=chat, caption=alerts.rich(text), parse_mode="HTML", reply_markup=keys) if photo else tg("sendMessage", chat_id=chat, text=alerts.rich(text[:4000]), parse_mode="HTML", reply_markup=keys)
        new = (r.get("result") or {}).get("message_id") or 0
        if new:
            self._claim(chat, new)
            c.mid, c.photo = new, photo   # langkah berikutnya dari perintah yang sama memperbarui pesan ini

    def home(self, chat):
        self.ctx.group = ""
        raw = camera.hub.photo() if cfg.mode != "privasi" and camera.reader.online() else b""
        self.say(chat, home_text(), home_keys(), raw)

    def quick_keys(self, chat, text: str):
        labels = list(QUICK_KEYS)
        tg("sendMessage", chat_id=chat, text=text, reply_markup={"keyboard": [[{"text": t} for t in labels[i:i + 3]] for i in (0, 3)], "resize_keyboard": True, "is_persistent": True, "input_field_placeholder": "Tekan tombol atau ketik pertanyaan"})

    def welcome(self):
        """Sekali untuk tiap versi: tanda bahwa versi baru benar-benar sudah terpasang, beserta tombol cepatnya."""
        chat = cfg.telegram_chat.split(",")[0].strip()
        if not chat or db.meta("bot_versi") == VERSION:
            return
        self.quick_keys(chat, f"✅ CCTV versi {VERSION} sudah terpasang.\n\nTombol cepat sekarang ada di bawah kolom ketik. Semua fitur lain ada di Beranda.")
        db.set_meta("bot_versi", VERSION)
        self.ctx.mid, self.ctx.photo = 0, False
        self.home(chat)

    def photo(self, chat, note: str = ""):
        if cfg.mode == "privasi":
            return self.say(chat, "Mode privasi aktif, kamera ditutup.")
        g = getattr(self.ctx, "group", "") or "lihat"
        raw = camera.hub.photo()
        if not raw:
            return self.say(chat, "Gambar belum ada, kamera sedang tidak tersambung.", group_keys(g))
        self.say(chat, f"{note or GROUPS[g]}\n{time.strftime('%d/%m/%Y %H:%M:%S')}", group_keys(g), raw)

    def browse(self, chat, eid: str):
        """Kejadian satu per satu, dengan foto yang berganti di tempat."""
        cols = "id,start FROM events WHERE kind!='sistem' AND photo!=''"
        row = db.one(f"SELECT {cols} ORDER BY start DESC LIMIT 1") if eid == "last" else db.one(f"SELECT {cols} AND id=?", eid)
        if not row:
            return self.say(chat, "Belum ada kejadian dengan foto.", group_keys("kejadian"))
        e = db.event(row["id"])
        older, newer = db.one(f"SELECT {cols} AND start<? ORDER BY start DESC LIMIT 1", e["start"]), db.one(f"SELECT {cols} AND start>? ORDER BY start LIMIT 1", e["start"])
        p = media_path(e["photo"])
        text = "\n".join(x for x in (f"{ {'waspada': '⚠️', 'bahaya': '🚨'}.get(e['level'], '▫️')} {e['who'] or e['label']}, {time.strftime('%d/%m %H:%M:%S', time.localtime(e['start']))}", describe(e["profile"]),
                                     ("🎯 " + e["explain"]["sure"]) if e["explain"]["sure"] else "", ("Kenapa penting:\n" if e["level"] != "normal" else "Catatan:\n") + "\n".join("• " + w for w in e["explain"]["why"][:6]) if e["reasons"] else "", "Plat: " + e["plate"] if e["plate"] else "", *(f"Orang {n}: {describe(o)}" for n, o in enumerate(e["profile"].get("others", []), 2)), e["note"][:400]) if x)
        nav = ([("⬅️ Sebelumnya", f"ev:{older['id']}")] if older else []) + ([("Berikutnya ➡️", f"ev:{newer['id']}")] if newer else [])
        self.say(chat, text, ([nav] if nav else []) + [([("🎬 Klip", f"clip:{e['id']}")] if e["clip"] else []) + [("🧭 Tangani", f"inc:lihat:{e['id']}")]], p.read_bytes() if p else b"")

    def clip(self, chat, eid):
        ev = next((e for e in db.events(limit=30) if e["clip"]), None) if eid == "last" else db.event(eid)
        p = media_path(ev["clip"], strict=True) if ev else None
        if not p:
            return self.say(chat, "Klip belum ada. Klip selesai sekitar 20 detik setelah kejadian berakhir.")
        tg("sendVideo", file=("video", p.name, p.read_bytes()), chat_id=chat, caption=f"{ev['who'] or ev['label']} · {time.strftime('%d/%m %H:%M', time.localtime(ev['start']))}", supports_streaming="true")

    def panel(self, chat):
        """Saklar pengaturan. Saat ditekan, layar yang sama yang berubah."""
        self.say(chat, f"🎚 Saklar fitur\nJam rawan {cfg.night_start or '-'} sampai {cfg.night_end or '-'}, putaran tiap {cfg.patrol_minutes} menit.\nTekan untuk menyalakan atau mematikan. Setelan lain ada di aplikasi, bagian Atur.",
                 [[(("✅ " if getattr(cfg, k) else "⬜ ") + t, f"set:{k}") for k, t in SWITCHES[i:i + 2]] for i in range(0, len(SWITCHES), 2)] + [[("♻️ Setelan deteksi bawaan", "reset:ask")]])

    def expect(self, chat, what: str, value: str = ""):
        self.wait[str(chat)] = (time.time(), what, value)

    def act(self, chat, data: str, who: str) -> str | None:
        """Jalankan satu tombol atau perintah. Mengembalikan jawaban singkat bila belum mengirim pesan sendiri, None bila tidak dikenal."""
        if data.startswith("cb:"):
            old = data[3:]
            data = f"preset:{old[7:]}" if old.startswith("preset_") else OLD.get(old, old)
        cmd, _, arg = data.partition(":")
        self.ctx.group = arg if cmd == "go" else GROUP_OF.get(cmd, "")
        if cmd == "go" and arg in GROUPS:
            if arg == "kamera" and cfg.mode != "privasi" and camera.reader.online():
                self.photo(chat)
            else:
                self.say(chat, GROUPS[arg], group_keys(arg))
        elif cmd == "ev":
            self.browse(chat, arg or "last")
        elif cmd == "photo":
            self.photo(chat)
        elif cmd == "clip":
            self.clip(chat, arg)
        elif cmd == "menu":
            self.home(chat)
        elif cmd == "mode" and arg in MODES:
            cfg.update({"mode": arg})
            db.audit(who, "ganti mode", arg)
            return f"Mode sekarang: {MODES[arg]}"
        elif cmd == "ptz":
            if arg == "stop":
                camera.ptz.stop()
                return "⏹ Kamera berhenti"
            if arg == "home":
                if not db.one("SELECT 1 FROM presets WHERE home=1"):
                    self.say(chat, "Posisi utama belum ada. Arahkan kamera dulu, lalu tekan Simpan.", [[("📍 Simpan posisi sekarang", "savepos:")], BACK])
                    return ""
                camera.ptz.goto()
                time.sleep(3)
            else:
                camera.ptz.move(arg)
            time.sleep(0.8)
            self.photo(chat, "🎮 Gerakkan kamera")
        elif cmd == "siren":
            if arg == "ask":
                self.say(chat, "Nyalakan sirine sekarang?", [[("🚨 Ya, nyalakan", "siren:on"), ("Batal", "menu")]])
            elif arg == "on":
                siren.start(f"Dinyalakan {who} lewat Telegram", who)
                self.say(chat, "🚨 Sirine dinyalakan." + (" Berbunyi sampai kamu matikan." if siren.hold else f" Berhenti sendiri setelah {cfg.siren_seconds} detik."), [[("🔕 Matikan sirine", "siren:off"), ("📷 Foto", "photo")]])
            else:
                was = siren.stop(who)
                return "🔕 Sirine dimatikan" if was else "🔕 Sirine memang sedang tidak berbunyi"
        elif cmd == "light" and arg == "ask":
            self.say(chat, "Lampu kamera:", [[("💡 Nyala", "light:on"), ("🌑 Mati", "light:off")], [(("✅ " if cfg.night_light else "⬜ ") + "Otomatis di jam rawan", "set:night_light")], BACK])
        elif cmd == "light":
            return camera.light(arg == "on")[1]
        elif cmd == "status":
            self.say(chat, status_text(), [[("🩺 Periksa diri", "check"), ("☰ Menu", "menu")]])
        elif cmd == "report":
            self.say(chat, f"Laporan {arg or 'hari ini'} sedang dibuat...")
            days = {"mingguan": 7, "bulanan": 30}.get(arg, 1)
            pdf, text = report.build(report._day(time.time() - (days - 1) * 86400), time.time(), arg if days > 1 else "")
            tg("sendDocument", file=("document", pdf.name, pdf.read_bytes()), chat_id=chat, caption=alerts.rich(text[:1000]), parse_mode="HTML", reply_markup=keyboard([BACK]))
        elif cmd == "live":
            b = live_button()
            if b and not str(chat).startswith("-"):  # Telegram hanya mengizinkan tombol ini di chat pribadi
                self.say(chat, "📺 Live video siap. Tekan tombol di bawah.", [[(b["text"], "app:" + b["web_app"]["url"])]])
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
            rows = [e for e in db.events(limit=30, level=arg) if e["kind"] != "sistem"][:8]
            self.say(chat, "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(e['start']))} {e['who'] or e['label']}" + (f" ({', '.join(e['reasons'])})" if e["reasons"] else "") for e in rows) or "Belum ada kejadian" + (" yang perlu perhatian." if arg else "."),
                     [[(f"🎬 {time.strftime('%H:%M', time.localtime(e['start']))} {e['who'] or e['label']}"[:40], f"clip:{e['id']}")] for e in rows if e["clip"]][:5] + [[("☰ Menu", "menu")]])
        elif cmd == "presets":
            n = db.one("SELECT count(*) n FROM presets")["n"]
            self.say(chat, "Pilih posisi kamera:" if n else "Belum ada posisi tersimpan. Arahkan kamera, lalu tekan Simpan.", group_keys("kamera"))
        elif cmd == "preset":
            p = db.one("SELECT id FROM presets WHERE id=? OR name=?", int(arg) if arg.isdigit() else -1, arg)
            if not p:
                return self.act(chat, "presets", who)
            camera.ptz.goto(p["id"])
            time.sleep(4)
            self.photo(chat, "🎮 Gerakkan kamera")
        elif cmd == "sweep":
            from .app import sweep
            self.say(chat, "🔄 Kamera berputar sambil merekam, sekitar satu menit. Kalau ada orang, kamera mengikutinya dulu.")
            db.audit(who, "putaran 180°")
            why = sweep()
            return f"⚠️ {why}" if why else "✅ Putaran selesai, videonya sedang dikirim."
        elif cmd == "savepos":
            if not arg:
                self.expect(chat, "posisi")
                return "Ketik nama untuk posisi kamera sekarang, contoh: Gerbang"
            first = not db.one("SELECT 1 FROM presets WHERE home=1")
            p = camera.ptz.save(arg, first)
            db.audit(who, "simpan posisi", p["name"])
            self.say(chat, f"📍 Posisi {p['name']} tersimpan" + (" sebagai posisi utama." if first else "."), [[("📍 Semua posisi", "presets"), ("☰ Menu", "menu")]])
        elif cmd == "droppos":
            p = db.one("SELECT id,name FROM presets WHERE lower(name)=?", arg.lower())
            if not p:
                return f"Posisi {arg or 'itu'} tidak ada. Contoh: /preset hapus Gerbang"
            camera.ptz.remove(p["id"])
            return f"Posisi {p['name']} dihapus"
        elif cmd == "settings":
            self.panel(chat)
        elif cmd == "set":
            key, _, want = arg.partition(":")
            if key not in dict(SWITCHES):
                return None
            cfg.update({key: want == "on" if want else not getattr(cfg, key)})
            db.audit(who, "ubah pengaturan", f"{key}={getattr(cfg, key)}")
            if not want:
                self.panel(chat)
            else:
                return f"{dict(SWITCHES)[key]}: {'menyala ✅' if getattr(cfg, key) else 'mati ⬜'}"
        elif cmd == "flip" and arg in MODES:
            return self.act(chat, "mode:" + ("normal" if cfg.mode == arg else arg), who)
        elif cmd == "patrol":
            cfg.update({"patrol": True, "patrol_minutes": min(720, max(5, int(arg)))})
            return f"🔄 Putaran otomatis tiap {cfg.patrol_minutes} menit"
        elif cmd == "auto":
            cfg.update({"update_mode": "otomatis" if arg == "on" else "mati"})
            db.audit(who, "ubah pengaturan", f"update_mode={cfg.update_mode}")
            return f"⬆️ Pembaruan otomatis {'menyala' if arg == 'on' else 'mati'}"
        elif cmd in ("stats", "recap"):
            start = report._day(time.time())
            s = report.stats(start, time.time())
            busy = max(range(24), key=lambda h: s["hours"][h])
            text = report.summary(s, start) + (f"\nPaling ramai jam {busy:02d}.00, {s['hours'][busy]} kejadian." if s["hours"][busy] else "")
            if cmd == "recap" and ai.ready():
                text = ai.ask(f"{text}\n\nCatatan:\n{ai.events_text(24)}", "Ringkas keadaan rumah hari ini dalam 4 sampai 5 kalimat bahasa Indonesia, hanya dari data ini. Tanpa format.", urgent=True) or text
            self.say(chat, text, [[("🗂 Kejadian", "events"), ("📋 PDF", "report")], BACK])
        elif cmd == "drive":
            self.say(chat, drive_text(), [[("☁️ Kirim sekarang", "sync"), ("🧹 Rapikan disk", "clean")], [("♻️ Pulihkan catatan", "pulih:ask")], BACK])
        elif cmd == "sync":
            if not vault.on():
                return "Google Drive belum diatur. Isi di aplikasi: Atur > Google Drive."
            vault.state["checked"] = 0.0
            vault.wake.set()
            return "☁️ Pengiriman ke Google Drive dimulai. Kejadian didahulukan, rekaman menyusul."
        elif cmd == "pulih":
            if arg != "yes":
                self.say(chat, "♻️ Ganti catatan kejadian, wajah, plat, dan akun di laptop dengan salinan terakhir dari Google Drive?\nDipakai kalau laptop diganti atau catatannya hilang. Catatan yang sekarang tetap disimpan di laptop.", [[("Ya, pulihkan", "pulih:yes"), ("Batal", "menu")]])
            else:
                day = vault.restore_db()
                db.audit(who, "pulihkan catatan", day)
                from .app import shutdown
                threading.Timer(2, shutdown, (10,)).start()
                return f"♻️ Salinan tanggal {day} dipasang. Server dimulai ulang sekitar satu menit, lalu masuk lagi di aplikasi."
        elif cmd == "clean":
            recorder.clean_disk()
            return f"🧹 Selesai. Sisa disk {shutil.disk_usage(core.DATA).free / 1e9:.1f} GB. File yang sudah aman di Google Drive dihapus sendiri dari laptop."
        elif cmd == "hunt":
            self.say(chat, "🔍 Mencari kamera di Wi-Fi rumah...")
            ok, why = camera.keeper.hunt()
            return ("✅ " if ok else "⚠️ ") + why
        elif cmd == "audit":
            self.say(chat, "📜 Tindakan terakhir:\n" + ("\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(a['at']))} {a['who']}: {a['action']} {a['detail'][:60]}" for a in db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 12")) or "belum ada"), [BACK])
        elif cmd == "audio":
            self.say(chat, f"🎧 Suara kamera {'ikut direkam' if cfg.record_audio else 'tidak direkam'}, dengan peredam bising yang selalu aktif.\nKirim pesan suara ke chat ini untuk bicara lewat speaker kamera.", [[("🎧 Dengar 10 detik", "listen:10")], BACK])
        elif cmd == "hud":
            self.say(chat, "🎯 Kotak deteksi selalu tampil di siaran langsung dan foto kejadian.", [[("🕵️ Lihat sekarang", "analyze")], BACK])
        elif cmd == "ezviz":
            return self.ezviz(arg)
        elif cmd == "help":
            names = dict(COMMANDS)
            by: dict[str, list] = {}
            for c in names:
                by.setdefault(GROUP_OF.get(command(c).partition(":")[0], "lihat"), []).append(f"/{c} {names[c]}")
            if arg in GROUPS:
                self.say(chat, GROUPS[arg] + "\n" + "\n".join(by.get(arg, [])), [[("❔ Kelompok lain", "help")]])
            else:
                self.say(chat, "❔ Cara memakai\nTombol cepat ada di bawah kolom ketik, sisanya di Beranda.\n\n🎙 Kirim pesan suara: diputar di speaker kamera.\n🖼 Kirim foto wajah: disimpan sebagai orang yang dikenal.\n💬 Ketik pertanyaan: dijawab AI.\n\nPilih kelompok untuk melihat perintah ketikannya:",
                         [[(t, f"help:{k}") for k, t in list(GROUPS.items())[i:i + 2]] for i in range(0, len(GROUPS), 2)])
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
            self.say(chat, ai.question(arg) if arg else ("🤖 AI siap. Ketik pertanyaan apa saja, contoh: siapa yang datang semalam?" if ai.ready() else "AI belum diatur. Isi API key di aplikasi: Atur > Asisten AI.") + (f"\nTerakhir dijawab {ai.state['model']}." if ai.state["model"] and not arg else "") + (f"\nKendala terakhir: {ai.last_error or ai.state['switched']}" if (ai.last_error or ai.state["switched"]) and not arg else ""), [[("☰ Menu", "menu")]])
        elif cmd == "reset":
            if arg == "ask":
                self.say(chat, "Kembalikan semua setelan deteksi ke bawaan? Zona, wajah, dan rekaman tidak berubah.", [[("Ya, kembalikan", "reset:yes"), ("Batal", "menu")]])
            elif arg == "yes":
                cfg.update({f.key: f.default for f in core.FIELDS if f.group == "Deteksi"})
                db.audit(who, "setelan deteksi dikembalikan")
                self.say(chat, "Setelan deteksi sudah kembali ke bawaan.", [[("☰ Menu", "menu")]])
        elif cmd == "command":
            self.command_room(chat)
        elif cmd == "inc":
            what, _, rest = arg.partition(":")
            eid, _, value = rest.partition(":")
            if what == "lihat":
                self.incident(chat, komando.view(komando.ensure(eid)))
            elif what == "berkas":
                p = berkas.pdf(eid)
                tg("sendDocument", file=("document", p.name, p.read_bytes()), chat_id=chat, caption="📁 Berkas kejadian: foto, alasan, langkah, riwayat, dan sidik bukti.", reply_markup=keyboard([[("🧭 Kejadian ini", f"inc:lihat:{eid}")], BACK]))
            elif what in ("benar", "palsu", "ambil", "selesai", "langkah", "kunci", "buka"):
                i = komando.act(eid, what, who, value)
                self.incident(chat, i)
            else:
                return None
        elif cmd == "nilai":
            way, _, eid = arg.partition(":")
            if way not in ("benar", "palsu"):
                return None
            s = ketelitian.rate(eid, way == "benar", who)
            return ("👍 Dicatat benar." if way == "benar" else "👎 Dicatat salah. Yang mirip di tempat yang sama akan ditahan.") + f"\n{ketelitian.line(s)}"
        elif cmd == "acc":
            self.say(chat, ketelitian.text() + "\n\n" + "\n".join(f"• {k}: {v}" for k, v in detector.extras().items()), [BACK])
        elif cmd == "find":
            if not arg:
                self.expect(chat, "benda")
                return "Ketik nama benda yang dicari di gambar sekarang, contoh: sepeda"
            self.say(chat, f"🔎 Mencari {arg[:40]}...")
            d = detector.find_object(arg)
            self.say(chat, benda.found_text(d), [[("🔎 Cari benda lain", "find:")], BACK], d["photo"])
        elif cmd == "check":
            self.say(chat, "🩺 Semua bagian sedang dicoba, sampai satu menit. Sirine diuji tanpa bunyi.")
            r = periksa.run()
            fixes = [f"🛠 {time.strftime('%d/%m %H:%M', time.localtime(x['at']))} {x['part']} dipulihkan sendiri, {x['minutes']} menit" for x in pulih.report()["last"]]
            self.say(chat, "\n".join([periksa.text(r), *fixes]), [[("🩺 Periksa lagi", "check"), ("📊 Status", "status")], [("💾 Isi disk", "disk"), ("🧾 Catatan sistem", "log")], BACK])
        elif cmd == "disk":
            self.say(chat, diagnosa.usage_text() + "\n\n" + drive_text() + "\n\nIsi laptop selain CCTV sedang dihitung sampai selesai. Hasilnya dikirim ke sini, bisa sampai 20 menit.")
            diagnosa.scan(lambda text: self.say(chat, text, [[("☁️ Kirim sekarang", "sync"), ("🧹 Rapikan disk", "clean")], BACK]))      # False: hitungan sebelumnya masih jalan dan hasilnya tetap dikirim
        elif cmd == "log":
            tg("sendDocument", file=("document", f"catatan-cctv-{time.strftime('%Y%m%d-%H%M')}.txt", diagnosa.logs().encode()), chat_id=chat, caption="🧾 Catatan sistem. Token dan password sudah dibuang.", reply_markup=keyboard([BACK]))
        elif cmd == "brief":
            self.say(chat, pagi.text(), pagi.buttons() + [BACK])
        elif cmd == "heat":
            days = int(arg) if arg in ("1", "7", "30") else 7
            self.say(chat, ramai.text(days), [[(("✅ " if n == days else "") + t, f"heat:{n}") for n, t in ((1, "Hari ini"), (7, "7 hari"), (30, "30 hari"))], BACK], ramai.jpeg(days))
        elif cmd == "seek":
            if not arg:
                self.expect(chat, "kalimat")
                return "Ketik yang dicari seperti bicara biasa, contoh: motor merah kemarin sore"
            rows, meant = cari.find(arg, 8, smart=True)
            lines = [f"{ {'waspada': '⚠️', 'bahaya': '🚨'}.get(e['level'], '▫️')} {time.strftime('%d/%m %H:%M', time.localtime(e['start']))} {e['who'] or e['label']}" + (f": {e['text']}" if e["text"] else "") for e in rows]
            self.say(chat, f"🔎 {arg[:80]}\n" + (f"Dicari: {meant}\n" if meant else "") + ("\n" + "\n".join(x[:200] for x in lines) if rows else "\nTidak ada yang cocok. Coba kata yang lebih sedikit atau waktu yang lebih luas."),
                     [[(f"🖼 {time.strftime('%d/%m %H:%M', time.localtime(e['start']))}", f"ev:{e['id']}") for e in rows[i:i + 2]] for i in range(0, len(rows), 2)] + [[("🔎 Cari lagi", "seek:")], BACK])
        elif cmd == "who":
            if not arg:
                self.expect(chat, "ciri")
                return "Ketik ciri orangnya, contoh: baju merah topi"
            rows = cari.search(arg, 8)
            self.say(chat, f"🧥 {arg[:60]}: " + (f"{len(rows)} kejadian terbaru\n" + "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(e['start']))} {e['who'] or e['label']}: {describe(e['profile'])}"[:220] for e in rows) if rows else "tidak ada yang cocok. Coba kata yang lebih sedikit."),
                     [[(f"🖼 {time.strftime('%d/%m %H:%M', time.localtime(e['start']))}", f"ev:{e['id']}") for e in rows[i:i + 2]] for i in range(0, len(rows), 2)] + [[("🧥 Cari lagi", "who:")], BACK])
        elif cmd == "tall":
            if arg.isdigit():
                self.wait[str(chat)] = (time.time(), "tinggi", "")
                self.say(chat, "📏 " + detector.measure(float(arg)), [[("📸 Ambil", f"tall:{arg}")], BACK])
            else:
                self.expect(chat, "tinggi")
                done = ciri.calibration()
                self.say(chat, "📏 Ukur tinggi" + (f"\nSudah pernah diukur {time.strftime('%d/%m/%Y', time.localtime(done['when']))}." if done else "") + "\n\nMinta satu orang berdiri tegak di depan kamera, seluruh badannya terlihat. Lalu ketik tingginya dalam cm, contoh: 170\nSesudah itu ia pindah ke tempat kedua.", [BACK])
        elif cmd == "doors":
            v = doors.view()
            lines = [f"• {x['name']}: " + ("belum disimpan keadaan tertutupnya" if not x["shut"] else {True: "terbuka", False: "tertutup", None: "sedang diperiksa"}[x["open"]]) for x in v]
            self.say(chat, "🚪 Pintu dan pagar\n" + ("\n".join(lines) if v else "Belum ada yang ditandai. Buka aplikasi: Atur > Zona di gambar, lalu pilih Pintu atau pagar.") + (f"\n\nDiingatkan bila terbuka lebih dari {cfg.door_minutes} menit." if v and cfg.door_minutes else ""),
                     [[(f"🔒 {x['name'][:18]} sekarang tertutup", f"pintu:tutup:{x['n']}")] for x in v[:4]] + [BACK])
        elif cmd == "pintu":
            way, _, n = arg.partition(":")
            if way in ("tutup", "buka") and n.isdigit():
                if not camera.reader.online():
                    return "Kamera sedang tidak tersambung"
                return "✅ " + doors.save(int(n), way, camera.reader.frame, detector._gray, camera.ptz.at)
            return doors.hush(way)
        elif cmd == "sos":
            if arg == "yes":
                komando.emergency(who)
                return "🆘 Darurat dijalankan: sirine menyala dan semua tujuan notifikasi dikabari."
            self.say(chat, "Jalankan tombol darurat? Sirine menyala dan semua tujuan notifikasi dikabari.\n\n" + komando.contacts_text(), [[("🆘 Ya, darurat", "sos:yes"), ("Batal", "menu")]])
        elif cmd == "contacts":
            self.say(chat, komando.contacts_text() + "\n\nTambah kontak sendiri di aplikasi: Atur > Pusat komando.", [[("🆘 Darurat", "sos:ask"), ("☰ Menu", "menu")]])
        elif cmd == "kpi":
            now = time.time()
            self.say(chat, "📈 Angka kinerja 7 hari\n" + "\n".join({None: "▫️", True: "✅", False: "⚠️"}[k["ok"]] + " " + komando.kpi_line(k) for k in komando.kpi(now - 7 * 86400, now)), [[("🧭 Komando", "command"), ("📋 PDF 7 hari", "report:mingguan")], BACK])
        elif cmd == "weather":
            self.say(chat, cuaca.text(), [[("🔄 Perbarui", "weather:new"), ("🏙 Ganti kota", "city:")], BACK] if arg != "new" else [BACK])
            if arg == "new":
                cuaca.wake.set()
        elif cmd == "city":
            if not arg:
                self.expect(chat, "kota")
                return "Ketik nama kota atau kabupaten rumah, contoh: Bandung"
            cfg.update({"city": arg[:60]})
            try:
                cuaca.refresh()
            except ValueError as e:
                return f"⚠️ {e}"
            self.say(chat, cuaca.text(), [BACK])
        elif cmd == "duty":
            way, _, value = arg.partition(":")
            if way == "on":
                if not value:
                    self.expect(chat, "jaga")
                    return "Ketik nama yang berjaga, contoh: Budi"
                d = komando.start_duty(value)
                return f"👮 {d['who']} mulai berjaga. Ketik /serah saat selesai."
            if way == "off":
                self.say(chat, komando.end_duty(value) if komando.on_duty() else "Tidak ada yang sedang berjaga.", [[("👮 Mulai jaga", "duty:on:"), ("☰ Menu", "menu")]])
            else:
                d = komando.on_duty()
                self.say(chat, f"👮 Yang berjaga: {d['who']}, sejak {time.strftime('%d/%m %H:%M', time.localtime(d['start']))}" if d else "👮 Belum ada yang berjaga.", [[("Ganti" if d else "Mulai jaga", "duty:on:")] + ([("Selesai & serah terima", "duty:off:")] if d else []), BACK])
        elif cmd == "link":
            from .server import base_urls
            code = auth.new_code()
            urls = base_urls()
            self.say(chat, "Tautan masuk sekali pakai, berlaku 10 menit. Jangan diteruskan ke orang lain.\n\n" + "\n\n".join(f"{n}:\n{u}/#kode={code}" for n, u in urls), [[("☰ Menu", "menu")]])
        elif cmd == "apk":
            if not hp.send_apk(str(chat), tg):
                return "File aplikasinya sedang diambil dari GitHub. Coba /aplikasi lagi beberapa menit lagi."
            self.ctx.mid = 0
            return "📲 File aplikasi Android dikirim di atas."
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
        else:
            return None
        return ""

    def command_room(self, chat):
        now = time.time()
        rows, d, env = komando.incidents("buka", 8), komando.on_duty(), komando.state
        known = lambda v, yes, no: "belum diketahui" if v is None else yes if v else no
        bad = [k for k in komando.kpi(now - 7 * 86400, now) if k["ok"] is False]
        lines = ["🧭 Pusat komando", f"Yang berjaga: {d['who'] if d else 'belum ada'}", f"Internet {known(env['net'], 'tersambung', 'terputus')}, listrik laptop {known(env['power'], 'terhubung', 'padam')}" + (f", baterai {env['battery']}%" if env["battery"] is not None else ""),
                 "Kejadian terbuka:" if rows else "Tidak ada kejadian yang menunggu."]
        lines += [f"{DOT[i['urgency']]} {time.strftime('%d/%m %H:%M', time.localtime(i['opened']))} {i['event']['who'] or i['event']['label']}: {i['status_label'].lower()}" for i in rows]
        lines += ["Di bawah sasaran: " + ", ".join(k["label"].lower() for k in bad)] if bad else []
        self.say(chat, "\n".join(lines), [[(f"{DOT[i['urgency']]} {time.strftime('%H:%M', time.localtime(i['opened']))} {i['event']['label']}"[:40], f"inc:lihat:{i['id']}")] for i in rows] + [[("📈 Kinerja", "kpi"), ("👮 Jaga", "duty"), ("🆘 Darurat", "sos:ask")], BACK])

    def incident(self, chat, i: dict):
        """Satu berkas kejadian dengan tombol langkah berikutnya."""
        e, eid = i["event"], i["id"]
        text = "\n".join([f"{DOT[i['urgency']]} {i['type_label']} · {i['urgency_label']}", f"{e['who'] or e['label']}, {time.strftime('%d/%m %H:%M:%S', time.localtime(i['opened']))}", *(["Alasan: " + ", ".join(e["reasons"])] if e["reasons"] else []),
                          f"Status: {i['status_label']}" + (f", oleh {i['officer']}" if i["officer"] else ""), *(["🔒 Bukti dikunci"] if i["locked"] else []), "", "Riwayat:", *(f"{time.strftime('%H:%M', time.localtime(t))} {w}: {n}" for t, w, n in i["log"][-5:])])
        if i["status"] in komando.OPEN:
            keys = [[("✅ Benar", f"inc:benar:{eid}"), ("❌ Alarm palsu", f"inc:palsu:{eid}")]] if i["status"] == "baru" else [[("🏁 Selesai", f"inc:selesai:{eid}"), ("❌ Alarm palsu", f"inc:palsu:{eid}")]]
            keys += [[(("✅ " if s["done"] else "⬜ ") + s["text"], f"inc:langkah:{eid}:{n}")] for n, s in enumerate(i["sop"])]
        else:
            keys = [[("↩️ Buka lagi", f"inc:buka:{eid}")]]
        last = [] if i["locked"] or not e["photo"] else [("🔒 Kunci bukti", f"inc:kunci:{eid}")]
        keys += [[("📁 Berkas PDF", f"inc:berkas:{eid}")] + ([("🎬 Klip", f"clip:{eid}")] if e["clip"] else []), last + [("🧭 Komando", "command")], BACK]
        self.say(chat, text, keys)

    @staticmethod
    def ezviz(arg: str) -> str:
        word, _, rest = arg.partition(" ")
        if word == "set" and len(rest.split()) >= 2:
            acc, pw, *reg = rest.split()
            cfg.update({"ezviz_account": acc, "ezviz_password": pw, **({"ezviz_region": {"id": "apiisgp.ezvizlife.com", "eu": "apiieu.ezvizlife.com", "us": "apiius.ezvizlife.com"}.get(reg[0], reg[0])} if reg else {})})
            return "Akun EZVIZ tersimpan. Coba tombol Lampu. Pesan berisi password tadi sudah saya coba hapus dari chat."
        if word in ("lampu", "light"):
            return camera.light(rest.strip().lower() in ON)[1]
        if word in ("diam", "mute", "senyap", "beep") or (word == "sirine" and rest.strip().lower() in OFF):
            return camera.ezviz.quiet()[1]
        if word == "otp":
            return "Kode OTP belum bisa dipakai. Matikan verifikasi dua langkah di aplikasi EZVIZ."
        return f"Akun EZVIZ {'sudah diisi' if cfg.ezviz_account else 'belum diisi'}. Dipakai untuk lampu dan mematikan bunyi TIT.\nIsi di aplikasi: Atur > Gerak kamera.\nPerintah: /ezviz lampu on, /ezviz lampu off, /ezviz diam"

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
        self.say(chat, (f"🕵️ Analisa {time.strftime('%d/%m %H:%M:%S')}\n" + ("\n".join(lines) or "Tidak ada orang, kendaraan, atau hewan yang terlihat."))[:1000], [[("🔄 Ulangi", "analyze"), ("🚨 Sirine", "siren:ask")]], d["photo"])

    def voice(self, chat, file_id: str):
        path = tg("getFile", file_id=file_id)["result"]["file_path"]
        raw = alerts.http(f"https://api.telegram.org/file/bot{cfg.telegram_token}/{urllib.parse.quote(path)}", timeout=60)
        ok, msg = camera.hub.play(camera.publish_sound(camera.to_wav(raw)))
        self.say(chat, ("🔊 " if ok else "⚠️ ") + msg, [[("🎧 Dengar jawabannya", "listen:10"), ("☰ Menu", "menu")]])

    def face(self, chat, file_id: str, name: str):
        path = tg("getFile", file_id=file_id)["result"]["file_path"]
        raw = alerts.http(f"https://api.telegram.org/file/bot{cfg.telegram_token}/{urllib.parse.quote(path)}", timeout=60)
        self.say(chat, detector.faces.add(name, raw)[1], [[("👪 Keluarga", "faces"), ("☰ Menu", "menu")]])

    def handle(self, u: dict):
        cb, msg = u.get("callback_query"), u.get("message")
        chat = ((cb or {}).get("message") or msg or {}).get("chat", {}).get("id")
        if chat is None:
            return
        user = (cb or msg).get("from") or {}
        m = (cb or {}).get("message") or {}
        own = bool(m.get("message_id")) and self._own(chat, m["message_id"])
        self.ctx.mid, self.ctx.photo, self.ctx.group = (m["message_id"] if own else 0), bool(m.get("photo")), ""
        who = f"telegram:{user.get('first_name', '?')}"[:60]
        if not self.allowed(chat):
            # Dijawab paling sering sekali sejam per chat, supaya pemilik tahu sebabnya dan orang lain tidak bisa membanjiri.
            if msg and (msg.get("text") or "").startswith("/") and time.time() - self.told.get(chat, 0) > 3600 and len(self.told) < 50:
                self.told[chat] = time.time()
                log.warning("Perintah Telegram dari chat %s ditolak karena bukan chat yang terdaftar", chat)
                aktivitas.add(str(user.get("first_name", "?")), f"bot Telegram, chat {chat}", "Orang tak terdaftar mencoba bot", msg["text"][:60], "ditolak")
                self.say(chat, f"Chat ini belum terdaftar, jadi perintahnya tidak dijalankan.\nID chat ini: {chat}\nKalau ini HP pemilik CCTV, isi di aplikasi: Atur > Notifikasi > ID chat Telegram.")
            return
        self.ctx.said = ""
        try:
            self._handle(chat, cb, msg, who)
        except Exception as e:
            log.warning("Perintah Telegram gagal: %s", e)
            try:
                self.say(chat, f"⚠️ Belum berhasil: {mask(e)[:200] or 'tidak ada jawaban, coba lagi sebentar'}", [BACK])
            except Exception:
                pass
        if str(chat) != cfg.telegram_chat.split(",")[0].strip():      # chat utama sudah melihatnya langsung, yang lain dilaporkan ke sana
            aktivitas.add(who.partition(":")[2], "bot Telegram, chat lain", "Memakai bot", self._typed(cb, msg), self.ctx.said[:600])

    @staticmethod
    def _typed(cb: dict | None, msg: dict | None) -> str:
        if cb:
            keys = (((cb.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard")) or []
            return "tombol " + next((b["text"] for row in keys for b in row if b.get("callback_data") == cb.get("data")), cb.get("data", ""))
        t = (msg.get("text") or msg.get("caption") or "").strip()
        if t.lower().startswith("/ezviz"):
            return "/ezviz " + aktivitas.HIDDEN
        return t[:300] or next((n for k, n in (("voice", "pesan suara"), ("audio", "pesan suara"), ("video_note", "pesan suara"), ("photo", "foto"), ("document", "file")) if k in msg), "pesan lain")

    def _handle(self, chat, cb: dict | None, msg: dict | None, who: str):
        if cb:
            try:
                tg("answerCallbackQuery", callback_query_id=cb["id"], text="⏳ Diproses...")
            except urllib.error.HTTPError as e:
                if e.code == 400:  # ditekan saat laptop mati: sirine atau gerak kamera tidak boleh menyusul berjam-jam kemudian
                    return self.say(chat, "Tombol tadi ditekan saat laptop tidak tersambung, jadi tidak dijalankan. Tekan lagi kalau masih perlu.", home_keys())
            except Exception:
                pass
            self.wait.pop(str(chat), None)
            self.reply(chat, self.act(chat, cb.get("data", ""), who))
            return
        voice = msg.get("voice") or msg.get("audio") or msg.get("video_note")
        text = (msg.get("text") or "").strip()
        picture = (msg["photo"][-1] if msg.get("photo") else None) or (msg.get("document") if str((msg.get("document") or {}).get("mime_type", "")).startswith("image/") else None)
        asked, what, value = self.wait.pop(str(chat), (0, "", ""))
        if voice:
            self.say(chat, "🎙 Diteruskan ke speaker kamera...")
            self.voice(chat, voice["file_id"])
        elif picture:
            name = (msg.get("caption") or "").strip()
            name = name[6:].strip() if name.lower().startswith("wajah ") else name
            if name:
                self.face(chat, picture["file_id"], name)
            else:
                self.expect(chat, "wajah", picture["file_id"])
                self.say(chat, "Siapa nama orang di foto ini? Ketik namanya untuk disimpan sebagai orang yang dikenal.", [[("Batal", "menu")]])
        elif text in QUICK_KEYS:
            self.reply(chat, self.act(chat, QUICK_KEYS[text], who))
        elif text.split("@")[0].lower() == "/start":
            self.quick_keys(chat, f"👋 CCTV versi {VERSION} siap. Tombol cepat ada di bawah kolom ketik.")
            self.home(chat)
        elif text.startswith("/"):
            if text.lower().startswith("/ezviz set"):
                try:
                    tg("deleteMessage", chat_id=chat, message_id=msg.get("message_id"))  # berisi password
                except Exception:
                    pass
            self.reply(chat, self.act(chat, command(text), who))
        elif text and what and time.time() - asked < 300:
            if what == "wajah":
                self.face(chat, value, text)
            elif what == "tinggi":
                cm = "".join(c for c in text.split(",")[0].split(".")[0] if c.isdigit())
                self.reply(chat, self.act(chat, f"tall:{cm}" if cm else "tall", who))
            else:
                self.reply(chat, self.act(chat, {"kota": "city:", "jaga": "duty:on:", "benda": "find:", "ciri": "who:", "kalimat": "seek:"}.get(what, "savepos:") + text, who))
        elif text and len(text.split()) <= 2 and command(text) and text.split()[0].lower() not in ("ai", "orang", "normal"):
            self.reply(chat, self.act(chat, command(text), who))  # "foto" atau "lampu mati" tanpa garis miring
        elif text:
            if ai.ready():
                self.say(chat, ai.question(text), [[("☰ Menu", "menu")]])
            else:
                self.say(chat, "Asisten AI belum diatur, jadi pertanyaan belum bisa dijawab. Isi API key di aplikasi: Atur > Asisten AI. Perintah lain ada di tombol ini:", home_keys())
        elif any(k in msg for k in ("sticker", "video", "document", "location", "contact", "animation", "poll", "dice", "venue")):
            self.say(chat, "Jenis pesan ini tidak dipakai CCTV. Yang bisa: pesan suara untuk speaker kamera, foto wajah untuk orang yang dikenal, teks untuk bertanya, atau tombol ini:", home_keys())

    def reply(self, chat, note: str | None):
        """Setiap tombol dan perintah selalu dijawab, dan tombol kelompoknya tetap tampil."""
        g = getattr(self.ctx, "group", "")
        if note is None:
            self.ctx.group = ""
            self.say(chat, "Perintah atau tombol ini tidak dikenal. Pilih dari sini:", home_keys())
        elif note:
            self.say(chat, note, group_keys(g) if g else home_keys())

    def next_offset(self) -> int:
        """Sesudah sekitar seminggu tanpa pesan, Telegram boleh memulai urutan baru yang lebih kecil. Urutan lama akan membuat bot tuli selamanya."""
        return 0 if time.time() - self.got > QUIET else self.offset

    def remember(self, offset: int, got: bool = False):
        """Urutan perintah disimpan, supaya perintah seperti mulai ulang tidak dijalankan lagi sesudah server menyala."""
        self.offset, self._noted = offset, time.time()
        self.got = time.time() if got else self.got
        try:
            db.set_meta("bot_urutan", f"{cfg.telegram_token.split(':')[0]}:{offset}:{time.time()}:{self.got}")
        except sqlite3.Error as e:
            log.warning("Urutan perintah bot belum tersimpan: %s", e)

    def recall(self):
        who, _, rest = (db.meta("bot_urutan") or "").partition(":")
        offset, at, got = (rest.split(":") + ["", "", ""])[:3]
        mine = who == cfg.telegram_token.split(":")[0] and offset.isdigit()
        self.got = float(got or time.time()) if mine else time.time()
        self.offset = int(offset) if mine else 0
        self.offset = self.next_offset()
        self.stale = bool(mine) and time.time() - float(at or 0) > 300

    def loop(self, stop: threading.Event):
        token = shown = ""
        while not stop.is_set():
            if not cfg.telegram_token:
                stop.wait(5)
                continue
            try:
                if token != cfg.telegram_token:
                    tg("deleteWebhook")  # webhook yang tertinggal membuat Telegram tidak pernah memberi perintah ke sini
                    tg("setMyCommands", commands=[{"command": c, "description": d} for c, d in COMMANDS if c in MAIN])
                    self.recall()
                    token = cfg.telegram_token
                try:
                    self.welcome()
                except OSError as e:   # chat salah atau bot diblokir tidak boleh menghentikan penerimaan perintah
                    log.warning("Salam versi baru belum terkirim: %s", mask(e)[:120])
                    if getattr(e, "code", 0) in (400, 403):
                        db.set_meta("bot_versi", VERSION)
                hp.offer_soon()
                b = live_button()
                if b and b["web_app"]["url"] != shown:  # tombol Live di samping kolom ketik, mengikuti link yang berubah
                    shown = b["web_app"]["url"]
                    try:
                        tg("setChatMenuButton", menu_button={"type": "web_app", "text": "Live", "web_app": b["web_app"]})
                    except Exception as e:
                        log.info("Tombol Live Telegram belum terpasang: %s", mask(e)[:120])
                body = {"offset": self.next_offset(), "timeout": 30, "limit": 20, "allowed_updates": ["message", "callback_query"]}
                r = json.loads(alerts.http(f"https://api.telegram.org/bot{cfg.telegram_token}/getUpdates", body, timeout=45))
                old = self.stale or 0 < state["ok"] < time.time() - 300
                state.update(ok=time.time(), error="")
                self.stale, late = False, None
                if r["result"] or time.time() - self._noted > 60:
                    self.remember(r["result"][-1]["update_id"] + 1 if r["result"] else self.offset, bool(r["result"]))
                for u in r["result"]:
                    if old and u.get("callback_query"):
                        late = ((u["callback_query"].get("message") or {}).get("chat") or {}).get("id")
                        continue
                    at = (u.get("message") or {}).get("date") or 0
                    if at and time.time() - at > 300:  # perintah yang menumpuk saat laptop mati tidak dijalankan belakangan
                        late = (u["message"].get("chat") or {}).get("id")
                        continue
                    threading.Thread(target=self.handle, args=(u,), daemon=True).start()
                    time.sleep(0.1)
                if late is not None and self.allowed(late):
                    self.say(late, "Laptop baru tersambung lagi. Perintah yang dikirim saat itu mati tidak dijalankan, kirim lagi kalau masih perlu.", home_keys())
            except Exception as e:
                text = {"409": "Bot ini juga sedang dipakai program lain, jadi perintah bisa tidak terjawab", "401": "Token bot Telegram salah"}.get(str(getattr(e, "code", "")), mask(e)[:160])
                if text != state["error"]:
                    log.warning("Bot Telegram: %s", text)
                state["error"] = text
                stop.wait(30 if "Token" in text else 6)


bot = Bot()
