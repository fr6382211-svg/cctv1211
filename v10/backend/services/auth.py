"""Autentikasi & RBAC Ketat v10 (Supabase Auth + Fallback Lokal).
- Admin: cfg.ADMIN_EMAIL (cctv@fathur.id) -> akses penuh termasuk menu Atur
- Viewer: semua akun lain -> View-Only (HTTP 403 untuk semua endpoint Admin)"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from ..settings import cfg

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


def _local_token(email: str) -> str:
    day = int(time.time() // 86400)
    raw = f"{email}|{day}"
    sig = hmac.new((cfg.WEB_PASS or "v10-dev").encode(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{raw}|{sig}".encode()).decode()


def _verify_local_token(tok: str) -> dict | None:
    try:
        dec = base64.urlsafe_b64decode(tok.encode()).decode()
        email, day_s, sig = dec.split("|", 2)
        day = int(day_s)
        now_day = int(time.time() // 86400)
        if abs(now_day - day) > 2:
            return None
        expected = hmac.new((cfg.WEB_PASS or "v10-dev").encode(), f"{email}|{day}".encode(), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(sig, expected):
            return {"email": email, "role": "admin"}
    except Exception:
        pass
    return None


def create_tg_webapp_token(ttl_sec: int = 86400) -> str:
    """Buat token bertanda tangan HMAC (berlaku 24 jam) untuk Telegram Mini App Live Video tanpa login ulang."""
    secret = (cfg.TELEGRAM_TOKEN or cfg.WEB_PASS or "v16-tg-live").encode("utf-8")
    exp = int(time.time()) + max(300, int(ttl_sec))
    raw = f"tg|{exp}"
    sig = hmac.new(secret, raw.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{raw}|{sig}".encode("utf-8")).decode("ascii")


def verify_tg_webapp_token(tok: str) -> dict | None:
    try:
        dec = base64.urlsafe_b64decode(tok.encode("ascii")).decode("utf-8")
        prefix, exp_s, sig = dec.split("|", 2)
        if prefix != "tg":
            return None
        if int(exp_s) < int(time.time()):
            return None
        secret = (cfg.TELEGRAM_TOKEN or cfg.WEB_PASS or "v16-tg-live").encode("utf-8")
        expected = hmac.new(secret, f"tg|{exp_s}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(sig, expected):
            return {"email": cfg.ADMIN_EMAIL or "admin@local", "role": "admin", "via": "telegram_webapp"}
    except Exception:
        pass
    return None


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
        except urllib.error.HTTPError:
            raise PermissionError("Email atau password salah.")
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
                    for k in [k for k, v in _token_cache.items() if v[0] <= now]:
                        _token_cache.pop(k, None)
                    if len(_token_cache) >= 256:
                        _token_cache.pop(next(iter(_token_cache)), None)
                _token_cache[token] = (now + 300.0, info)
            return info
    except Exception:
        pass
    return None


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
    if em == cfg.ADMIN_EMAIL:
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
