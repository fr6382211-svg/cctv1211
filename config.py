"""Pengaturan bersama. Semua nilai dibaca dari file .env."""
import os
import pathlib
import re
import shutil
import socket
import subprocess
import time
from dotenv import load_dotenv

BASE_DIR = pathlib.Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"


def _ensure_ffmpeg_in_path():
    """Tambahkan lokasi FFmpeg umum di Windows (lokal/WinGet/Scoop/Choco/imageio) ke PATH."""
    if shutil.which("ffmpeg") or os.name != "nt":
        return
    candidates = [
        BASE_DIR / "ffmpeg" / "bin",
        BASE_DIR / "ffmpeg",
        pathlib.Path("C:/ffmpeg/bin"),
        pathlib.Path("C:/Program Files/ffmpeg/bin"),
        pathlib.Path(os.environ.get("ProgramData", "C:/ProgramData")) / "chocolatey/bin",
        pathlib.Path.home() / "scoop/shims",
    ]
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        la = pathlib.Path(local_app)
        candidates.append(la / "Microsoft/WinGet/Links")
        pkgs = la / "Microsoft/WinGet/Packages"
        if pkgs.is_dir():
            for p in pkgs.glob("Gyan.FFmpeg*"):
                candidates.extend(b.parent for b in p.rglob("ffmpeg.exe"))
    for d in candidates:
        if (d / "ffmpeg.exe").is_file():
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
            return
    try:
        import imageio_ffmpeg
        src = pathlib.Path(imageio_ffmpeg.get_ffmpeg_exe())
        if src.is_file():
            dst_dir = BASE_DIR / "ffmpeg" / "bin"
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / "ffmpeg.exe"
            shutil.copy2(src, dst)
            os.environ["PATH"] = str(dst_dir) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


_ensure_ffmpeg_in_path()


def _f(k, d):
    try:
        return float(os.getenv(k, d))
    except (TypeError, ValueError):
        return float(d)


def _i(k, d):
    try:
        return int(float(os.getenv(k, d)))
    except (TypeError, ValueError):
        return int(d)


def parse_roi(raw: str, fallback: tuple[float, float, float, float] | None = (0.0, 0.0, 1.0, 1.0)):
    if not raw or not str(raw).strip():
        return fallback
    try:
        vals = [max(0.0, min(1.0, float(x))) for x in str(raw).split(",")]
        if len(vals) == 4 and vals[0] < vals[2] and vals[1] < vals[3]:
            return (vals[0], vals[1], vals[2], vals[3])
    except (TypeError, ValueError):
        pass
    return fallback


def parse_height_ref(raw: str) -> tuple[float, float, float, float, float] | None:
    if not raw or not str(raw).strip():
        return None
    try:
        vals = [float(x) for x in str(raw).split(",")]
        if len(vals) == 5 and vals[4] > 10:
            x1, y1, x2, y2 = [max(0.0, min(1.0, v)) for v in vals[:4]]
            if abs(y2 - y1) > 0.02:
                return (x1, y1, x2, y2, vals[4])
    except (TypeError, ValueError):
        pass
    return None


def _resolve_data_dir(raw: str) -> pathlib.Path:
    p = pathlib.Path(raw or "./data")
    if not p.is_absolute():
        p = BASE_DIR / p
    return p.resolve()


SUBDIRS = ("rekaman", "foto", "klip", "thumb")
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))


