"""Kabar pagi: satu pesan berisi kejadian semalam, kondisi kamera, sisa Drive, dan cuaca."""
from __future__ import annotations

import time

from . import cuaca, periksa, vault
from .core import cfg
from .store import db


def text(now: float | None = None) -> str:
    from .camera import reader
    from .report import downtime
    now = now or time.time()
    t = time.localtime(now)
    mid = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    start = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - 1, 18, 0, 0, 0, 0, -1))
    hi = "pagi" if t.tm_hour < 11 else "siang" if t.tm_hour < 15 else "sore" if t.tm_hour < 18 else "malam"
    ev = [e for e in db.events(500, start=start, end=min(now, mid + 11 * 3600)) if e["kind"] not in ("sistem", "gerakan")]
    hm = lambda s: time.strftime("%H.%M", time.localtime(s))
    lines = [f"☀️ Selamat {hi}, ini kabar {cfg.camera_name}"]
    n = {k: sum(e["kind"] == k for e in ev) for k in ("orang", "kendaraan", "hewan")}
    seen = ", ".join(f"{k} {v}" for k, v in n.items() if v)
    hot = sorted((e for e in ev if e["level"] != "normal"), key=lambda e: (e["level"] != "bahaya", -e["start"]))
    lines.append(f"🌙 Semalam (18.00 sampai {hm(min(now, mid + 11 * 3600))}): " + (f"{seen or str(len(ev)) + ' kejadian'}." if ev else "tidak ada yang lewat."))
    if hot:
        lines.append(f"⚠️ Perlu dilihat: {len(hot)} kejadian")
        lines += [f"• {hm(e['start'])} {e['who'] or e['label']}" + (f": {', '.join(e['reasons'][:3])}" if e["reasons"] else "") for e in hot[:4]]
    elif ev:
        lines.append("✅ Tidak ada yang mencurigakan.")
    lost = downtime(start, now)
    lines.append(("🟢 Kamera tersambung" if reader.online() else "🔴 Kamera sedang terputus") + (f", semalam terputus {max(1, round(lost / 60))} menit." if lost else ", semalam tidak pernah terputus." if reader.online() else "."))
    s = vault.state
    if vault.on():
        gb = lambda b: f"{b / 1e9:.1f}".replace(".", ",") + " GB"
        lines.append("☁️ Drive: " + (f"bermasalah, {s['error']}" if s["error"] else ", ".join(x for x in (f"sisa {gb(s['free'])}" if s["limit"] else "tersambung", f"{s['waiting']} file menunggu dikirim" if s["waiting"] else "semua sudah terkirim", f"muat sekitar {s['days']:.0f} hari" if s["days"] >= 1 else "") if x)) + ".")
    else:
        lines.append("☁️ Drive belum diatur, rekaman masih di laptop.")
    if periksa.line():
        lines.append(periksa.line())
    if cuaca.state["now"] and time.time() - cuaca.state["at"] < 6 * 3600:
        c, d = cuaca.state["now"], cuaca.state["today"]
        lines.append(f"🌦 {c['text']}, {c['temp']:g}°C. Peluang hujan {d['chance']:g}%." + (" Siapkan payung." if d["chance"] >= 60 else ""))
    return "\n".join(lines)


def buttons() -> list:
    return [[("🧭 Kejadian penting", "events:penting"), ("🔎 Cari", "seek:")], [("📷 Foto sekarang", "photo"), ("🗺 Peta ramai", "heat")]]
