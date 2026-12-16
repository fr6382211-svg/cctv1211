"""Autentikasi & RBAC Ketat v10 (Supabase Auth + Fallback Lokal).
- Admin: cfg.ADMIN_EMAIL (cctv@fathur.id) -> akses penuh termasuk menu Atur
- Viewer: semua akun lain -> View-Only (HTTP 403 untuk semua endpoint Admin)"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from ..settings import cfg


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
    loc = _verify_local_token(token)
    if loc:
        return loc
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
            return {"email": em, "role": role_for_email(em)}
    except Exception:
        pass
    return None