def reload_settings():
    """Muat ulang seluruh pengaturan dari file .env."""
    global RTSP, DETECT_RTSP, CAMERA_ID, DATA, RETENTION_DAYS, MIN_FREE_GB, SEGMENT_SECONDS
    global CONF, DETECT_INTERVAL, YOLO_IMGSZ, MOTION_PIXELS, PRE_SECONDS, POST_SECONDS
    global MAX_CLIP_SECONDS, SNAP_COOLDOWN, ROI, DANGER_ROI, HEIGHT_REF
    global DETECT_CLASSES, LOITER_SECONDS, SUSPICIOUS_START, SUSPICIOUS_END
    global TG_TOKEN, TG_CHAT, NOTIFY_COOLDOWN
    global WEB_USER, WEB_PASS, WEB_PORT, ADMIN_EMAIL
    global SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, SUPABASE_JWKS_URL, SUPABASE_BUCKET
    global GEMINI_API_KEY, GEMINI_MODEL, GEMINI_COOLDOWN

    if ENV_PATH.is_file():
        load_dotenv(ENV_PATH, override=True)

    RTSP = os.getenv("RTSP_URL", "").strip()
    DETECT_RTSP = os.getenv("DETECT_RTSP_URL", "").strip() or RTSP
    CAMERA_ID = os.getenv("CAMERA_ID", "kamera-utama").strip() or "kamera-utama"
    default_dir = "/tmp/cctv_data" if IS_VERCEL else "./data"
    DATA = _resolve_data_dir(os.getenv("DATA_DIR", default_dir))

    RETENTION_DAYS = max(1, _i("RETENTION_DAYS", 7))
    MIN_FREE_GB = max(0.5, _f("MIN_FREE_GB", 5))
    SEGMENT_SECONDS = max(30, _i("SEGMENT_SECONDS", 300))

    CONF = max(0.05, min(0.95, _f("CONF", 0.5)))
    DETECT_INTERVAL = max(0.1, _f("DETECT_INTERVAL", 1.0))
    YOLO_IMGSZ = max(160, _i("YOLO_IMGSZ", 320))
    MOTION_PIXELS = max(1, _i("MOTION_PIXELS", 250))
    PRE_SECONDS = max(0.0, _f("PRE_SECONDS", 3))
    POST_SECONDS = max(1.0, _f("POST_SECONDS", 5))
    MAX_CLIP_SECONDS = max(5.0, _f("MAX_CLIP_SECONDS", 30))
    SNAP_COOLDOWN = max(1.0, _f("SNAP_COOLDOWN", 5))
    ROI = parse_roi(os.getenv("ROI", "0,0,1,1"), (0.0, 0.0, 1.0, 1.0))
    DANGER_ROI = parse_roi(os.getenv("DANGER_ROI", ""), None)
    HEIGHT_REF = parse_height_ref(os.getenv("HEIGHT_REF", ""))

    raw_cls = os.getenv("DETECT_CLASSES", "person,animal,vehicle")
    DETECT_CLASSES = tuple(c.strip().lower() for c in raw_cls.split(",") if c.strip()) or ("person",)
    LOITER_SECONDS = max(3.0, _f("LOITER_SECONDS", 20))
    SUSPICIOUS_START = os.getenv("SUSPICIOUS_START", "22:00").strip() or "22:00"
    SUSPICIOUS_END = os.getenv("SUSPICIOUS_END", "05:00").strip() or "05:00"

    TG_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
    TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    NOTIFY_COOLDOWN = max(1.0, _f("NOTIFY_COOLDOWN", 60))

    WEB_USER = os.getenv("WEB_USER", "admin").strip() or "admin"
    WEB_PASS = os.getenv("WEB_PASS", "").strip()
    WEB_PORT = max(1, min(65535, _i("WEB_PORT", 8000)))
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()

    SUPABASE_URL = os.getenv("SUPABASE_URL", "https://pwxiawnppsaiucoystlg.supabase.co").strip().rstrip("/")
    SUPABASE_PUBLISHABLE_KEY = os.getenv(
        "SUPABASE_PUBLISHABLE_KEY", "sb_publishable_wbbGF7rjswnisN_8thM_tw_R1qvc584"
    ).strip()
    SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "").strip()
    SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "").strip() or (
        f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json" if SUPABASE_URL else ""
    )
    SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET", "cctv-media").strip() or "cctv-media"

    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    GEMINI_COOLDOWN = max(5.0, _f("GEMINI_COOLDOWN", 45))

    global AI_PROVIDER, DEEPSEEK_API_KEY, DEEPSEEK_API_KEY_2, DEEPSEEK_API_KEYS, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL
    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
    DEEPSEEK_API_KEY_2 = os.getenv("DEEPSEEK_API_KEY_2", "").strip()
    _ds_pool = []
    for _raw in [DEEPSEEK_API_KEY, DEEPSEEK_API_KEY_2] + os.getenv("DEEPSEEK_API_KEYS", "").replace("\n", ",").split(","):
        _k = _raw.strip()
        if _k and _k not in _ds_pool:
            _ds_pool.append(_k)
    DEEPSEEK_API_KEYS = tuple(_ds_pool)
    DEEPSEEK_BASE_URL = (os.getenv("DEEPSEEK_BASE_URL", "https://tokenai.lingkarmaya.id/v1").strip().rstrip("/")
                         or "https://tokenai.lingkarmaya.id/v1")
    DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-hemat:v4-flash").strip() or "deepseek-hemat:v4-flash"
    prov = os.getenv("AI_PROVIDER", "deepseek" if DEEPSEEK_API_KEYS else "auto").strip().lower()
    AI_PROVIDER = prov if prov in ("auto", "deepseek", "gemini", "off") else "deepseek"

    global ENABLE_TUNNEL, CLOUDFLARE_TUNNEL_TOKEN, PUBLIC_TUNNEL_URL, INSTANT_ALARM, RTSP_TRANSPORT
    ENABLE_TUNNEL = os.getenv("ENABLE_TUNNEL", "1").strip().lower() not in ("0", "false", "off")
    CLOUDFLARE_TUNNEL_TOKEN = os.getenv("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
    PUBLIC_TUNNEL_URL = os.getenv("PUBLIC_TUNNEL_URL", "").strip().rstrip("/")
    INSTANT_ALARM = os.getenv("INSTANT_ALARM", "0").strip() == "1"
    rt_tr = os.getenv("RTSP_TRANSPORT", "auto").strip().lower()
    RTSP_TRANSPORT = rt_tr if rt_tr in ("auto", "tcp", "udp") else "auto"

    global DISCORD_WEBHOOK_URL, NTFY_TOPIC, NTFY_SERVER, FONNTE_TOKEN, WA_TARGET, CUSTOM_WEBHOOK_URL, WEBHOOK_SECRET
    DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    NTFY_TOPIC = os.getenv("NTFY_TOPIC", "").strip()
    NTFY_SERVER = (os.getenv("NTFY_SERVER", "https://ntfy.sh").strip().rstrip("/") or "https://ntfy.sh")
    FONNTE_TOKEN = os.getenv("FONNTE_TOKEN", "").strip()
    WA_TARGET = os.getenv("WA_TARGET", "").strip()
    CUSTOM_WEBHOOK_URL = os.getenv("CUSTOM_WEBHOOK_URL", "").strip()
    WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()

    global ENABLE_WEBRTC, GO2RTC_PORT
    ENABLE_WEBRTC = os.getenv("ENABLE_WEBRTC", "1").strip().lower() not in ("0", "false", "off")
    GO2RTC_PORT = max(1024, min(65535, _i("GO2RTC_PORT", 1984)))

    global R2_ENDPOINT, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_PUBLIC_URL, R2_BACKUP_MODE, R2_QUOTA_GB
    R2_ENDPOINT = os.getenv("R2_ENDPOINT", "").strip().rstrip("/")
    R2_BUCKET = os.getenv("R2_BUCKET", "").strip()
    R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    R2_PUBLIC_URL = os.getenv("R2_PUBLIC_URL", "").strip().rstrip("/")
    r2m = os.getenv("R2_BACKUP_MODE", "suspicious").strip().lower()
    R2_BACKUP_MODE = r2m if r2m in ("off", "suspicious", "all_clips") else "suspicious"
    R2_QUOTA_GB = max(1.0, _f("R2_QUOTA_GB", 10.0))

    global DAILY_REPORT_ENABLED, DAILY_REPORT_TIME, VIEWER_EMAILS, FACE_WHITELIST_ENABLED
    DAILY_REPORT_ENABLED = os.getenv("DAILY_REPORT_ENABLED", "0").strip().lower() in ("1", "true", "on")
    DAILY_REPORT_TIME = os.getenv("DAILY_REPORT_TIME", "07:00").strip()[:5] or "07:00"
    VIEWER_EMAILS = os.getenv("VIEWER_EMAILS", "").strip().lower()
    FACE_WHITELIST_ENABLED = os.getenv("FACE_WHITELIST_ENABLED", "1").strip().lower() not in ("0", "false", "off")

    global GDRIVE_BACKUP_MODE, GDRIVE_WEBHOOK_URL, GDRIVE_WEBHOOK_SECRET, GDRIVE_FOLDER_NAME, GDRIVE_FOLDER_ID
    global GDRIVE_CLIENT_ID, GDRIVE_CLIENT_SECRET, GDRIVE_REFRESH_TOKEN
    global GDRIVE_DELETE_LOCAL_AFTER_UPLOAD, GDRIVE_QUOTA_GB, GDRIVE_QUOTA_KEEP_PCT
    gdm = os.getenv("GDRIVE_BACKUP_MODE", "all_with_24h").strip().lower()
    GDRIVE_BACKUP_MODE = gdm if gdm in ("off", "suspicious", "all_clips", "all_with_24h") else "all_with_24h"
    GDRIVE_WEBHOOK_URL = os.getenv("GDRIVE_WEBHOOK_URL", "").strip()
    GDRIVE_WEBHOOK_SECRET = os.getenv("GDRIVE_WEBHOOK_SECRET", "").strip()
    GDRIVE_FOLDER_NAME = os.getenv("GDRIVE_FOLDER_NAME", "CCTV-Satpam").strip() or "CCTV-Satpam"
    GDRIVE_FOLDER_ID = os.getenv("GDRIVE_FOLDER_ID", "").strip()
    GDRIVE_CLIENT_ID = os.getenv("GDRIVE_CLIENT_ID", "").strip()
    GDRIVE_CLIENT_SECRET = os.getenv("GDRIVE_CLIENT_SECRET", "").strip()
    GDRIVE_REFRESH_TOKEN = os.getenv("GDRIVE_REFRESH_TOKEN", "").strip()
    GDRIVE_DELETE_LOCAL_AFTER_UPLOAD = os.getenv("GDRIVE_DELETE_LOCAL_AFTER_UPLOAD", "1").strip().lower() not in ("0", "false", "off")
    GDRIVE_QUOTA_GB = max(5.0, _f("GDRIVE_QUOTA_GB", 100.0))
    GDRIVE_QUOTA_KEEP_PCT = max(50, min(98, _i("GDRIVE_QUOTA_KEEP_PCT", 85)))

    global PLATE_AI_ENABLED, PLATE_COOLDOWN
    PLATE_AI_ENABLED = os.getenv("PLATE_AI_ENABLED", "1").strip().lower() not in ("0", "false", "off")
    PLATE_COOLDOWN = max(4.0, _f("PLATE_COOLDOWN", 12))

    global PTZ_PATROL_ENABLED, PTZ_PATROL_START, PTZ_PATROL_END, PTZ_PATROL_INTERVAL_MIN, PTZ_PATROL_MODE, PTZ_PATROL_STEP_SEC
    PTZ_PATROL_ENABLED = os.getenv("PTZ_PATROL_ENABLED", "1").strip().lower() not in ("0", "false", "off")
    PTZ_PATROL_START = os.getenv("PTZ_PATROL_START", "21:00").strip()[:5] or "21:00"
    PTZ_PATROL_END = os.getenv("PTZ_PATROL_END", "05:00").strip()[:5] or "05:00"
    PTZ_PATROL_INTERVAL_MIN = max(1, min(240, _i("PTZ_PATROL_INTERVAL_MIN", 25)))
    pm = os.getenv("PTZ_PATROL_MODE", "sweep").strip().lower()
    PTZ_PATROL_MODE = pm if pm in ("sweep", "presets", "step") else "sweep"
    PTZ_PATROL_STEP_SEC = max(0.3, min(4.0, _f("PTZ_PATROL_STEP_SEC", 1.2)))

    for _s in SUBDIRS:
        try:
            (DATA / _s).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


AI_PROVIDER = "auto"
DEEPSEEK_API_KEY = ""
DEEPSEEK_BASE_URL = "https://tokenai.lingkarmaya.id/v1"
DEEPSEEK_MODEL = "deepseek-hemat:fast"
ENABLE_TUNNEL = True
CLOUDFLARE_TUNNEL_TOKEN = ""
PUBLIC_TUNNEL_URL = ""
INSTANT_ALARM = False
RTSP_TRANSPORT = "auto"
DISCORD_WEBHOOK_URL = ""
NTFY_TOPIC = ""
NTFY_SERVER = "https://ntfy.sh"
FONNTE_TOKEN = ""
WA_TARGET = ""
CUSTOM_WEBHOOK_URL = ""
WEBHOOK_SECRET = ""
ENABLE_WEBRTC = True
GO2RTC_PORT = 1984
R2_ENDPOINT = ""
R2_BUCKET = ""
R2_ACCESS_KEY_ID = ""
R2_SECRET_ACCESS_KEY = ""
R2_PUBLIC_URL = ""
R2_BACKUP_MODE = "suspicious"
DAILY_REPORT_ENABLED = False
DAILY_REPORT_TIME = "07:00"
VIEWER_EMAILS = ""
FACE_WHITELIST_ENABLED = True
GDRIVE_BACKUP_MODE = "suspicious"
GDRIVE_WEBHOOK_URL = ""
GDRIVE_WEBHOOK_SECRET = ""
GDRIVE_FOLDER_NAME = "CCTV-Satpam"
GDRIVE_FOLDER_ID = ""
GDRIVE_CLIENT_ID = ""
GDRIVE_CLIENT_SECRET = ""
GDRIVE_REFRESH_TOKEN = ""
PLATE_AI_ENABLED = True
PLATE_COOLDOWN = 12.0
PTZ_PATROL_ENABLED = True
PTZ_PATROL_START = "21:00"
PTZ_PATROL_END = "05:00"
PTZ_PATROL_INTERVAL_MIN = 25
PTZ_PATROL_MODE = "sweep"
PTZ_PATROL_STEP_SEC = 1.2
reload_settings()


def has_deepseek() -> bool:
    return bool(DEEPSEEK_API_KEY and DEEPSEEK_BASE_URL and DEEPSEEK_MODEL)


def has_gemini() -> bool:
    return bool(GEMINI_API_KEY and GEMINI_MODEL)


def has_ai_vision() -> bool:
    if AI_PROVIDER == "off":
        return False
    if AI_PROVIDER == "deepseek":
        return has_deepseek()
    if AI_PROVIDER == "gemini":
        return has_gemini()
    return has_deepseek() or has_gemini()


def active_ai_label() -> str:
    if AI_PROVIDER == "off":
        return "Off"
    if AI_PROVIDER == "deepseek" and has_deepseek():
        return "DeepSeek"
    if AI_PROVIDER == "gemini" and has_gemini():
        return "Gemini"
    if has_deepseek():
        return "DeepSeek"
    if has_gemini():
        return "Gemini"
    return "Off"


def has_supabase() -> bool:
    return bool(SUPABASE_URL and (SUPABASE_SECRET_KEY or SUPABASE_PUBLISHABLE_KEY))


def has_supabase_secret() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SECRET_KEY)


