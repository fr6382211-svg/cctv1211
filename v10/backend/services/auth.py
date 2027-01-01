"""Autentikasi & RBAC Ketat v10 (Supabase Auth + Fallback Lokal).
- Admin: cfg.ADMIN_EMAIL (cctv@fathur.id) -> akses penuh termasuk menu Atur
- Viewer: semua akun lain -> View-Only (HTTP 403 untuk semua endpoint Admin)"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import os
import threading
import time
import urllib.error
import urllib.request
from ..settings import IS_VERCEL, atomic_write, cfg

_cache_lock = threading.Lock()
_token_cache: dict[str, tuple[float, dict]] = {}


def role_for_email(email: str) -> str:
    em = (email or "").strip().lower()
    if not em:
        return "viewer"
    admins = {e.strip().lower() for e in (cfg.ADMIN_EMAIL or "").split(",") if e.strip()}
    if em in admins:
        return "admin"
    return "viewer"


_secret_lock = threading.Lock()
_secret_cache: dict[str, bytes] = {}

# Nilai bawaan .env.example; jangan pernah diterima dari internet.
PLACEHOLDER_WEB_PASS = "ganti-password-web-ini"


def _server_secret() -> bytes:
    """Kunci acak per server untuk menandatangani token (tidak pernah memakai nilai tetap di kode)."""
    if IS_VERCEL:
        seed = cfg.SUPABASE_SECRET_KEY or cfg.WEB_PASS or cfg.TELEGRAM_TOKEN
        if seed:
            return hashlib.sha256(b"cctv-v10-token|" + seed.encode("utf-8")).digest()
    path = cfg.DATA_DIR / "auth_secret.key"
    with _secret_lock:
        cached = _secret_cache.get(str(path))
        if cached:
            return cached
        key = b""
        try:
            key = binascii.unhexlify(path.read_bytes().strip())
        except (OSError, binascii.Error):
            pass
        if len(key) < 32:
            key = secrets.token_bytes(32)
            try:
                atomic_write(path, binascii.hexlify(key))
                os.chmod(path, 0o600)
            except OSError:
                pass  # tetap aman: kunci acak hanya berlaku selama proses ini hidup
        _secret_cache[str(path)] = key
        return key


def _sign(purpose: str, raw: str) -> str:
    # WEB_PASS ikut dicampur agar mengganti password langsung membatalkan token lama.
    msg = f"{purpose}|{hashlib.sha256(cfg.WEB_PASS.encode('utf-8')).hexdigest()}|{raw}"
    return hmac.new(_server_secret(), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def _local_token(email: str) -> str:
    raw = f"{email}|{int(time.time() // 86400)}"
    return base64.urlsafe_b64encode(f"{raw}|{_sign('local', raw)}".encode()).decode()


def _verify_local_token(tok: str) -> dict | None:
    try:
        email, day_s, sig = base64.urlsafe_b64decode(tok.encode()).decode().rsplit("|", 2)
        age = int(time.time() // 86400) - int(day_s)
        if 0 <= age <= 2 and hmac.compare_digest(sig, _sign("local", f"{email}|{day_s}")):
            return {"email": email, "role": "admin"}
    except Exception:
        pass
    return None


def create_tg_webapp_token(ttl_sec: int = 86400) -> str:
    """Buat token bertanda tangan HMAC (berlaku 24 jam) untuk Telegram Mini App Live Video tanpa login ulang."""
    raw = f"tg|{int(time.time()) + max(300, int(ttl_sec))}"
    return base64.urlsafe_b64encode(f"{raw}|{_sign('tg', raw)}".encode("utf-8")).decode("ascii")


def verify_tg_webapp_token(tok: str) -> dict | None:
    try:
        prefix, exp_s, sig = base64.urlsafe_b64decode(tok.encode("ascii")).decode("utf-8").split("|", 2)
        if prefix != "tg" or int(exp_s) < int(time.time()):
            return None
        if hmac.compare_digest(sig, _sign("tg", f"tg|{exp_s}")):
            return {"email": cfg.ADMIN_EMAIL.split(",")[0].strip() or "admin@local", "role": "admin", "via": "telegram_webapp"}
    except Exception:
        pass
    return None


# --- Pembatas percobaan login (per alamat IP) ---
LOGIN_MAX_FAILS = 8
LOGIN_WINDOW_SEC = 600.0
_fail_lock = threading.Lock()
_login_fails: dict[str, list[float]] = {}


def login_retry_after(ip: str) -> int:
    """Sisa detik sebelum IP ini boleh mencoba login lagi (0 = boleh)."""
    now = time.time()
    with _fail_lock:
        fails = [t for t in _login_fails.get(ip, []) if now - t < LOGIN_WINDOW_SEC]
        if fails:
            _login_fails[ip] = fails
        else:
            _login_fails.pop(ip, None)
        if len(fails) < LOGIN_MAX_FAILS:
            return 0
        return max(1, int(LOGIN_WINDOW_SEC - (now - fails[0])))


def record_login_result(ip: str, ok: bool):
    with _fail_lock:
        if ok:
            _login_fails.pop(ip, None)
            return
        if len(_login_fails) >= 2048 and ip not in _login_fails:
            _login_fails.pop(next(iter(_login_fails)), None)
        _login_fails.setdefault(ip, []).append(time.time())


def sign_in(email: str, password: str) -> dict:
    em = (email or "").strip().lower()
    if cfg.SUPABASE_URL and cfg.SUPABASE_PUBLISHABLE_KEY:
        req = urllib.request.Request(
            f"{cfg.SUPABASE_URL}/auth/v1/token?grant_type=password",
            data=json.dumps({"email": em, "password": password}).encode("utf-8"),
            headers={
                "apikey": cfg.SUPABASE_PUBLISHABLE_KEY,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12.0) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            tok = d.get("access_token") or ""
            if not tok:
                raise PermissionError("Login gagal.")
            return {
                "ok": True,
                "access_token": tok,
                "refresh_token": d.get("refresh_token") or "",
                "email": em,
                "role": role_for_email(em),
            }
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                raise ConnectionError(f"Server login Supabase sedang sibuk (HTTP {e.code}). Coba lagi sebentar.")
            raise PermissionError("Email atau password salah.")
        except OSError:
            # Internet rumah putus: akun lokal (WEB_USER/WEB_PASS) tetap bisa dipakai lewat Wi-Fi.
            if not (cfg.WEB_PASS and em == cfg.WEB_USER.lower()):
                raise ConnectionError("Tidak bisa menghubungi server login. Periksa internet, atau masuk dengan akun lokal.")
    ok = (
        secrets.compare_digest(em.encode(), cfg.WEB_USER.lower().encode())
        and cfg.WEB_PASS
        and secrets.compare_digest(password.encode(), cfg.WEB_PASS.encode())
    )
    if not ok:
        raise PermissionError("Username atau password salah.")
    return {"ok": True, "access_token": _local_token(em), "refresh_token": "", "email": em, "role": "admin"}


def refresh_session(refresh_token: str) -> dict | None:
    if not (cfg.SUPABASE_URL and cfg.SUPABASE_PUBLISHABLE_KEY and refresh_token):
        return None
    req = urllib.request.Request(
        f"{cfg.SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
        data=json.dumps({"refresh_token": refresh_token}).encode("utf-8"),
        headers={"apikey": cfg.SUPABASE_PUBLISHABLE_KEY, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        tok = d.get("access_token") or ""
        em = str((d.get("user") or {}).get("email") or "").lower()
        if tok:
            return {"ok": True, "access_token": tok, "refresh_token": d.get("refresh_token") or refresh_token, "email": em, "role": role_for_email(em)}
    except Exception:
        pass
    return None


def verify_token(token: str) -> dict | None:
    if not token:
        return None
    tg_u = verify_tg_webapp_token(token)
    if tg_u:
        return tg_u
    loc = _verify_local_token(token)
    if loc:
        return loc
    now = time.time()
    with _cache_lock:
        cached = _token_cache.get(token)
    if cached and cached[0] > now:
        return dict(cached[1])
    if not (cfg.SUPABASE_URL and cfg.SUPABASE_PUBLISHABLE_KEY):
        return None
    req = urllib.request.Request(
        f"{cfg.SUPABASE_URL}/auth/v1/user",
        headers={"apikey": cfg.SUPABASE_PUBLISHABLE_KEY, "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8.0) as r:
            u = json.loads(r.read().decode("utf-8", "ignore"))
        em = str(u.get("email") or "").lower()
        if em:
            info = {"email": em, "role": role_for_email(em)}
            with _cache_lock:
                if len(_token_cache) >= 256:
                    for k in [k for k, v in _token_cache.items() if v[0] <= now - 3600]:
                        _token_cache.pop(k, None)
                    if len(_token_cache) >= 256:
                        _token_cache.pop(next(iter(_token_cache)), None)
                _token_cache[token] = (now + 300.0, info)
            return info
    except urllib.error.HTTPError:
        with _cache_lock:
            _token_cache.pop(token, None)
    except Exception:
        # Supabase tak terjangkau (internet putus): token yang sudah pernah sah tetap diterima sampai masa berlakunya habis.
        if cached and _jwt_exp(token) > now:
            return dict(cached[1])
    return None


def _jwt_exp(token: str) -> float:
    try:
        seg = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))).get("exp") or 0)
    except Exception:
        return 0.0


def list_roles() -> dict:
    return {
        "admin_email": cfg.ADMIN_EMAIL,
        "viewer_emails": list(cfg.VIEWER_EMAILS),
    }


def create_viewer_account(email: str, password: str) -> tuple[bool, str]:
    """Buat akun keluarga View-Only di Supabase Auth dan tambahkan ke VIEWER_EMAILS."""
    em = (email or "").strip().lower()
    if "@" not in em or len(password or "") < 6:
        return False, "Gunakan email valid & password minimal 6 karakter."
    if role_for_email(em) == "admin":
        return False, "Email ini sudah menjadi Admin."
    if cfg.SUPABASE_URL and cfg.SUPABASE_SECRET_KEY:
        try:
            req = urllib.request.Request(
                f"{cfg.SUPABASE_URL}/auth/v1/admin/users",
                data=json.dumps({"email": em, "password": password, "email_confirm": True}).encode("utf-8"),
                headers={
                    "apikey": cfg.SUPABASE_SECRET_KEY,
                    "Authorization": f"Bearer {cfg.SUPABASE_SECRET_KEY}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            urllib.request.urlopen(req, timeout=15.0).read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")
            if "already" not in body.lower():
                return False, f"Supabase HTTP {e.code}: {body[:120]}"
        except Exception as e:
            return False, str(e)
    cur = list(cfg.VIEWER_EMAILS)
    if em not in cur:
        cur.append(em)
        cfg.update_env({"VIEWER_EMAILS": ",".join(cur)})
    return True, f"Akun View-Only '{em}' aktif! Menu Atur otomatis terkunci untuk akun ini."
