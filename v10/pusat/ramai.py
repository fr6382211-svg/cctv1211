"""Peta ramai: bagian halaman yang paling sering dilewati, per jam dan per hari.

Yang dicatat hanya letak kaki atau roda pada kisi kecil, sekali untuk tiap petak yang dilewati satu orang atau kendaraan."""
from __future__ import annotations

import threading
import time

from .core import blur_zones, cfg
from .store import db

W, H = 32, 18
KEEP = 90
_buf: dict[tuple, int] = {}
_lock = threading.Lock()


def mark(t, now: float):
    """Dipanggil untuk tiap orang atau kendaraan yang sudah pasti, di setiap gambar."""
    x, y = (t.box[0] + t.box[2]) / 2, min(t.box[3], .999)
    cell = min(H - 1, max(0, int(y * H))) * W + min(W - 1, max(0, int(x * W)))
    if cell in t.cells:
        return
    t.cells.add(cell)
    d = time.localtime(now)
    key = (time.strftime("%Y-%m-%d", d), d.tm_hour, t.kind, cell)
    with _lock:
        _buf[key] = _buf.get(key, 0) + 1


def flush():
    with _lock:
        rows = list(_buf.items())
        _buf.clear()
    for (day, hour, kind, cell), n in rows:
        db.x("INSERT INTO heat VALUES(?,?,?,?,?) ON CONFLICT(day,hour,kind,cell) DO UPDATE SET n=n+excluded.n", day, hour, kind, cell, n)


def tidy():
    db.x("DELETE FROM heat WHERE day<?", time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP * 86400)))


def cells(start: float, end: float, hour_from: int = 0, hour_to: int = 24, kind: str = "") -> list[int]:
    flush()
    out = [0] * (W * H)
    day = lambda t: time.strftime("%Y-%m-%d", time.localtime(t))
    hours = [h for h in range(24) if (hour_from <= h < hour_to if hour_from < hour_to else h >= hour_from or h < hour_to)]
    for r in db.q(f"SELECT cell,sum(n) n FROM heat WHERE day>=? AND day<=? AND hour IN ({','.join(map(str, hours)) or '-1'}) AND (?='' OR kind=?) GROUP BY cell", day(start), day(end), kind, kind):
        if 0 <= r["cell"] < len(out):
            out[r["cell"]] = r["n"]
    return out


def busy(start: float, end: float, kind: str = "") -> dict:
    """Jumlah kejadian per jam dan per hari, serta jam dan hari yang paling ramai."""
    hours, days = [0] * 24, [0] * 7
    for r in db.q("SELECT start FROM events WHERE start>=? AND start<? AND kind IN ('orang','kendaraan') AND (?='' OR kind=?)", start, end, kind, kind):
        t = time.localtime(r["start"])
        hours[t.tm_hour] += 1
        days[t.tm_wday] += 1
    return {"hours": hours, "days": days}


def place(grid: list[int]) -> str:
    """Bagian gambar yang paling ramai, dalam kata."""
    if not any(grid):
        return ""
    import numpy as np
    g = np.array(grid, float).reshape(H, W)
    box = np.array([[g[r * H // 3:(r + 1) * H // 3, c * W // 3:(c + 1) * W // 3].sum() for c in range(3)] for r in range(3)])
    r, c = divmod(int(box.argmax()), 3)
    return " ".join(x for x in (("kiri", "tengah", "kanan")[c], ("atas", "", "bawah")[r]) if x)


def picture(grid: list[int], frame=None, size=(1280, 720)):
    """Gambar BGR: latar kamera digelapkan, lalu diwarnai dari biru (jarang) sampai merah (sering)."""
    import cv2
    import numpy as np
    w, h = size
    if frame is None:
        back = np.full((h, w, 3), (44, 34, 26), np.uint8)
    else:
        grey = cv2.cvtColor(cv2.resize(blur_zones(frame), (w, h)), cv2.COLOR_BGR2GRAY)
        back = (cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR) * .55).astype(np.uint8)
    if not any(grid):
        return back
    g = np.sqrt(np.array(grid, np.float32).reshape(H, W))   # akar: jalur yang jarang tetap terlihat di samping yang sangat ramai
    g = cv2.GaussianBlur(cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), w / 60)
    g = np.clip(g / max(1e-6, float(g.max())), 0, 1)
    color = cv2.applyColorMap((40 + g * 205).astype(np.uint8), cv2.COLORMAP_TURBO)
    a = np.clip(g * 1.6, 0, .78)[..., None]
    return (back * (1 - a) + color * a).astype(np.uint8)


def backdrop():
    """Gambar kamera untuk latar peta. Kosong saat privasi atau saat kamera sedang melihat ke arah lain."""
    from . import camera
    if cfg.mode == "privasi" or not camera.reader.online() or camera.ptz.at != "utama":
        return None
    return camera.reader.frame


def jpeg(days: int = 7, hour_from: int = 0, hour_to: int = 24, kind: str = "") -> bytes:
    import cv2
    now = time.time()
    return cv2.imencode(".jpg", picture(cells(now - (days - 1) * 86400, now, hour_from, hour_to, kind), backdrop()), [cv2.IMWRITE_JPEG_QUALITY, 84])[1].tobytes()


def text(days: int = 7) -> str:
    now = time.time()
    g, b = cells(now - (days - 1) * 86400, now), busy(now - days * 86400, now)
    if not any(g):
        return f"🗺 Peta ramai {days} hari\nBelum ada yang tercatat. Peta terisi sendiri saat orang atau kendaraan lewat di posisi utama kamera."
    lines = [f"🗺 Peta ramai {days} hari", f"Paling sering dilewati: bagian {place(g)} gambar."]
    if any(b["hours"]):
        h, d = max(range(24), key=lambda i: b["hours"][i]), max(range(7), key=lambda i: b["days"][i])
        lines.append(f"Jam tersibuk {h:02d}.00 sampai {(h + 1) % 24:02d}.00, hari tersibuk {('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')[d]}.")
    return "\n".join(lines + ["Merah berarti sering, biru berarti jarang."])