def is_configured() -> bool:
    has_auth = has_supabase() or (bool(WEB_PASS) and WEB_PASS != "ganti-password-web-ini")
    return bool(RTSP and has_auth)


def need_rtsp():
    if not RTSP:
        raise SystemExit("RTSP_URL belum diisi di file .env")


def bridge_key() -> str:
    import hashlib, hmac
    seed = (SUPABASE_SECRET_KEY or WEB_PASS or "cctv-local").encode()
    return hmac.new(seed, b"cctv-bridge-v1", hashlib.sha256).hexdigest()


def sign_bridge_media(rel_path: str, ttl: int = 3600, key_override: str = "") -> tuple[int, str]:
    import hashlib, hmac
    exp = int(time.time()) + ttl
    msg = f"{rel_path}|{exp}".encode()
    k = (key_override or bridge_key()).encode()
    sig = hmac.new(k, msg, hashlib.sha256).hexdigest()
    return exp, sig


def verify_bridge_media(rel_path: str, exp_s: str, sig: str) -> bool:
    import hashlib, hmac, secrets
    try:
        exp = int(exp_s)
    except (TypeError, ValueError):
        return False
    if exp < int(time.time()) or not sig:
        return False
    msg = f"{rel_path}|{exp}".encode()
    expected = hmac.new(bridge_key().encode(), msg, hashlib.sha256).hexdigest()
    return secrets.compare_digest(sig, expected)


