"""Asisten AI (opsional, teks saja). Gambar tidak pernah dikirim ke luar."""
from __future__ import annotations

import http.client as http_client
import json
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
from email.utils import parsedate_to_datetime

from .alerts import http
from .core import cfg, log, mask
from .profile import describe
from .store import db

RETRY = (408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529)      # gangguan sesaat; selain ini mengulang tidak akan membantu
DENIED = {401: "API key ditolak", 402: "saldo atau kuotanya habis", 403: "akses ditolak"}
HEMAT = ("deepseek-hemat:v4-flash", "deepseek-hemat:flash", "deepseek-hemat", "deepseek-hemat:fast", "deepseek-hemat:night")      # kelompok model di layanan bawaan, saling menggantikan
LEAST = 600                        # jatah kata terkecil: model yang berpikir dulu menghabiskannya sebelum menjawab
_plain: set[tuple] = set()         # (alamat, model) yang menolak setelan "thinking"
TRIES = 2                          # per model dan kunci, lalu pindah ke cadangan
_rest: dict[tuple, tuple[float, bool]] = {}      # (alamat, model atau '', kunci atau '') -> (sampai kapan, hanya gangguan sesaat)
_lock = threading.Lock()
last_error = ""
state = {"model": "", "at": 0.0, "switched": "", "calls": 0, "failed": 0}


class _Short(Exception):
    """Jatah katanya habis sebelum ada jawaban."""


class _Stop(Exception):
    """Jalur ini tidak bisa dipakai sekarang. Pindah ke jalur berikutnya."""


def ready() -> bool:
    return bool(cfg.ai_keys or (cfg.ai2_url and cfg.ai2_model and cfg.ai2_keys))


