"""Konfigurasi terpusat CCTV Satpam v10.
Membaca .env yang sama dengan sistem lama agar migrasi ke v10 mulus tanpa kehilangan pengaturan."""
from __future__ import annotations

import ipaddress
import os
import pathlib
import shutil
import socket
import tempfile
import threading

BASE_DIR = pathlib.Path(__file__).resolve().parents[2]  # root repo (c:\Users\ASUS\Documents\cctvv)
V10_DIR = pathlib.Path(__file__).resolve().parents[1]   # v10/
ENV_FILE = pathlib.Path(os.getenv("V10_ENV_FILE") or (BASE_DIR / ".env"))
IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))

_env_lock = threading.Lock()


def _load_env_file():
    if not ENV_FILE.is_file():
        return
    try:
        for raw in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            ln = raw.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            k, v = ln.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except OSError:
        pass


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def _b(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def clean_env_value(v) -> str:
    """Satu nilai .env wajib satu baris: buang newline/karakter kontrol agar tidak bisa menyisipkan variabel lain."""
    return "".join(ch for ch in str(v) if ch >= " " and ch != "\x7f").strip()


def hhmm(raw: str, default: str = "") -> str:
    """Normalkan jam menjadi HH:MM ('6:0' -> '06:00') karena jadwal dibandingkan sebagai teks."""
    parts = (raw or "").strip().split(":")
    try:
        h, m = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return default
    if (h, m) == (24, 0):
        return "23:59"
    return f"{h:02d}:{m:02d}" if 0 <= h <= 23 and 0 <= m <= 59 else default


def atomic_write(path: pathlib.Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def parse_roi(raw: str) -> tuple[float, float, float, float] | None:
    """Urai string ROI ter-normalisasi 'x1,y1,x2,y2' (0..1) atau kembalikan None bila kosong/invalid."""
    s = (raw or "").strip()
    if not s:
        return None
    parts = [p.strip() for p in s.split(",")]
    if len(parts) != 4:
        return None
    try:
        x1, y1, x2, y2 = (max(0.0, min(1.0, float(v))) for v in parts)
    except ValueError:
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def find_ffmpeg() -> str:
    """Cari binary ffmpeg.exe di PATH, folder proyek, WinGet, maupun imageio-ffmpeg."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = [
        BASE_DIR / "ffmpeg" / "bin" / "ffmpeg.exe",
        BASE_DIR / "ffmpeg" / "ffmpeg.exe",
        pathlib.Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        pathlib.Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
        pathlib.Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    winget_pkgs = pathlib.Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
    if winget_pkgs.is_dir():
        for pkg in winget_pkgs.glob("Gyan.FFmpeg*"):
            for exe in pkg.rglob("ffmpeg.exe"):
                return str(exe)
    try:
        import imageio_ffmpeg  # type: ignore
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and pathlib.Path(exe).is_file():
            return exe
    except Exception:
        pass
    return ""


class Settings:
    def __init__(self):
        self.reload()

    def reload(self):
        _load_env_file()
        self.RTSP_URL = os.getenv("RTSP_URL", "").strip()
        self.DETECT_RTSP_URL = os.getenv("DETECT_RTSP_URL", "").strip()
        self.RTSP_TRANSPORT = os.getenv("RTSP_TRANSPORT", "tcp").strip().lower()
        if self.RTSP_TRANSPORT not in ("tcp", "udp", "auto"):
            self.RTSP_TRANSPORT = "tcp"
        self.CAMERA_ID = os.getenv("CAMERA_ID", "kamera-utama").strip() or "kamera-utama"

        # go2rtc Single-Connection Video Hub
        self.GO2RTC_API_PORT = max(1024, min(65535, _i("GO2RTC_PORT", 1984)))
        self.GO2RTC_RTSP_PORT = max(1024, min(65535, _i("GO2RTC_RTSP_PORT", 8554)))
        self.GO2RTC_WEBRTC_PORT = max(1024, min(65535, _i("GO2RTC_WEBRTC_PORT", 8555)))
        self.WEB_PORT = max(1, min(65535, _i("WEB_PORT", 8000)))
        self.V10_PORT = max(1, min(65535, _i("V10_PORT", 8000)))

        # Data & Recording
        raw_data = os.getenv("V10_DATA_DIR") or os.getenv("DATA_DIR", "./data")
        p = pathlib.Path(raw_data)
        self.DATA_DIR = p if p.is_absolute() else (BASE_DIR / p).resolve()
        self.DB_PATH = self.DATA_DIR / "v10.db"
        self.SEGMENT_SECONDS = max(60, _i("SEGMENT_SECONDS", 300))
        self.MIN_FREE_GB = max(1.0, _f("MIN_FREE_GB", 5.0))
        self.RETENTION_DAYS = max(1, _i("RETENTION_DAYS", 7))
        # Default mati: rekaman lama hanya dihapus saat disk hampir penuh. Nyalakan agar RETENTION_DAYS ikut menghapus.
        self.RECORDING_RETENTION_ENABLED = _b("RECORDING_RETENTION_ENABLED", False)

        # Detection
        raw_cls = os.getenv("DETECT_CLASSES", "person,animal,vehicle")
        self.DETECT_CLASSES = tuple(c.strip().lower() for c in raw_cls.split(",") if c.strip()) or ("person",)
        self.DETECT_INTERVAL = max(0.25, _f("DETECT_INTERVAL", 0.8))
        self.YOLO_IMGSZ = max(256, _i("YOLO_IMGSZ", 320))
        self.CONF = max(0.2, min(0.95, _f("CONF", 0.5)))
        self.SUSPICIOUS_START = hhmm(os.getenv("SUSPICIOUS_START", ""), "22:00")
        self.SUSPICIOUS_END = hhmm(os.getenv("SUSPICIOUS_END", ""), "05:00")
        self.PLATE_OCR_ENABLED = _b("PLATE_OCR_ENABLED", True)
        self.INSTANT_ALARM = _b("INSTANT_ALARM", False)
        self.DAILY_REPORT_ENABLED = _b("DAILY_REPORT_ENABLED", True)
        self.DAILY_REPORT_TIME = hhmm(os.getenv("DAILY_REPORT_TIME", ""), "06:00")
        self.ROI = os.getenv("ROI", "0,0,1,1").strip() or "0,0,1,1"
        self.DANGER_ROI = os.getenv("DANGER_ROI", "").strip()
        self.LOITER_SECONDS = max(5.0, _f("LOITER_SECONDS", 15.0))
        self.PRIVACY_MODE = _b("PRIVACY_MODE", False)
        self.QUIET_START = hhmm(os.getenv("QUIET_START", ""), "")
        self.QUIET_END = hhmm(os.getenv("QUIET_END", ""), "")

        # Auth & RBAC (Supabase + local fallback)
        self.WEB_USER = os.getenv("WEB_USER", "admin").strip() or "admin"
        self.WEB_PASS = os.getenv("WEB_PASS", "").strip()
        self.ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "cctv@fathur.id").strip().lower()
        self.VIEWER_EMAILS = tuple(
            e.strip().lower() for e in os.getenv("VIEWER_EMAILS", "").split(",") if e.strip()
        )
        self.SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
        self.SUPABASE_PUBLISHABLE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
        self.SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "").strip()
        self.SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "").strip() or (
            f"{self.SUPABASE_URL}/auth/v1/.well-known/jwks.json" if self.SUPABASE_URL else ""
        )

        # DeepSeek AI Pool (2 API Keys x 5 Models — Gemini removed per user decision)
        self.DEEPSEEK_BASE_URL = (
            os.getenv("DEEPSEEK_BASE_URL", "https://tokenai.lingkarmaya.id/v1").strip().rstrip("/")
            or "https://tokenai.lingkarmaya.id/v1"
        )
        self.DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-hemat:v4-flash").strip() or "deepseek-hemat:v4-flash"
        self.DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
        self.DEEPSEEK_API_KEY_2 = os.getenv("DEEPSEEK_API_KEY_2", "").strip()
        pool: list[str] = []
        for raw_k in [self.DEEPSEEK_API_KEY, self.DEEPSEEK_API_KEY_2] + os.getenv("DEEPSEEK_API_KEYS", "").replace("\n", ",").split(","):
            k = raw_k.strip()
            if k and k not in pool:
                pool.append(k)
        self.DEEPSEEK_API_KEYS = tuple(pool)
        self.AI_TIMEOUT_SECONDS = max(4.0, _f("AI_TIMEOUT_SECONDS", 12.0))

        # Google Drive Cloud-First + Cloudflare R2 10GB
        self.GDRIVE_BACKUP_MODE = os.getenv("GDRIVE_BACKUP_MODE", "all_with_24h").strip().lower()
        self.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD = _b("GDRIVE_DELETE_LOCAL_AFTER_UPLOAD", True)
        self.GDRIVE_QUOTA_GB = max(5.0, _f("GDRIVE_QUOTA_GB", 100.0))
        self.GDRIVE_QUOTA_KEEP_PCT = max(50, min(98, _i("GDRIVE_QUOTA_KEEP_PCT", 85)))
        # Default mati: penghapusan di Drive bersifat permanen, jadi hanya berjalan otomatis bila diminta.
        self.GDRIVE_AUTO_CLEANUP = _b("GDRIVE_AUTO_CLEANUP", False)
        self.GDRIVE_FOLDER_NAME = os.getenv("GDRIVE_FOLDER_NAME", "CCTV-Satpam").strip() or "CCTV-Satpam"
        self.GDRIVE_FOLDER_ID = os.getenv("GDRIVE_FOLDER_ID", "").strip()
        self.GDRIVE_CLIENT_ID = os.getenv("GDRIVE_CLIENT_ID", "").strip()
        self.GDRIVE_CLIENT_SECRET = os.getenv("GDRIVE_CLIENT_SECRET", "").strip()
        self.GDRIVE_REFRESH_TOKEN = os.getenv("GDRIVE_REFRESH_TOKEN", "").strip()

        self.R2_BACKUP_MODE = os.getenv("R2_BACKUP_MODE", "suspicious").strip().lower()
        self.R2_ENDPOINT = os.getenv("R2_ENDPOINT", "").strip().rstrip("/")
        self.R2_BUCKET = os.getenv("R2_BUCKET", "").strip()
        self.R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
        self.R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
        self.R2_PUBLIC_URL = os.getenv("R2_PUBLIC_URL", "").strip().rstrip("/")
        self.R2_QUOTA_GB = max(1.0, _f("R2_QUOTA_GB", 10.0))

        # PTZ Patrol & Presets (v17.0: DEFAULT DIAM — kamera tidak berputar sebelum diperintah!)
        self.PTZ_PATROL_ENABLED = _b("PTZ_PATROL_ENABLED", False)
        self.PTZ_PATROL_START = hhmm(os.getenv("PTZ_PATROL_START", ""), "00:00")
        self.PTZ_PATROL_END = hhmm(os.getenv("PTZ_PATROL_END", ""), "23:59")
        self.PTZ_PATROL_INTERVAL_MIN = max(5, min(180, _i("PTZ_PATROL_INTERVAL_MIN", 30)))
        self.PTZ_PATROL_MODE = os.getenv("PTZ_PATROL_MODE", "sweep").strip().lower()
        self.PTZ_PATROL_STEP_SEC = max(0.3, min(5.0, _f("PTZ_PATROL_STEP_SEC", 1.2)))
        self.PTZ_PATROL_SEND_PHOTO = _b("PTZ_PATROL_SEND_PHOTO", True)
        self.PTZ_SPEED = max(0.15, min(1.0, _f("PTZ_SPEED", 0.45)))
        self.PTZ_STEP_SEC = max(0.15, min(2.5, _f("PTZ_STEP_SEC", 0.45)))
        self.SIAGA_MANUAL_ONLY = _b("SIAGA_MANUAL_ONLY", True)

        # Studio Audio (Anti-Noise & Two-Way Intercom v13.0)
        lvl = os.getenv("AUDIO_DENOISE_LEVEL", "strong").strip().lower()
        self.AUDIO_DENOISE_LEVEL = lvl if lvl in ("off", "light", "strong", "voice") else "strong"
        self.AUDIO_GAIN = max(0.5, min(3.0, _f("AUDIO_GAIN", 1.4)))
        self.AUDIO_DENOISE_RECORD = _b("AUDIO_DENOISE_RECORD", True)
        self.TWO_WAY_AUDIO_ENABLED = _b("TWO_WAY_AUDIO_ENABLED", True)

        # Continuous Siren, Camera Light & Night Vision Mode (v14.0)
        self.SIREN_AUTO_ENABLED = _b("SIREN_AUTO_ENABLED", True)
        self.SIREN_LIGHT_AUTO = _b("SIREN_LIGHT_AUTO", True)
        self.SIREN_PUSH_CAMERA = _b("SIREN_PUSH_CAMERA", True)
        self.SIREN_PLAY_SERVER = _b("SIREN_PLAY_SERVER", True)
        self.SIREN_REPEAT_NOTIFY_SEC = max(15, min(300, _i("SIREN_REPEAT_NOTIFY_SEC", 45)))
        nv = os.getenv("NIGHT_VISION_MODE", "auto").strip().lower()
        self.NIGHT_VISION_MODE = nv if nv in ("auto", "enhance", "ir", "color", "off") else "auto"
        self.NIGHT_START = hhmm(os.getenv("NIGHT_START", ""), "18:00")
        self.NIGHT_END = hhmm(os.getenv("NIGHT_END", ""), "06:00")
        npa = os.getenv("NIGHT_PERSON_ACTION", "siaga").strip().lower()
        self.NIGHT_PERSON_ACTION = npa if npa in ("siaga", "normal") else "siaga"
        self.CAMERA_LIGHT_MODE = os.getenv("CAMERA_LIGHT_MODE", "auto").strip().lower()
        if self.CAMERA_LIGHT_MODE not in ("auto", "on", "off"):
            self.CAMERA_LIGHT_MODE = "auto"

        # EZVIZ Cloud API (pyezvizapi) untuk kontrol lampu sorot & sirine bawaan kamera (v14.2)
        self.EZVIZ_ENABLED = _b("EZVIZ_ENABLED", True)
        self.EZVIZ_CLOUD_SIREN = _b("EZVIZ_CLOUD_SIREN", False)
        self.EZVIZ_ACCOUNT = os.getenv("EZVIZ_ACCOUNT", "").strip()
        self.EZVIZ_PASSWORD = os.getenv("EZVIZ_PASSWORD", "").strip()
        self.EZVIZ_REGION = os.getenv("EZVIZ_REGION", "apiisgp.ezvizlife.com").strip() or "apiisgp.ezvizlife.com"
        self.EZVIZ_SERIAL = os.getenv("EZVIZ_SERIAL", "").strip().upper()

        # Notifications
        self.TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
        self.TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        self.DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
        self.FONNTE_TOKEN = os.getenv("FONNTE_TOKEN", "").strip()
        self.WA_TARGET = os.getenv("WA_TARGET", "").strip()
        self.NOTIFY_COOLDOWN = max(5.0, _f("NOTIFY_COOLDOWN", 60.0))

        # Tunnel
        self.ENABLE_TUNNEL = _b("ENABLE_TUNNEL", True)
        self.CLOUDFLARE_TUNNEL_TOKEN = os.getenv("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
        self.PUBLIC_TUNNEL_URL = os.getenv("PUBLIC_TUNNEL_URL", "").strip().rstrip("/")

        # Auto-Update 100% Otomatis dari GitHub (v18.0)
        self.AUTO_UPDATE_ENABLED = _b("AUTO_UPDATE_ENABLED", True)
        self.AUTO_INSTALL_DEPS = _b("AUTO_INSTALL_DEPS", True)
        self.AUTO_UPDATE_INTERVAL_SEC = max(60, min(3600, _i("AUTO_UPDATE_INTERVAL_SEC", 300)))
        self.AUTO_UPDATE_REPO = os.getenv("AUTO_UPDATE_REPO", "fr6382211-svg/cctv1211").strip() or "fr6382211-svg/cctv1211"
        self.AUTO_UPDATE_BRANCH = os.getenv("AUTO_UPDATE_BRANCH", "v10").strip() or "v10"

        # Deteksi Pergerakan Instan Pixel-Level (v19.3 — tangkap setiap gerakan di detik itu juga!)
        self.MOTION_DETECT_ENABLED = _b("MOTION_DETECT_ENABLED", True)
        self.MOTION_MIN_AREA_PCT = max(0.05, min(15.0, _f("MOTION_MIN_AREA_PCT", 0.35)))
        self.MOTION_DIFF_THRESH = max(8, min(60, _i("MOTION_DIFF_THRESH", 18)))
        self.MOTION_COOLDOWN_SEC = max(1.5, min(30.0, _f("MOTION_COOLDOWN_SEC", 3.0)))
        self.MOTION_NOTIFY_ALL = _b("MOTION_NOTIFY_ALL", True)

        # HUD Kotak Deteksi di Foto & Stream (v18.1)
        self.HUD_OVERLAY_ENABLED = _b("HUD_OVERLAY_ENABLED", True)

        # Performa Server 24/7 & Auto-Cleanup Disk (v18.2)
        self.PERF_MAX_AGE_DAYS = max(1, min(30, _i("PERF_MAX_AGE_DAYS", 7)))
        self.PERF_GC_INTERVAL_MIN = max(10, min(120, _i("PERF_GC_INTERVAL_MIN", 30)))

        # Rekam Sweep 180° Otomatis Tiap 45 Menit (v18.3)
        self.SWEEP_180_ENABLED = _b("SWEEP_180_ENABLED", True)
        self.SWEEP_180_INTERVAL_MIN = max(10, min(240, _i("SWEEP_180_INTERVAL_MIN", 45)))
        self.SWEEP_180_HALF_SEC = max(1.0, min(8.0, _f("SWEEP_180_HALF_SEC", 2.8)))
        self.SWEEP_180_SEND_DISCORD = _b("SWEEP_180_SEND_DISCORD", True)
        self.SWEEP_180_SEND_TELEGRAM = _b("SWEEP_180_SEND_TELEGRAM", True)

    def update_env(self, updates: dict[str, str]):
        updates = {k: clean_env_value(v) for k, v in updates.items()}
        if IS_VERCEL:
            for k, v in updates.items():
                os.environ[k] = str(v)
            self.reload()
            return
        with _env_lock:
            lines = ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines() if ENV_FILE.is_file() else []
            seen: set[str] = set()
            out: list[str] = []
            for ln in lines:
                if "=" in ln and not ln.lstrip().startswith("#"):
                    k = ln.split("=", 1)[0].strip()
                    if k in updates:
                        out.append(f"{k}={updates[k]}")
                        seen.add(k)
                        continue
                out.append(ln)
            for k, v in updates.items():
                if k not in seen:
                    out.append(f"{k}={v}")
                os.environ[k] = str(v)
            atomic_write(ENV_FILE, ("\n".join(out) + "\n").encode("utf-8"))
        self.reload()

    def lan_ips(self) -> list[str]:
        ips: list[str] = []
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and ip not in ips:
                ips.append(ip)
        except OSError:
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                addr = ipaddress.IPv4Address(ip)
                if addr.is_private and not addr.is_loopback and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
        return ips


cfg = Settings()

OPTIMAL_V19_DEFAULTS = {
    "PTZ_PATROL_ENABLED": "0",
    "SIAGA_MANUAL_ONLY": "1",
    "INSTANT_ALARM": "0",
    "PTZ_SPEED": "0.45",
    "PTZ_STEP_SEC": "0.35",
    "SWEEP_180_ENABLED": "1",
    "SWEEP_180_INTERVAL_MIN": "45",
    "SWEEP_180_HALF_SEC": "2.6",
    "SWEEP_180_SEND_DISCORD": "1",
    "SWEEP_180_SEND_TELEGRAM": "1",
    "HUD_OVERLAY_ENABLED": "1",
    "EZVIZ_CLOUD_SIREN": "0",
    "SIREN_PLAY_SERVER": "1",
    "SIREN_PUSH_CAMERA": "1",
    "SIREN_LIGHT_AUTO": "1",
    "AUDIO_DENOISE_LEVEL": "strong",
    "AUDIO_GAIN": "1.4",
    "TWO_WAY_AUDIO_ENABLED": "1",
    "AUTO_UPDATE_ENABLED": "1",
    "AUTO_UPDATE_INTERVAL_SEC": "300",
    "DETECT_INTERVAL": "0.9",
    "YOLO_IMGSZ": "320",
    "DAILY_REPORT_ENABLED": "1",
    "DAILY_REPORT_TIME": "06:00",
    "V19_CLEAN_RESET": "1",
}


def apply_optimal_v19_defaults() -> dict:
    """Setel ulang semua pengaturan fitur ke default terbaik 24/7 tanpa menyentuh .env kredensial, wajah keluarga & preset PTZ."""
    cfg.update_env(dict(OPTIMAL_V19_DEFAULTS))
    return {"ok": True, "applied": len(OPTIMAL_V19_DEFAULTS), "message": "Semua fitur berhasil disetel ulang ke konfigurasi optimal 24/7 (akun, token, wajah keluarga & preset PTZ aman)."}
