"""Masuk dan izin. Sesi acak yang bisa dicabut, kode QR sekali pakai untuk HP baru, dan pembatas tebakan password."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import threading
import time
import urllib.error

from .core import OLD_DATA, cfg, log, read_env_file
from .store import db

DAYS = 90
WEAK = {"", "admin", "password", "12345678", "123456", "ganti-password-web-ini"}
_fails: dict[str, list[float]] = {}
_codes: dict[str, tuple[float, str]] = {}
_lock = threading.Lock()


def _hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, maxmem=64 * 1024 * 1024)
    return f"{salt.hex()}${h.hex()}"


_DUMMY = _hash("x")


def _check(password: str, stored: str) -> bool:
    return hmac.compare_digest(_hash(password, bytes.fromhex(stored.split("$")[0])), stored)


def first_admin():
    """Akun pertama diambil dari .env lama. Bila belum ada, HP pertama dipasangkan lewat kode QR di laptop."""
    if db.one("SELECT 1 FROM users") or db.meta("users_imported"):
        return
    env = read_env_file()
    pw = env.get("WEB_PASS", "")
    if pw.lower() not in WEAK:
        db.x("INSERT INTO users VALUES(?,?,?,?)", (env.get("WEB_USER") or "admin").lower(), _hash(pw), "admin", time.time())
    db.set_meta("users_imported", "1")


def set_user(name: str, password: str, role: str):
    name = name.strip().lower()
    if not 2 <= len(name) <= 80 or any(c.isspace() for c in name):
        raise ValueError("Nama pengguna 2 sampai 80 huruf, tanpa spasi")
    if role not in ("admin", "petugas", "penonton"):
        raise ValueError("Peran tidak dikenal")
    if len(password) < 8 or password.lower() in WEAK or password.lower() == name:
        raise ValueError("Password minimal 8 huruf dan tidak mudah ditebak")
    old = db.one("SELECT role FROM users WHERE name=?", name)
    if old and old["role"] == "admin" and role != "admin" and _admins() <= 1:
        raise ValueError("Harus ada minimal satu admin")
    db.x("INSERT INTO users VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET pass=excluded.pass, role=excluded.role", name, _hash(password), role, time.time())
    db.x("DELETE FROM sessions WHERE name=?", name)  # password berganti: semua HP akun ini masuk ulang


def _admins() -> int:
    return db.one("SELECT count(*) n FROM users WHERE role='admin'")["n"]


def drop_user(name: str):
    u = db.one("SELECT role FROM users WHERE name=?", name)
    if u and u["role"] == "admin" and _admins() <= 1:
        raise ValueError("Harus ada minimal satu admin")
    db.x("DELETE FROM users WHERE name=?", name)
    two_factor_off(name)
    db.x("DELETE FROM sessions WHERE name=?", name)


# --- kode dua langkah (TOTP, cocok dengan Google Authenticator dan sejenisnya)
_pending: dict[str, str] = {}


def totp(secret: str, step: int) -> str:
    h = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000:06d}"


def _code_step(secret: str, code: str) -> int:
    """Nomor langkah waktu bila kodenya cocok, 0 bila tidak. Jam HP boleh meleset setengah menit."""
    now = int(time.time() // 30)
    return next((s for s in (now, now - 1, now + 1) if hmac.compare_digest(totp(secret, s), code.strip().replace(" ", "").encode("ascii", "ignore").decode())), 0)


def two_factor(name: str) -> bool:
    return bool(db.meta("totp:" + name))


def two_factor_begin(name: str) -> tuple[str, str]:
    if not db.one("SELECT 1 FROM users WHERE name=?", name):
        raise ValueError("Akun tidak ada")
    _pending[name] = s = base64.b32encode(secrets.token_bytes(20)).decode()
    return s, f"otpauth://totp/CCTV:{name}?secret={s}&issuer=CCTV"


def two_factor_confirm(name: str, code: str):
    s = _pending.get(name)
    if not s or not _code_step(s, code):
        raise ValueError("Kode belum cocok. Pastikan jam HP otomatis, lalu coba kode terbaru.")
    db.set_meta("totp:" + name, s)
    _pending.pop(name, None)


def two_factor_off(name: str):
    db.x("DELETE FROM meta WHERE k IN (?,?)", "totp:" + name, "totp_last:" + name)


# --- pembatas tebakan
def blocked(ip: str) -> int:
    now = time.time()
    with _lock:
        mine = _fails[ip] = [t for t in _fails.get(ip, []) if now - t < 900]
        total = sum(len(v) for v in _fails.values())
        if not mine:
            _fails.pop(ip)
        if len(mine) >= 6 or total >= 60:  # juga menahan tebakan dari banyak alamat sekaligus
            return int(900 - (now - mine[0])) if mine else 60
    return 0


def failed(ip: str):
    with _lock:
        _fails.setdefault(ip, []).append(time.time())
        n = len(_fails[ip])
    if n == 6:
        from . import alerts
        alerts.send(f"🔒 Ada yang 6 kali salah password dari alamat {ip}. Ditahan 15 menit.", level="waspada")


# --- sesi
def new_session(name: str, role: str, device: str = "", days: float = DAYS) -> str:
    tok = secrets.token_urlsafe(32)
    now = time.time()
    db.x("DELETE FROM sessions WHERE expires<?", now)
    db.x("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)", _tok(tok), name, role, device[:120], now, now, now + days * 86400)
    return tok


def _tok(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def session(token: str) -> dict | None:
    if not token or len(token) > 200:
        return None
    s = db.one("SELECT * FROM sessions WHERE hash=? AND expires>?", _tok(token), time.time())
    if s and time.time() - s["seen"] > 300:
        db.x("UPDATE sessions SET seen=?, expires=max(expires, ?) WHERE hash=?", time.time(), time.time() + (DAYS * 86400 if s["expires"] - s["created"] > 86400 * 2 else 0), s["hash"])
    return s


def login(name: str, password: str, ip: str, device: str = "", code: str = "") -> tuple[str, dict]:
    wait = blocked(ip)
    if wait:
        raise PermissionError(f"Terlalu banyak percobaan. Coba lagi {max(1, wait // 60)} menit lagi.")
    name = name.strip().lower()
    u = db.one("SELECT * FROM users WHERE name=?", name)
    ok = _check(password[:500], u["pass"] if u else _DUMMY) and bool(u)
    role = u["role"] if ok else _supabase(name, password)
    if not role:
        failed(ip)
        raise PermissionError("Nama atau password salah")
    if two_factor(name):
        if not code:
            raise PermissionError("Kode 6 angka dari aplikasi autentikator dibutuhkan")
        with _lock:
            step = _code_step(db.meta("totp:" + name), code)
            good = step > int(db.meta("totp_last:" + name) or 0)   # satu kode hanya berlaku sekali
            if good:
                db.set_meta("totp_last:" + name, str(step))
        if not good:
            failed(ip)
            raise PermissionError("Kode 6 angka salah atau sudah dipakai")
    with _lock:
        _fails.pop(ip, None)
    db.audit(name, "masuk", device, ip)
    return new_session(name, role, device), {"name": name, "role": role}


def _supabase(email: str, password: str) -> str:
    """Akun Supabase lama tetap bisa masuk, tetapi hanya email yang terdaftar di pengaturan."""
    if not (cfg.supabase_url and cfg.supabase_key and "@" in email):
        return ""
    listed = lambda s: {e.strip().lower() for e in s.split(",") if e.strip()}
    role = "admin" if email in listed(cfg.admin_emails) else "penonton" if email in listed(cfg.viewer_emails) else ""
    if not role:
        return ""
    from .alerts import http
    try:
        d = json.loads(http(f"{cfg.supabase_url.rstrip('/')}/auth/v1/token?grant_type=password", {"email": email, "password": password}, {"apikey": cfg.supabase_key}, timeout=12))
        return role if d.get("access_token") and str((d.get("user") or {}).get("email", email)).lower() == email else ""
    except urllib.error.HTTPError:
        return ""
    except Exception as e:
        log.warning("Supabase tidak terjangkau: %s", e)
        raise PermissionError("Server login Supabase tidak terjangkau. Pakai kode QR dari laptop atau tautan dari Telegram.") from None


def telegram(data: str, ip: str, device: str) -> tuple[str, dict]:
    """Masuk dari tombol Live di dalam Telegram. Tanda tangannya dibuat Telegram dengan token bot ini,
    dan hanya pemilik chat yang terdaftar di pengaturan yang diterima."""
    import urllib.parse
    if blocked(ip):
        raise PermissionError("Terlalu banyak percobaan. Coba lagi nanti.")
    try:
        d = dict(urllib.parse.parse_qsl(data, strict_parsing=True))
        sign = d.pop("hash")
        key = hmac.new(b"WebAppData", cfg.telegram_token.encode(), hashlib.sha256).digest()
        good = bool(cfg.telegram_token) and hmac.compare_digest(hmac.new(key, "\n".join(f"{k}={d[k]}" for k in sorted(d)).encode(), hashlib.sha256).hexdigest(), sign)
        uid = str(json.loads(d["user"])["id"])
        fresh = -60 < time.time() - float(d["auth_date"]) < 3600
    except (ValueError, KeyError, TypeError):
        good = fresh = False
        uid = ""
    if not good or uid not in [c.strip() for c in cfg.telegram_chat.split(",")]:
        failed(ip)
        raise PermissionError("Akun Telegram ini tidak terdaftar sebagai pemilik CCTV")
    if not fresh:
        raise PermissionError("Tombol ini sudah lama. Ketik /live di bot untuk tombol baru.")
    name = f"telegram-{uid}"
    db.audit(name, "buka live di Telegram", device, ip)
    return new_session(name, "admin", device or "Telegram", days=1), {"name": name, "role": "admin"}


# --- kode QR / tautan sekali pakai
def new_code(role: str = "admin", minutes: float = 10) -> str:
    now = time.time()
    with _lock:
        for k in [k for k, v in _codes.items() if v[0] < now]:
            del _codes[k]
        while len(_codes) > 20:
            _codes.pop(next(iter(_codes)))
        code = secrets.token_urlsafe(18)
        _codes[code] = (now + minutes * 60, role)
    return code


def use_code(code: str, ip: str, device: str) -> tuple[str, dict]:
    if blocked(ip):
        raise PermissionError("Terlalu banyak percobaan. Coba lagi nanti.")
    with _lock:
        exp, role = _codes.pop(code, (0, ""))
    if exp < time.time():
        failed(ip)
        raise PermissionError("Kode sudah dipakai atau kedaluwarsa. Buat kode baru.")
    name = f"hp-{secrets.token_hex(2)}"
    db.audit(name, "HP baru dipasangkan", device, ip)
    from . import alerts
    alerts.send(f"📱 HP baru terhubung ke CCTV ({device[:60] or 'tidak dikenal'}). Kalau bukan kamu, cabut di Atur > Perangkat.", level="waspada")
    return new_session(name, role, device), {"name": name, "role": role}