def _list(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def routes() -> list[tuple[str, str, str]]:
    """(alamat, model, kunci) menurut urutan dicoba: model utama, model cadangan, lalu layanan cadangan bila diisi."""
    main = _list(cfg.ai_model)[:1]
    out = [(cfg.ai_url.rstrip("/"), m, k) for m in dict.fromkeys(main + (_list(cfg.ai_backup) or [m for m in HEMAT if main and main[0] in HEMAT])) for k in _list(cfg.ai_keys)]
    if cfg.ai2_url:
        out += [(cfg.ai2_url.rstrip("/"), m, k) for m in _list(cfg.ai2_model) for k in _list(cfg.ai2_keys)]
    return out


def _resting(url: str, model: str, key: str, urgent: bool) -> bool:
    now = time.time()
    return any(t > now and not (urgent and brief) for t, brief in (_rest.get(k, (0, True)) for k in ((url, "", key), (url, model, ""), (url, model, key))))


def _pause(where: tuple, seconds: float, brief: bool):
    with _lock:
        _rest[where] = (time.time() + seconds, brief)


def _after(e: urllib.error.HTTPError) -> float | None:
    """Isi header Retry-After dalam detik, bila ada."""
    raw = (e.headers.get("Retry-After") or "") if e.headers else ""
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def _said(raw: bytes | str, key: str) -> str:
    """Kalimat kesalahan dari layanan, tanpa kunci dan tanpa halaman web."""
    try:
        d = json.loads(raw)
        d = d.get("error") or d.get("message") or d.get("detail") or ""
        d = d.get("message") or "" if isinstance(d, dict) else d
    except (ValueError, AttributeError):
        return ""
    return mask(str(d).replace(key, "***"))[:120].strip() if d else ""


def _why(e: urllib.error.HTTPError, key: str) -> str:
    try:
        said = _said(e.read(4000), key)
    except Exception:      # isi jawabannya putus di tengah
        said = ""
    return f"HTTP {e.code}" + (f", {DENIED[e.code]}" if e.code in DENIED else "") + (f": {said}" if said else "")


def _once(url: str, model: str, key: str, msgs: list, max_tokens: int, timeout: float, plain: bool = False) -> str:
    ask = {"model": model, "messages": msgs, "max_tokens": max_tokens, "stream": False}
    if "deepseek" in model.lower() and not plain:
        ask["thinking"] = {"type": "disabled"}      # bawaannya berpikir dulu: lambat, dan jawabannya kosong bila jatahnya habis
    d = json.loads(http(url + "/chat/completions", ask, {"Authorization": f"Bearer {key}"}, timeout=timeout))
    if not isinstance(d, dict) or not d.get("choices"):      # sebagian layanan membalas 200 berisi pesan kesalahan
        raise ValueError(_said(json.dumps(d), key) or "jawaban tidak dikenal")
    c = d["choices"][0]
    text = re.sub(r"<think>.*?(</think>|$)", "", str((c.get("message") or {}).get("content") or ""), flags=re.S).strip()
    if not text and c.get("finish_reason") == "length":
        raise _Short
    return text


def _net(e: OSError) -> str:
    """Kenapa tidak tersambung. "Tidak terjangkau" saja tidak memberi tahu apa yang harus dibetulkan."""
    w = e.reason if isinstance(e, urllib.error.URLError) and isinstance(e.reason, OSError) else e
    if isinstance(w, TimeoutError):
        return "terlalu lama menjawab"
    if isinstance(w, socket.gaierror):
        return "alamatnya tidak ditemukan, periksa internet atau alamat layanan AI"
    if isinstance(w, ssl.SSLCertVerificationError):
        return "sertifikatnya ditolak laptop, periksa jam laptop"
    if isinstance(w, ConnectionRefusedError):
        return "sambungannya ditolak"
    return f"sambungannya putus ({type(w).__name__})"


def _try(route: tuple[str, str, str], msgs: list, max_tokens: int, end: float, cap: float = 25) -> str:
    """Satu jalur, diulang bila gangguannya sesaat. Melempar _Stop bila harus pindah."""
    url, model, key = route
    n, max_tokens, plain = 0, max(max_tokens, LEAST), (url, model) in _plain
    while n < TRIES:
        left = end - time.time()
        if left < 2:
            raise _Stop("waktunya habis")
        wait = None
        try:
            text = _once(url, model, key, msgs, max_tokens, min(cap, left), plain)
            if plain:      # terbukti diterima tanpa setelan itu
                _plain.add((url, model))
            if text:
                return text
            raise _Stop("menjawab kosong")
        except _Short:
            if max_tokens >= 4000:
                raise _Stop("jawabannya habis di pikirannya") from None
            max_tokens = 4000
            continue
        except urllib.error.HTTPError as e:
            why = _why(e, key)
            if e.code in (400, 422) and "deepseek" in model.lower() and not plain:
                plain = True      # mungkin setelan "thinking" yang ditolak
                continue
            if e.code in DENIED:
                _pause((url, "", key), 600, False)
                raise _Stop(why) from None
            if e.code not in RETRY:      # misalnya model tidak dikenal: kunci lain juga akan ditolak
                once = e.code in (400, 413, 422)      # bisa jadi hanya permintaan ini yang salah
                _pause((url, model, ""), 60 if once else 900, once)
                raise _Stop(why) from None
            wait = _after(e)
            if e.code == 429 and (wait is None or wait > 5):
                _pause(route, min(3600, wait or 60), True)
                raise _Stop(why + ", batas pemakaian tercapai") from None
        except _Stop:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, http_client.HTTPException) as e:
            why = _net(e) if isinstance(e, OSError) else "jawabannya rusak" + (f": {e}" if type(e) is ValueError else "")
            if why == "terlalu lama menjawab":      # mengulang hanya menghabiskan waktu yang bisa dipakai model lain
                _pause(route, 60, True)
                raise _Stop(why) from None
        pause = wait if wait is not None else 2 ** n * random.uniform(.5, 1)
        n += 1
        if n == TRIES or time.time() + pause + 2 > end:
            _pause(route, 60, True)
            raise _Stop(why)
        time.sleep(pause)
    raise _Stop("tidak menjawab")


