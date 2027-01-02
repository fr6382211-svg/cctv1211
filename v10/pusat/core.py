"""Folder kerja, catatan log, dan pengaturan. Semua pengaturan dijelaskan di satu daftar (FIELDS),
dan halaman Atur di aplikasi dibuat otomatis dari daftar itu."""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any

HOME = pathlib.Path(os.getenv("SATPAM_HOME") or pathlib.Path(__file__).resolve().parents[2])
ENV_FILE = pathlib.Path(os.getenv("V10_ENV_FILE") or HOME / ".env")
WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

log = logging.getLogger("satpam")


def read_env_file(path: pathlib.Path = ENV_FILE) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    except OSError:
        return out
    for line in lines:
        key, sep, val = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            out[key.strip()] = val.strip().strip("\"'")
    return out


def _data_dir() -> pathlib.Path:
    old = read_env_file()
    raw = os.getenv("V10_DATA_DIR") or old.get("V10_DATA_DIR") or os.getenv("DATA_DIR") or old.get("DATA_DIR") or "data"
    p = pathlib.Path(raw)
    return p if p.is_absolute() else (HOME / p).resolve()


OLD_DATA = _data_dir()          # data sistem lama: hanya dibaca
DATA = OLD_DATA / "satpam"      # data sistem baru
MEDIA = DATA / "media"          # foto & klip kejadian
RECORDINGS = DATA / "rekaman"
TMP = DATA / "tmp"


def setup_dirs():
    for d in (DATA, MEDIA, RECORDINGS, TMP):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            if not d.is_dir():
                raise


def make_room(data: pathlib.Path, need: float = 300e6, free=None):
    """Disk yang benar-benar penuh membuat catatan tidak bisa dibuka dan server tidak pernah menyala.
    Yang dibuang: file sementara dan gambar timelapse dulu, baru rekaman tertua. Foto, klip, dan catatan tidak disentuh."""
    free = free or (lambda: shutil.disk_usage(data).free)
    try:
        if free() >= need:
            return
        old = sorted((data / "rekaman").glob("*.*"), key=lambda p: p.name)
        for p in [*(data / "tmp").glob("*"), *(data / "kilat").glob("*/*"), *old[:-1]]:
            if free() >= need * (1 if p.parent.name != "rekaman" else 1.5):
                return
            try:
                p.unlink()
            except OSError:
                continue
    except OSError:
        return


def move(src: pathlib.Path, dest: pathlib.Path, wait: float = 1.0):
    """Ganti nama file atau folder. Antivirus Windows bisa menahan file yang baru ditulis selama beberapa detik."""
    for attempt in range(8):
        try:
            src.replace(dest)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(wait)


