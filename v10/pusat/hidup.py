"""Kabar saat laptop sempat mati atau tertidur: sejak kapan, berapa lama, dan kira-kira kenapa.

Laptop yang mati tidak bisa mengirim apa pun, jadi kabar saat itu juga datang dari aplikasi di HP Android (lihat hp.py).
Di sini laptop mencatat keadaannya tiap 15 detik, lalu catatan terakhir itu dibaca saat ia menyala lagi."""
from __future__ import annotations

import json
import time

from . import alerts
from .core import WINDOWS, log
from .store import db

LAMA = 300        # berhenti sesingkat ini tanpa mendadak berarti pembaruan atau nyala ulang biasa
TIDUR = 180


def span(sec: float) -> str:
    m = max(1, round(sec / 60))
    h, d = m // 60, m // 1440
    return f"{d} hari {h % 24} jam" if d else f"{h} jam {m % 60} menit" if h else f"{m} menit"


def at(t: float) -> str:
    same = time.strftime("%Y%m%d", time.localtime(t)) == time.strftime("%Y%m%d")
    return time.strftime("%H:%M" if same else "%d/%m %H:%M", time.localtime(t))


def booted() -> float | None:
    """Kapan Windows terakhir menyala. None bila tidak diketahui."""
    if not WINDOWS:
        return None
    import ctypes
    f = ctypes.windll.kernel32.GetTickCount64
    f.restype = ctypes.c_ulonglong
    return time.time() - f() / 1000


def breathe(now: float, net: bool, ac: bool | None, bat: int | None, ac_lost: float = 0.0):
    db.set_meta("napas", json.dumps({"at": now, "net": net, "ac": ac, "bat": bat, "ac_lost": ac_lost}))


def last() -> dict:
    try:
        d = json.loads(db.meta("napas") or "{}")
        return d if isinstance(d, dict) and d.get("at") else {}
    except ValueError:
        return {}


def why(d: dict, boot: float | None) -> str:
    if d.get("ac") is False:
        since = f" sejak {at(d['ac_lost'])}" if d.get("ac_lost") else ""
        return f"listrik sudah padam{since}" + (f" dan baterai terakhir {d['bat']}%" if d.get("bat") is not None else "") + ", jadi kemungkinan baterainya habis"
    if boot and boot > d["at"]:
        return "laptopnya sendiri sempat mati atau dimulai ulang" + (", dan internet sudah putus sebelumnya" if d.get("net") is False else "")
    return "belum pasti, bisa karena listrik, laptop dimatikan, atau programnya berhenti"


def back(sudden: bool, d: dict, now: float, boot: float | None) -> str:
    """Kalimat untuk dikirim saat menyala lagi, atau kosong bila tidak perlu dikabarkan."""
    gone = now - d["at"] if d else 0
    if gone <= 0:      # belum ada catatan, atau jam laptop mundur
        return "🔌 CCTV menyala lagi setelah berhenti mendadak (listrik mati atau laptop dimulai ulang)." if sudden else ""
    if gone < LAMA:
        return "🔌 CCTV menyala lagi setelah berhenti mendadak kurang dari 5 menit." if sudden else ""
    return f"🔌 CCTV menyala lagi setelah mati {span(gone)}, sejak sekitar {at(d['at'])}.\nPenyebab: {why(d, boot)}.\nSelama itu tidak ada rekaman dan deteksi."


def started(sudden: bool):
    """Dipanggil sekali saat program menyala, sebelum catatan lama ditimpa."""
    d, now, boot = last(), time.time(), None
    try:
        boot = booted()
    except Exception:
        log.exception("Waktu nyala Windows tidak terbaca")
    text = back(sudden, d, now, boot)
    if text:
        alerts.send(text, level="waspada")
    if d and now - d["at"] >= LAMA:
        db.set_event(db.add_event("sistem", "Laptop CCTV mati", reasons=[why(d, boot)], start=d["at"]), end=now)


def slept(before: float, now: float):
    """Program tidak pernah berhenti, tetapi waktunya melompat: laptop tertidur."""
    db.set_event(db.add_event("sistem", "Laptop CCTV tertidur", start=before), end=now)
    alerts.send(f"😴 Laptop CCTV sempat tertidur {span(now - before)}, sejak sekitar {at(before)}. Selama itu tidak ada rekaman dan deteksi.\nPastikan layarnya tidak ditutup dan chargernya terpasang.", level="waspada")