def ask(prompt: str, system: str = "", max_tokens: int = 700, budget: float = 40, urgent: bool = False) -> str:
    """Jawaban AI, atau kosong bila semua jalur gagal. budget: paling lama menunggu dalam detik, untuk semua percobaan.
    urgent: ditunggu orang, jadi jalur yang baru saja terganggu sesaat tetap dicoba."""
    global last_error
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    end, failed = time.time() + budget, []
    todo = [r for r in routes() if not _resting(*r, urgent)]
    fresh = bool(todo)
    todo = todo or (routes() if urgent else [])      # ditunggu orang dan semuanya istirahat: dicoba saja, siapa tahu saldonya baru diisi
    for route in todo:
        if fresh and _resting(*route, urgent):      # kuncinya baru saja ditolak di model sebelumnya
            continue
        if end - time.time() < 2:
            break
        try:
            text = _try(route, msgs, max_tokens, end, 25 if route == todo[-1] else max(8, (end - time.time()) / 2))      # sisakan waktu untuk model berikutnya
        except _Stop as e:
            failed.append(f"{route[1]}: {e}")
            log.warning("AI %s di %s gagal: %s", route[1], urllib.parse.urlsplit(route[0]).hostname, e)
            continue
        with _lock:
            state.update(model=route[1], at=time.time(), calls=state["calls"] + 1, switched=failed[-1] if failed else "")
        if failed:
            log.info("AI dijawab oleh %s", route[1])
        last_error = ""
        return text
    with _lock:
        state["failed"] += 1
    if failed:
        last_error = "AI gagal, " + failed[-1]
    elif not last_error:
        last_error = "AI sedang diistirahatkan sebentar"
    return ""


def check() -> tuple[bool | None, str]:
    """Coba tiap model sekali, untuk periksa diri."""
    if not ready():
        return None, "belum diatur"
    good, bad, end = [], [], time.time() + 60
    for url, model in dict.fromkeys((u, m) for u, m, _ in routes()):
        if good and not cfg.ai_backup and url == cfg.ai_url.rstrip("/"):      # cadangan bawaan cukup satu yang menjawab
            continue
        why = "belum sempat dicoba"
        for key in (k for u, m, k in routes() if (u, m) == (url, model)):
            try:
                _try((url, model, key), [{"role": "user", "content": "Balas satu kata: siap"}], 200, min(end, time.time() + 25))
                break
            except _Stop as e:
                why = str(e)
        else:
            bad.append(f"{model} gagal ({why})")
            continue
        good.append(model)
    return bool(good), ", ".join(([f"{' dan '.join(good)} menjawab"] if good else []) + bad)


def events_text(hours: float = 24, limit: int = 120) -> str:
    rows = db.events(limit=limit, start=time.time() - hours * 3600)
    return "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(r['start']))} {r['who'] or r['label']} [{r['level']}] {', '.join(r['reasons'])} {describe(r['profile'])} {r['plate']}".strip() for r in reversed(rows))


def plates_text(n: int = 12) -> str:
    return "; ".join(f"{p['plate']}{' (' + p['owner'] + ')' if p['owner'] else ''} {p['seen']} kali" for p in db.q("SELECT * FROM plates ORDER BY seen DESC LIMIT ?", n))


def question(q: str) -> str:
    if not ready():
        return "Asisten AI belum diatur. Isi API key di Atur > Asisten AI."
    got = ask(f"Catatan kejadian CCTV 48 jam terakhir:\n{events_text(48) or '(tidak ada kejadian)'}\n\nPlat yang paling sering terlihat: {plates_text() or '(belum ada)'}\n\nPertanyaan pemilik rumah: {q[:600]}",
              "Jawab singkat dalam bahasa Indonesia. Pakai hanya catatan yang diberikan. Kalau catatannya tidak memuat jawabannya, katakan begitu.", urgent=True)
    if got:
        return got
    rows = events_text(24, 10)
    return f"Maaf, AI sedang tidak menjawab ({last_error})." + (f"\nIni kejadian terakhir dari catatan laptop:\n{rows}" if rows else "\nTidak ada kejadian dalam 24 jam terakhir.")