def setup_logging(name: str):
    setup_dirs()
    h = logging.handlers.RotatingFileHandler(DATA / f"{name}.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    h.addFilter(_MaskSecrets())
    log.addHandler(h)
    if sys.stderr:
        s = logging.StreamHandler()
        s.addFilter(_MaskSecrets())
        log.addHandler(s)
    log.setLevel(logging.INFO)


_SECRET_RE = [
    (re.compile(r"(rtsp://[^:/@\s]+:)[^@\s]+@"), r"\1***@"),
    (re.compile(r"(api\.telegram\.org/(?:file/)?bot)[^/\s]+"), r"\1***"),
    (re.compile(r"(discord(?:app)?\.com/api/webhooks/\d+/)[\w-]+"), r"\1***"),
]


def mask(text: Any) -> str:
    """Buang password & token dari teks sebelum masuk log atau layar."""
    s = str(text)
    for rx, rep in _SECRET_RE:
        s = rx.sub(rep, s)
    return s


class _MaskSecrets(logging.Filter):
    def filter(self, record):
        record.msg, record.args = mask(record.getMessage()), ()
        return True


def atomic_write(path: pathlib.Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(5):  # antivirus Windows kadang menahan file sebentar
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)
    finally:
        pathlib.Path(tmp).unlink(missing_ok=True)


def try_write(path: pathlib.Path, data: bytes) -> bool:
    """Untuk foto kejadian: disk penuh tidak boleh ikut menghilangkan kabarnya."""
    try:
        atomic_write(path, data)
        return True
    except OSError as e:
        log.error("%s belum bisa disimpan: %s", path.name, e)
        return False


def wipe(path: pathlib.Path):
    """Hapus bila bisa. File yang sedang ditahan program lain dilewati."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def find_tool(name: str) -> str:
    """Cari program bantu (ffmpeg, go2rtc, cloudflared) di folder proyek, PATH, lalu lokasi umum Windows."""
    exe = f"{name}.exe" if WINDOWS else name
    override = os.getenv(f"SATPAM_{name.upper()}")
    spots = [override and pathlib.Path(override), HOME / exe, DATA / exe, HOME / "ffmpeg" / "bin" / exe, HOME / "ffmpeg" / exe]
    for p in spots:
        if p and p.is_file():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    if WINDOWS:
        local = pathlib.Path(os.getenv("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local")
        for p in (pathlib.Path(rf"C:\{name}\bin\{exe}"), pathlib.Path(rf"C:\Program Files\{name}\bin\{exe}"),
                  local / "Microsoft" / "WinGet" / "Links" / exe):
            if p.is_file():
                return str(p)
        pk = local / "Microsoft" / "WinGet" / "Packages"
        if name == "ffmpeg" and pk.is_dir():
            for p in pk.glob("Gyan.FFmpeg*/**/ffmpeg.exe"):
                return str(p)
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass
    return ""


def run(cmd: list, timeout: float = 60, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], capture_output=True, stdin=subprocess.DEVNULL,
                          timeout=timeout, creationflags=NO_WINDOW, **kw)


def hhmm(raw: Any, default: str = "") -> str:
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{1,2})\s*", str(raw or ""))
    if not m:
        return default
    h, mi = int(m[1]), int(m[2])
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else ("23:59" if h == 24 else default)


def in_window(start: str, end: str, now: str | None = None) -> bool:
    if not start or not end or start == end:
        return False
    cur = now or time.strftime("%H:%M")
    return start <= cur < end if start < end else (cur >= start or cur < end)


# --------------------------------------------------------------------------- pengaturan
@dataclass(frozen=True)
class Field:
    key: str
    kind: str            # text | secret | bool | int | float | time | choice | json
    default: Any
    group: str
    label: str
    help: str = ""
    env: str = ""        # nama lama di .env untuk pemindahan otomatis
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()
    restart: bool = False


F = Field
FIELDS: tuple[Field, ...] = (
    F("rtsp_url", "secret", "", "Kamera", "Alamat kamera (RTSP)", "Bisa diisi otomatis lewat tombol Cari kamera.", "RTSP_URL"),
    F("camera_name", "text", "Kamera utama", "Kamera", "Nama kamera", "", "CAMERA_ID"),
    F("web_port", "int", 8000, "Kamera", "Port aplikasi", "", "V10_PORT", 1024, 65000, restart=True),

    F("detect_person", "bool", True, "Deteksi", "Deteksi orang"),
    F("detect_vehicle", "bool", True, "Deteksi", "Deteksi kendaraan"),
    F("detect_animal", "bool", True, "Deteksi", "Deteksi hewan"),
    F("notify_motion", "bool", True, "Deteksi", "Catat gerakan lain", "Gerakan yang bukan orang, kendaraan, atau hewan.", "MOTION_NOTIFY_ALL"),
    F("confidence", "float", 0.5, "Deteksi", "Tingkat yakin minimum", "Lebih tinggi berarti lebih sedikit salah lapor.", "CONF", 0.25, 0.9),
    F("motion_area", "float", 0.35, "Deteksi", "Gerakan terkecil (% gambar)", "", "MOTION_MIN_AREA_PCT", 0.05, 15),
    F("loiter_seconds", "int", 20, "Deteksi", "Batas mondar-mandir (detik)", "", "LOITER_SECONDS", 5, 600),
    F("night_start", "time", "22:00", "Deteksi", "Jam rawan mulai", "Orang yang muncul di jam rawan ditandai waspada.", "SUSPICIOUS_START"),
    F("night_end", "time", "05:00", "Deteksi", "Jam rawan selesai", "", "SUSPICIOUS_END"),
    F("read_plates", "bool", True, "Deteksi", "Baca plat nomor", "", "PLATE_OCR_ENABLED"),
    F("detect_fall", "bool", True, "Deteksi", "Deteksi orang jatuh", "Dihitung bila orang yang tadinya berdiri terbaring beberapa detik."),
    F("detect_item", "bool", True, "Deteksi", "Deteksi benda berbahaya", "Pisau, gunting, dan tongkat yang terlihat di tangan orang. Benda kecil atau jauh bisa terlewat."),
    F("vehicle_seconds", "int", 20, "Deteksi", "Lama di dekat kendaraan parkir (detik)", "Lapor bila orang tak dikenal berada di dekat motor atau mobil parkir selama ini. 0 berarti mati.", "", 0, 600),
    F("detect_run", "bool", True, "Deteksi", "Deteksi orang berlari", "Ditandai waspada hanya pada jam rawan."),
    F("detect_bag", "bool", True, "Deteksi", "Deteksi barang tertinggal", "Tas, ransel, atau koper yang ditinggal pemiliknya."),
    F("bag_seconds", "int", 60, "Deteksi", "Barang dianggap tertinggal setelah (detik)", "", "", 20, 3600),
    F("crowd", "int", 5, "Deteksi", "Ramai mulai dari (orang)", "0 berarti mati.", "", 0, 30),
    F("detect_parked", "bool", True, "Deteksi", "Jaga kendaraan parkir", "Lapor bila motor atau mobil yang sudah parkir berpindah."),
    F("detect_tamper", "bool", True, "Deteksi", "Deteksi kamera ditutup"),
    F("night_light", "bool", True, "Deteksi", "Lampu kamera menyala saat ada orang di jam rawan", "Mati lagi setelah kejadian selesai."),
    F("park_seconds", "int", 60, "Deteksi", "Batas berhenti di zona dilarang parkir (detik)", "Zonanya digambar di Zona di gambar.", "", 10, 3600),
    F("detect_fire", "bool", True, "Deteksi", "Deteksi indikasi api (percobaan)", "Mencari nyala oranye yang berkedip di satu tempat. Hanya saat gambar berwarna. Bukan pengganti alarm asap."),
    F("detect_odd", "bool", True, "Deteksi", "Tandai orang di jam yang biasanya sepi", "Mulai bekerja setelah ada catatan 7 hari."),
    F("double_check", "bool", True, "Deteksi", "Periksa dua kali", "Temuan model kecil diperiksa lagi oleh model yang lebih teliti sebelum dikirim. Berhenti sendiri bila laptop tidak kuat."),
    F("zoom_far", "bool", True, "Deteksi", "Periksa benda jauh lebih dekat", "Gerakan kecil di kejauhan dilihat lagi dengan pembesaran. Berhenti sendiri bila laptop tidak kuat."),
    F("detect_look", "bool", True, "Deteksi", "Ciri pakaian lengkap", "Lengan, motif, topi, helm, jaket, dan kacamata. Warna tidak dibaca saat gambar malam hitam putih."),
    F("detect_age", "bool", True, "Deteksi", "Perkiraan kelompok umur", "Hanya bila wajah jelas dan dekat. Perkiraan, bukan bukti."),
    F("detect_gesture", "bool", True, "Deteksi", "Gerak-gerik", "Menoleh berkali-kali, memegang pintu atau kendaraan, bersembunyi, dan mengikuti orang lain."),
    F("detect_trial", "bool", True, "Deteksi", "Gerak-gerik percobaan", "Memanjat, mengintip, dan berkelahi. Masih bisa salah, jadi tidak membunyikan sirine."),
    F("detect_again", "bool", True, "Deteksi", "Orang yang muncul berkali-kali", "Tandai orang tak dikenal dengan pakaian mirip yang muncul tiga kali atau lebih dalam sehari."),
    F("detect_sound", "bool", True, "Deteksi", "Deteksi suara", "Kaca pecah, teriakan, alarm, tangisan, dan gonggongan dari mikrofon kamera."),
    F("detect_package", "bool", True, "Deteksi", "Paket ditaruh atau diambil"),
    F("door_minutes", "int", 10, "Deteksi", "Pintu atau pagar terbuka terlalu lama (menit)", "Tandai tempatnya di Zona di gambar. 0 berarti mati.", "", 0, 720),
    F("zones", "json", [], "", "Zona"),

    F("night_siaga", "bool", False, "Siaga", "Langsung siaga di jam rawan", "Orang tak dikenal yang muncul di jam rawan membunyikan sirine walau mode Normal."),
    F("arm_schedule", "bool", False, "Siaga", "Siaga otomatis sesuai jam"),
    F("arm_start", "time", "22:00", "Siaga", "Siaga mulai"),
    F("arm_end", "time", "05:00", "Siaga", "Siaga selesai"),
    F("siren_auto", "bool", True, "Siaga", "Sirine otomatis saat siaga", "Berbunyi bila ada orang yang tidak dikenal.", "SIREN_AUTO_ENABLED"),
    F("siren_camera", "bool", True, "Siaga", "Bunyikan speaker kamera", "", "SIREN_PUSH_CAMERA"),
    F("siren_laptop", "bool", True, "Siaga", "Bunyikan speaker laptop", "", "SIREN_PLAY_SERVER"),
    F("siren_light", "bool", True, "Siaga", "Nyalakan lampu kamera saat sirine", "", "SIREN_LIGHT_AUTO"),
    F("siren_seconds", "int", 60, "Siaga", "Lama sirine (detik)", "Dipakai bila pilihan di bawah dimatikan.", "", 10, 600),
    F("siren_hold", "bool", True, "Siaga", "Sirine terus sampai dimatikan", "Berbunyi tanpa henti sampai admin menekan Matikan."),
    F("ezviz_quiet", "bool", True, "Siaga", "Matikan bunyi TIT bawaan kamera", "Butuh akun EZVIZ."),

    F("telegram_token", "secret", "", "Notifikasi", "Token bot Telegram", "", "TELEGRAM_TOKEN"),
    F("telegram_chat", "text", "", "Notifikasi", "ID chat Telegram", "Hanya chat ini yang boleh memberi perintah.", "TELEGRAM_CHAT_ID"),
    F("discord_webhook", "secret", "", "Notifikasi", "Webhook Discord", "", "DISCORD_WEBHOOK_URL"),
    F("fonnte_token", "secret", "", "Notifikasi", "Token Fonnte (WhatsApp)", "", "FONNTE_TOKEN"),
    F("wa_target", "text", "", "Notifikasi", "Nomor WhatsApp tujuan", "", "WA_TARGET"),
    F("notify_cooldown", "int", 60, "Notifikasi", "Jeda notifikasi sejenis (detik)", "Kejadian waspada dan bahaya selalu dikirim.", "NOTIFY_COOLDOWN", 0, 3600),
    F("quiet_start", "time", "", "Notifikasi", "Jam tenang mulai", "Hanya kejadian waspada dan bahaya yang dikirim.", "QUIET_START"),
    F("quiet_end", "time", "", "Notifikasi", "Jam tenang selesai", "", "QUIET_END"),
    F("daily_report", "bool", True, "Notifikasi", "Laporan harian PDF", "", "DAILY_REPORT_ENABLED"),
    F("morning_brief", "bool", True, "Notifikasi", "Kabar pagi", "Kejadian semalam, kondisi kamera, sisa Drive, dan cuaca. Bila laporan PDF harian menyala, keduanya jadi satu pesan."),
    F("report_time", "time", "06:00", "Notifikasi", "Jam laporan dan kabar pagi", "", "DAILY_REPORT_TIME"),

    F("daily_check", "bool", True, "Notifikasi", "Periksa diri harian", "Kamera, suara, sirine, Telegram, Discord, dan Drive dicoba tiap hari. Sirine dicoba tanpa bunyi. Yang gagal dipulihkan dulu, lalu dikabarkan."),
    F("check_time", "time", "05:30", "Notifikasi", "Jam periksa diri"),
    F("weekly_report", "bool", True, "Notifikasi", "Laporan mingguan dan bulanan PDF", "Dikirim tiap Senin dan tanggal 1."),

    F("city", "text", "", "Pusat komando", "Kota atau kecamatan rumah", "Untuk cuaca dan gempa. Hanya nama ini yang dikirim ke layanan cuaca Open-Meteo."),
    F("weather_alert", "bool", True, "Pusat komando", "Peringatan hujan lebat dan angin kencang"),
    F("quake_km", "int", 300, "Pusat komando", "Peringatan gempa dalam radius (km)", "Data BMKG. 0 berarti mati.", "", 0, 2000),
    F("escalate_minutes", "int", 5, "Pusat komando", "Ingatkan lagi bila belum diperiksa (menit)", "Untuk kejadian tinggi dan kritis, paling banyak dua kali. 0 berarti mati.", "", 0, 120),
    F("contacts", "text", "", "Pusat komando", "Kontak darurat tambahan", "Contoh: Pak RT 08123456789, Satpam 08129876543"),

    F("record", "bool", True, "Rekaman", "Rekam 24 jam"),
    F("record_audio", "bool", True, "Rekaman", "Rekam suara"),
    F("segment_seconds", "int", 60, "Rekaman", "Panjang tiap file (detik)", "", "SEGMENT_SECONDS", 60, 1800),
    F("keep_days", "int", 0, "Rekaman", "Simpan rekaman (hari)", "0 berarti disimpan sampai tempatnya hampir penuh.", "", 0, 365),
    F("keep_event_days", "int", 90, "Rekaman", "Simpan foto & klip kejadian (hari)", "", "", 7, 3650),
    F("min_free_gb", "float", 5.0, "Rekaman", "Sisa disk minimum (GB)", "Rekaman terlama dihapus bila sisa disk di bawah ini.", "MIN_FREE_GB", 1, 500),

    F("gdrive_mode", "choice", "semua", "Google Drive", "Yang disimpan di Google Drive", "", "", choices=(("mati", "Mati"), ("kejadian", "Kejadian dan laporan"), ("semua", "Kejadian, laporan, dan rekaman 24 jam"))),
    F("gdrive_client_id", "text", "", "Google Drive", "Google Client ID", "", "GDRIVE_CLIENT_ID"),
    F("gdrive_client_secret", "secret", "", "Google Drive", "Google Client Secret", "", "GDRIVE_CLIENT_SECRET"),
    F("gdrive_refresh_token", "secret", "", "Google Drive", "Google Refresh Token", "", "GDRIVE_REFRESH_TOKEN"),
    F("gdrive_folder", "text", "CCTV-Satpam", "Google Drive", "Nama folder Drive", "", "GDRIVE_FOLDER_NAME"),
    F("gdrive_folder_id", "text", "", "Google Drive", "ID folder Drive (opsional)", "", "GDRIVE_FOLDER_ID"),
    F("delete_after_upload", "bool", True, "Google Drive", "Simpan hanya di Drive", "File di laptop dihapus setelah isinya terbukti sama dengan yang di Drive.", "GDRIVE_DELETE_LOCAL_AFTER_UPLOAD"),
    F("drive_reserve_gb", "float", 2.0, "Google Drive", "Sisakan tempat kosong di Drive (GB)", "Bila kurang dari ini, rekaman biasa yang paling lama dihapus. Kejadian tetap disimpan.", "", 0.5, 500),
    F("wait_gb", "float", 20.0, "Google Drive", "Tempat tunggu di laptop (GB)", "Dipakai saat internet mati. Bila penuh, rekaman biasa yang paling lama dihapus.", "", 1, 2000),
    F("r2_endpoint", "text", "", "Cadangan", "Cloudflare R2 endpoint", "", "R2_ENDPOINT"),
    F("r2_bucket", "text", "", "Cadangan", "R2 bucket", "", "R2_BUCKET"),
    F("r2_key_id", "secret", "", "Cadangan", "R2 access key", "", "R2_ACCESS_KEY_ID"),
    F("r2_secret", "secret", "", "Cadangan", "R2 secret key", "", "R2_SECRET_ACCESS_KEY"),
    F("r2_quota_gb", "float", 10.0, "Cadangan", "Batas isi R2 (GB)", "", "R2_QUOTA_GB", 1, 10000),

    F("patrol", "bool", True, "Gerak kamera", "Putaran 180° otomatis", "Kamera menyapu kiri dan kanan, mengirim videonya, lalu kembali ke posisi semula.", "SWEEP_180_ENABLED"),
    F("patrol_minutes", "int", 45, "Gerak kamera", "Jeda putaran (menit)", "", "SWEEP_180_INTERVAL_MIN", 5, 720),
    F("patrol_turn", "float", 2.6, "Gerak kamera", "Lama menengok (detik)", "", "SWEEP_180_HALF_SEC", 0.3, 8),
    F("patrol_follow", "bool", True, "Gerak kamera", "Ikuti orang saat putaran", "Kamera berhenti bila melihat orang, mengikutinya paling lama satu menit, lalu kembali ke posisi utama."),
    F("ptz_speed", "float", 0.45, "Gerak kamera", "Kecepatan gerak", "", "PTZ_SPEED", 0.1, 1),
    F("ptz_step", "float", 0.35, "Gerak kamera", "Lama sekali geser (detik)", "", "PTZ_STEP_SEC", 0.15, 2.5),
    F("ezviz_account", "text", "", "Gerak kamera", "Akun EZVIZ (untuk lampu kamera)", "", "EZVIZ_ACCOUNT"),
    F("ezviz_password", "secret", "", "Gerak kamera", "Password EZVIZ", "", "EZVIZ_PASSWORD"),
    F("ezviz_region", "text", "apiisgp.ezvizlife.com", "Gerak kamera", "Server EZVIZ", "", "EZVIZ_REGION"),
    F("ezviz_serial", "text", "", "Gerak kamera", "Nomor seri kamera", "", "EZVIZ_SERIAL"),

    F("tunnel", "bool", True, "Akses luar rumah", "Link dari luar rumah", "", "ENABLE_TUNNEL", restart=True),
    F("tunnel_token", "secret", "", "Akses luar rumah", "Token Cloudflare Tunnel", "Kosong berarti link berubah tiap kali menyala.", "CLOUDFLARE_TUNNEL_TOKEN", restart=True),
    F("public_url", "text", "", "Akses luar rumah", "Alamat tetap", "Contoh: https://cctv.contoh.id", "PUBLIC_TUNNEL_URL"),
    F("supabase_url", "text", "", "Akses luar rumah", "Supabase URL (login lama)", "", "SUPABASE_URL"),
    F("supabase_key", "text", "", "Akses luar rumah", "Supabase publishable key", "", "SUPABASE_PUBLISHABLE_KEY"),
    F("admin_emails", "text", "cctv@fathur.id", "Akses luar rumah", "Email admin Supabase", "", "ADMIN_EMAIL"),
    F("viewer_emails", "text", "", "Akses luar rumah", "Email penonton Supabase", "Email lain ditolak.", "VIEWER_EMAILS"),

    F("ai_keys", "secret", "", "Asisten AI", "API key (pisahkan dengan koma)"),
    F("ai_url", "text", "https://tokenai.lingkarmaya.id/v1", "Asisten AI", "Alamat layanan AI", "", "DEEPSEEK_BASE_URL"),
    F("ai_model", "text", "deepseek-hemat:v4-flash", "Asisten AI", "Model", "", "DEEPSEEK_MODEL"),
    F("ai_backup", "text", "", "Asisten AI", "Model cadangan", "Dipakai bila model utama gagal. Nama model di layanan yang sama, pisahkan dengan koma. Kosong: model deepseek-hemat lain dipakai sendiri."),
    F("ai2_url", "text", "", "Asisten AI", "Layanan cadangan: alamat", "Boleh kosong. Isi hanya bila kamu punya akun di layanan AI lain yang cocok dengan format OpenAI."),
    F("ai2_model", "text", "", "Asisten AI", "Layanan cadangan: model"),
    F("ai2_keys", "secret", "", "Asisten AI", "Layanan cadangan: API key"),

    F("ai_events", "bool", True, "Asisten AI", "Ringkas tiap kejadian", "Hanya catatan teks yang dikirim ke layanan AI, bukan gambar."),

    F("update_mode", "choice", "otomatis", "Pembaruan", "Pembaruan sistem", "", choices=(("otomatis", "Pasang otomatis"), ("tanya", "Tanya dulu lewat Telegram"), ("mati", "Mati"))),
    F("update_repo", "text", "fr6382211-svg/cctv1211", "Pembaruan", "Repo GitHub", "", "AUTO_UPDATE_REPO"),
    F("update_branch", "text", "v10", "Pembaruan", "Branch", "", "AUTO_UPDATE_BRANCH"),
    F("auto_install", "bool", True, "Pembaruan", "Pasang paket tambahan otomatis", "", "AUTO_INSTALL_DEPS"),
)
BY_KEY = {f.key: f for f in FIELDS}
MODES = ("normal", "siaga", "privasi")


def coerce(f: Field, v: Any) -> Any:
    """Ubah & periksa satu nilai. Melempar ValueError dengan pesan yang bisa dibaca orang."""
    if f.kind == "bool":
        return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on", "ya")
    if f.kind in ("int", "float"):
        try:
            n = float(str(v).replace(",", "."))
            n = int(n) if f.kind == "int" else n
        except (ValueError, OverflowError):
            raise ValueError(f"{f.label}: harus berupa angka") from None
        if (f.lo is not None and not n >= f.lo) or (f.hi is not None and not n <= f.hi):
            raise ValueError(f"{f.label}: harus antara {f.lo:g} dan {f.hi:g}")
        return n
    if f.kind == "time":
        if not str(v or "").strip():
            return ""
        t = hhmm(v)
        if not t:
            raise ValueError(f"{f.label}: tulis jam seperti 22:00")
        return t
    if f.kind == "choice":
        if v not in [c[0] for c in f.choices]:
            raise ValueError(f"{f.label}: pilihan tidak dikenal")
        return v
    if f.kind == "json":
        return v
    s = "".join(ch for ch in str(v if v is not None else "") if ch >= " " and ch != "\x7f").strip()
    if len(s) > 4000:
        raise ValueError(f"{f.label}: terlalu panjang")
    if f.key == "rtsp_url" and s and not re.match(r"rtsps?://[^\s/]+", s):
        raise ValueError("Alamat kamera harus diawali rtsp://")
    if f.key == "update_repo" and not re.fullmatch(r"[\w.-]+/[\w.-]+", s):
        raise ValueError("Repo GitHub: tulis seperti nama/repo")
    return s


def clean_zones(raw: Any) -> list[dict]:
    """Zona = poligon 0..1. Jenis: bahaya, abaikan (tidak dilihat), parkir (dilarang parkir), samar (ditutup di gambar), pintu (dijaga bila lama terbuka).
    Garis = dua titik: garis (hitung masuk dan keluar) atau searah (keluar berarti salah arah)."""
    out = []
    for z in raw if isinstance(raw, list) else []:
        try:
            pts = [[min(1.0, max(0.0, float(x))), min(1.0, max(0.0, float(y)))] for x, y in z["points"]][:24]
        except (KeyError, TypeError, ValueError):
            continue
        if (len(pts) >= 3 and z.get("type") in ("bahaya", "abaikan", "parkir", "samar", "pintu")) or (len(pts) == 2 and z.get("type") in ("garis", "searah") and pts[0] != pts[1]):
            out.append({"type": z["type"], "name": str(z.get("name") or "")[:40], "points": pts})
    return out[:20]


def blur_zones(frame):
    """Tutup area privasi pada satu gambar. Gambar aslinya tidak diubah."""
    areas = [z["points"] for z in cfg.zones if z["type"] == "samar"]
    if not areas:
        return frame
    import cv2
    import numpy as np
    h, w = frame.shape[:2]
    out = frame.copy()
    cv2.fillPoly(out, [np.array([[x * w, y * h] for x, y in p], np.int32) for p in areas], (40, 40, 40))
    return out


def blur_filter() -> str:
    """Penutup yang sama untuk video hasil potongan, berbentuk kotak di sekeliling area. Kosong bila tidak ada."""
    out = []
    for z in cfg.zones:
        if z["type"] == "samar":
            xs, ys = [p[0] for p in z["points"]], [p[1] for p in z["points"]]
            out.append(f"drawbox=x=iw*{min(xs):.4f}:y=ih*{min(ys):.4f}:w=iw*{max(xs) - min(xs):.4f}:h=ih*{max(ys) - min(ys):.4f}:color=0x282828:t=fill")
    return ",".join(out)


class Config:
    def __init__(self, path: pathlib.Path | None = None):
        self.path = path or DATA / "config.json"
        self._lock = threading.RLock()
        self._v: dict[str, Any] = {}
        self._listeners: list = []
        self._unread = False      # filenya ada tetapi belum bisa dibaca
        self.load()

    def __getattr__(self, key: str):
        if key.startswith("_") or key not in BY_KEY:
            raise AttributeError(key)
        return self._v.get(key, BY_KEY[key].default)

    @property
    def mode(self) -> str:
        m = self._v.get("mode")
        return m if m in MODES else "normal"

    def load(self):
        locked, broken = False, []
        for p in (self.path, self.path.with_suffix(".bak")):
            for attempt in range(5):
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        self._v, self._unread = self._clean(raw), False
                        return
                    broken.append(p)
                except FileNotFoundError:
                    pass
                except OSError:      # sedang ditahan antivirus atau sedang ditulis: bukan berarti kosong
                    if attempt < 4:
                        time.sleep(.2)
                        continue
                    locked = True
                except ValueError:
                    broken.append(p)
                break
        self._unread = locked
        if locked:
            log.error("Pengaturan belum bisa dibaca, filenya tidak diubah")
            self._v = self._v or self._import_old()
            return
        for p in broken:
            try:
                shutil.copyfile(p, p.with_name(f"config.rusak-{int(time.time())}{p.suffix}"))
            except OSError:
                pass
        if broken:
            log.error("Pengaturan rusak, salinannya disimpan dan diisi lagi dari pengaturan lama")
        self._v = self._import_old()
        self._save(self._v)

    def _clean(self, raw: dict) -> dict:
        out = {"mode": raw["mode"]} if raw.get("mode") in MODES else {}
        for k, v in raw.items():
            if k == "zones":
                out[k] = clean_zones(v)
            elif k in BY_KEY:
                try:
                    out[k] = coerce(BY_KEY[k], v)
                except ValueError as e:
                    log.warning("Pengaturan %s memakai nilai bawaan: %s", k, e)
        return out

    def _import_old(self) -> dict:
        """Pindahkan pengaturan dari .env sistem lama. File .env sendiri tidak diubah."""
        env = {**read_env_file(), **{k: v for k, v in os.environ.items() if k in {f.env for f in FIELDS}}}
        out: dict[str, Any] = {}
        for f in FIELDS:
            raw = env.get(f.env, "") if f.env else ""
            if raw == "":
                continue
            try:
                out[f.key] = coerce(f, raw)
            except ValueError as e:
                if f.kind in ("int", "float") and f.lo is not None and f.hi is not None:
                    try:
                        out[f.key] = coerce(f, min(f.hi, max(f.lo, float(raw))))
                        continue
                    except ValueError:
                        pass
                log.warning("Nilai lama %s dilewati: %s", f.env, e)
        keys = ",".join(x.strip() for x in (env.get("DEEPSEEK_API_KEY", ""), env.get("DEEPSEEK_API_KEY_2", ""), env.get("DEEPSEEK_API_KEYS", "")) if x.strip())
        if keys:
            out["ai_keys"] = keys
        out["gdrive_mode"] = {"off": "mati", "suspicious": "kejadian", "all_clips": "kejadian"}.get(env.get("GDRIVE_BACKUP_MODE", ""), "semua")
        if env.get("AUTO_UPDATE_ENABLED", "1").lower() in ("0", "false", "no", "off"):
            out["update_mode"] = "mati"
        if env.get("RECORDING_RETENTION_ENABLED", "0").lower() in ("1", "true", "yes", "on"):
            out["keep_days"] = int(float(env.get("RETENTION_DAYS", "7") or 7))
        if env.get("PRIVACY_MODE", "0").lower() in ("1", "true", "yes", "on"):
            out["mode"] = "privasi"
        elif env.get("INSTANT_ALARM", "0").lower() in ("1", "true", "yes", "on"):
            out["mode"] = "siaga"
        box = [p for p in env.get("DANGER_ROI", "").split(",") if p.strip()]
        if len(box) == 4:
            try:
                x1, y1, x2, y2 = map(float, box)
                out["zones"] = clean_zones([{"type": "bahaya", "name": "Zona lama", "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]}])
            except ValueError:
                pass
        return out

    def _save(self, v: dict):
        data = json.dumps(v, ensure_ascii=False, indent=1).encode()
        for p in (self.path, self.path.with_suffix(".bak")):
            try:
                atomic_write(p, data)
            except OSError:
                if p == self.path:
                    raise
                log.warning("Salinan pengaturan belum bisa disimpan")
                continue
            if not WINDOWS:
                os.chmod(p, 0o600)

    def update(self, changes: dict[str, Any]) -> list[str]:
        """Simpan perubahan. Semua diperiksa dulu, jadi tidak ada perubahan yang tersimpan setengah."""
        clean: dict[str, Any] = {}
        for k, v in changes.items():
            if k == "mode":
                if v not in MODES:
                    raise ValueError("Mode tidak dikenal")
                clean[k] = v
            elif k == "zones":
                clean[k] = clean_zones(v)
            elif k in BY_KEY:
                clean[k] = coerce(BY_KEY[k], v)
            else:
                raise ValueError(f"Pengaturan tidak dikenal: {k}")
        with self._lock:
            if self._unread:
                self.load()
                if self._unread:
                    raise OSError(13, "Pengaturan sedang tidak bisa dibaca, coba lagi sebentar lagi")
            changed = [k for k, v in clean.items() if self._v.get(k, BY_KEY[k].default if k in BY_KEY else None) != v]
            if changed:
                new = {**self._v, **clean}
                self._save(new)      # disimpan dulu: yang gagal disimpan tidak boleh tampak berlaku
                self._v = new
        for fn in self._listeners if changed else ():
            try:
                fn(changed)
            except Exception:
                log.exception("Gagal menerapkan pengaturan")
        return changed

    def retry(self):
        """Dipanggil berkala: pengaturan yang terkunci saat menyala dibaca lagi begitu bisa."""
        if not self._unread:
            return
        with self._lock:
            old = self._v
            self.load()
            if self._unread:
                return
            changed = [k for k in {*old, *self._v} if old.get(k) != self._v.get(k)]
        log.info("Pengaturan sudah bisa dibaca lagi")
        for fn in self._listeners if changed else ():
            try:
                fn(changed)
            except Exception:
                log.exception("Gagal menerapkan pengaturan")

    def on_change(self, fn):
        self._listeners.append(fn)

    def public(self) -> list[dict]:
        """Daftar pengaturan untuk halaman Atur. Isi rahasia tidak pernah dikirim keluar."""
        out = []
        for f in FIELDS:
            if not f.group:
                continue
            v = getattr(self, f.key)
            d = {"key": f.key, "kind": f.kind, "group": f.group, "label": f.label, "help": f.help, "restart": f.restart}
            if f.kind == "secret":
                d["is_set"] = bool(v)
                if f.key == "rtsp_url" and v:
                    d["hint"] = mask(v)
            else:
                d["value"] = v
            if f.lo is not None:
                d["min"], d["max"] = f.lo, f.hi
            if f.choices:
                d["choices"] = f.choices
            out.append(d)
        return out


make_room(DATA)
setup_dirs()
cfg = Config()