def atomic_write(path: pathlib.Path, data: bytes):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    for _ in range(4):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.025)
    os.replace(tmp, path)


def update_env(values: dict[str, str]):
    """Perbarui nilai di .env dengan aman dan muat ulang pengaturan."""
    cleaned = {k: str(v).replace("\r", "").replace("\n", "").strip() for k, v in values.items()}
    if not IS_VERCEL:
        try:
            template = ENV_PATH if ENV_PATH.is_file() else (BASE_DIR / ".env.example")
            lines = template.read_text(encoding="utf-8").splitlines() if template.is_file() else []
            seen = set()
            out = []
            for line in lines:
                m = re.match(r"^\s*#?\s*([A-Z0-9_]+)\s*=", line)
                if m and m.group(1) in cleaned:
                    key = m.group(1)
                    seen.add(key)
                    val = cleaned[key]
                    keep_empty = (
                        "DANGER_ROI", "HEIGHT_REF", "ADMIN_EMAIL", "VIEWER_EMAILS",
                        "INSTANT_ALARM", "R2_BACKUP_MODE", "DAILY_REPORT_ENABLED",
                        "FACE_WHITELIST_ENABLED", "ENABLE_WEBRTC",
                        "GDRIVE_BACKUP_MODE", "GDRIVE_WEBHOOK_URL", "GDRIVE_FOLDER_ID", "PLATE_AI_ENABLED",
                    )
                    out.append(f"{key}={val}" if val != "" or key in keep_empty else f"# {key}=")
                else:
                    out.append(line)
            for key, val in cleaned.items():
                if key not in seen and val != "":
                    out.append(f"{key}={val}")
            atomic_write(ENV_PATH, ("\n".join(out) + "\n").encode("utf-8"))
        except OSError:
            pass
    for key, val in cleaned.items():
        os.environ[key] = val
    reload_settings()


def lan_ips() -> list[str]:
    ips = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def tailscale_ip() -> str:
    """Ambil IP Tailscale (100.x.y.z) jika Tailscale terpasang & aktif."""
    exe = shutil.which("tailscale")
    if not exe and os.name == "nt":
        cand = pathlib.Path("C:/Program Files/Tailscale/tailscale.exe")
        if cand.is_file():
            exe = str(cand)
    if not exe:
        return ""
    try:
        out = subprocess.check_output([exe, "ip", "-4"], stderr=subprocess.DEVNULL, text=True, timeout=2)
        for line in out.splitlines():
            line = line.strip()
            if line:
                return line
    except Exception:
        pass
    return ""
