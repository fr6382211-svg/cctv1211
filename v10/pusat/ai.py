"""Asisten AI (opsional, teks saja). Gambar tidak pernah dikirim ke luar."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error

from .alerts import http
from .core import cfg
from .profile import describe
from .store import db

_rest: dict[str, float] = {}
_lock = threading.Lock()
last_error = ""


def ready() -> bool:
    return bool(cfg.ai_keys)


def ask(prompt: str, system: str = "", max_tokens: int = 700) -> str:
    global last_error
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    for key in [k.strip() for k in cfg.ai_keys.split(",") if k.strip()]:
        if time.time() < _rest.get(key, 0):
            continue
        try:
            d = json.loads(http(cfg.ai_url.rstrip("/") + "/chat/completions", {"model": cfg.ai_model, "messages": msgs, "max_tokens": max_tokens},
                                {"Authorization": f"Bearer {key}"}, timeout=30))
            text = re.sub(r"<think>.*?</think>", "", str(d["choices"][0]["message"].get("content") or ""), flags=re.S).strip()
            if text:
                last_error = ""
                return text
            last_error = "AI menjawab kosong"
        except urllib.error.HTTPError as e:
            last_error = f"AI menolak (HTTP {e.code})"
            with _lock:
                _rest[key] = time.time() + (600 if e.code in (401, 402, 403) else 60)
        except Exception as e:
            last_error = f"AI tidak terjangkau ({e.__class__.__name__})"
    return ""


def events_text(hours: float = 24, limit: int = 120) -> str:
    rows = db.events(limit=limit, start=time.time() - hours * 3600)
    return "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(r['start']))} {r['who'] or r['label']} [{r['level']}] {', '.join(r['reasons'])} {describe(r['profile'])} {r['plate']}".strip() for r in reversed(rows))


def plates_text(n: int = 12) -> str:
    return "; ".join(f"{p['plate']}{' (' + p['owner'] + ')' if p['owner'] else ''} {p['seen']} kali" for p in db.q("SELECT * FROM plates ORDER BY seen DESC LIMIT ?", n))


def question(q: str) -> str:
    if not ready():
        return "Asisten AI belum diatur. Isi API key di Atur > Asisten AI."
    return ask(f"Catatan kejadian CCTV 48 jam terakhir:\n{events_text(48) or '(tidak ada kejadian)'}\n\nPlat yang paling sering terlihat: {plates_text() or '(belum ada)'}\n\nPertanyaan pemilik rumah: {q[:600]}",
               "Jawab singkat dalam bahasa Indonesia. Pakai hanya catatan yang diberikan. Kalau catatannya tidak memuat jawabannya, katakan begitu.") or f"Maaf, {last_error or 'AI sedang tidak menjawab'}."
