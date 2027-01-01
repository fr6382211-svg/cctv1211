"""Profil orang dan kendaraan: sedang apa, warna pakaian, barang bawaan, dan skor ancaman 0 sampai 100.
Semuanya dihitung di laptop dari gambar, tanpa model tambahan."""
from __future__ import annotations

import math
from collections import Counter

WEAPONS = {"Pisau": "diduga membawa pisau", "Gunting": "diduga membawa gunting", "Tongkat": "diduga membawa tongkat"}
POINTS = {"masuk zona bahaya": 30, "jam rawan": 22, "mondar-mandir": 22, "berlama-lama di lokasi": 12, "berlari": 18, "wajah tidak dikenal": 15, "orang jatuh": 70,
          "ramai": 15, "saat siaga": 60, "jam yang biasanya sepi": 10, "jongkok di tempat rawan": 20, "lama di dekat kendaraan parkir": 22, "diduga memanjat": 40, "diduga mengintip": 25, "diduga berkelahi": 45,
          "menoleh ke kiri dan kanan berkali-kali": 12, "memegang pintu atau pagar": 10, "memegang kendaraan parkir": 25, "diduga bersembunyi": 30, "mengikuti orang lain": 12, "pakaian mirip muncul berkali-kali hari ini": 15, **{r: 65 for r in WEAPONS.values()}}


def color_name(h: float, s: float, v: float) -> str:
    """Nama warna dari HSV OpenCV (H 0-179, S dan V 0-255)."""
    if v < 50:
        return "hitam"
    if s < 40:
        return "putih" if v > 185 else "abu-abu"
    if v < 80 and s < 95:
        return "gelap"
    if s < 115 and v > 130 and 5 <= h < 32:
        return "krem"
    for top, name in ((9, "merah"), (20, "oranye" if v > 140 else "cokelat"), (34, "kuning" if v > 140 else "cokelat"), (78, "hijau"), (102, "biru muda"), (132, "biru"), (155, "ungu"), (170, "merah muda")):
        if h < top:
            return name
    return "merah"


def main_color(img) -> str:
    """Warna terbanyak di tengah potongan gambar, supaya latar di tepinya tidak ikut terhitung."""
    import cv2
    import numpy as np
    if img is None or img.size < 300:
        return ""
    h, w = img.shape[:2]
    mid = cv2.resize(img[int(h * .1):max(1, int(h * .9)), int(w * .25):max(1, int(w * .75))], (12, 12), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(mid, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float32)
    name, n = Counter(color_name(*p) for p in hsv).most_common(1)[0]
    return name if n >= len(hsv) * .3 else "campuran"


def colorless(frame) -> bool:
    """Gambar inframerah malam tidak punya warna, jadi warna baju tidak boleh ditebak."""
    import numpy as np
    small = frame[::16, ::16].astype("int16")
    return float(np.percentile(small.max(2) - small.min(2), 99)) < 14


def crop(frame, box, top=0.0, bottom=1.0):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    t = y2 - y1
    return frame[max(0, int((y1 + t * top) * h)):max(0, int((y1 + t * bottom) * h)), max(0, int(x1 * w)):max(0, int(x2 * w))]


def clothes(frame, box) -> tuple[str, str]:
    return main_color(crop(frame, box, .2, .5)), main_color(crop(frame, box, .58, .88))


def posture(points, conf) -> str:
    """berdiri | jongkok | angkat tangan | '' dari titik tubuh. Terbaring ditangani terpisah oleh deteksi jatuh."""
    ok = lambda *ids: [i for i in ids if conf[i] > .45]
    y = lambda ids: sum(points[i][1] for i in ids) / len(ids)
    sh, hip, knee, wrist, nose = ok(5, 6), ok(11, 12), ok(13, 14), ok(9, 10), ok(0)
    if sh and len(wrist) == 2 and nose and max(points[i][1] for i in wrist) < points[0][1]:
        return "angkat tangan"
    if sh and hip and knee:
        torso = y(hip) - y(sh)
        if torso > 8:
            return "jongkok" if y(knee) - y(hip) < torso * .35 else "berdiri"
    return ""


def turns(path: list) -> int:
    """Berapa kali orang berbalik arah mendatar. path berisi (waktu, x, y) sekali per detik."""
    n, way, edge = 0, 0, path[0][1] if path else 0
    for _, x, _ in path:
        if abs(x - edge) > .05:
            now = 1 if x > edge else -1
            n += bool(way and now != way)
            way, edge = now, x
        elif way and (x - edge) * way > 0:
            edge = x
    return n


def activity(t, pacing: bool, near: str, sec: float) -> str:
    if t.fell:
        return "terbaring setelah jatuh"
    for g in ("memanjat", "berkelahi", "mengintip", "bersembunyi"):
        if g in t.gestures:
            return "diduga " + g
    if t.pose == "angkat tangan":
        return "mengangkat kedua tangan"
    if t.pose == "jongkok":
        return f"jongkok atau duduk di dekat {near}" if near else "jongkok atau duduk"
    if t.ran:
        return "berlari"
    if pacing:
        return "mondar-mandir"
    old = [p for p in t.trail if t.trail[-1][0] - p[0] >= .8]
    size = max(.05, t.box[3] - t.box[1])
    if old and math.hypot(t.trail[-1][1] - old[0][1], t.trail[-1][2] - old[0][2]) / size / (t.trail[-1][0] - old[0][0]) > .1:
        return "berjalan mendekat" if t.grow > 1.3 else "berjalan"
    if "memegang pintu atau pagar" in t.gestures:
        return "memegang pintu atau pagar"
    if near:
        return f"{'memegang' if 'memegang kendaraan' in t.gestures else 'berdiri di dekat'} {near}"
    return f"diam di tempat {int(sec)} detik" if sec > 15 else "berdiri"


def score(level: int, reasons: list[str], known: bool) -> int:
    """Angka pendamping tingkat kejadian. Selalu sejalan dengan tingkatnya, supaya tidak ada 'bahaya' dengan skor kecil."""
    n = 8 + sum(POINTS.get(r, 0) for r in reasons)
    if known and level == 0:
        return min(n, 15)
    low, high = ((0, 39), (40, 74), (75, 100))[level]
    return max(low, min(high, n))


def describe(p: dict) -> str:
    """Satu baris untuk pesan dan layar. Yang tidak terlihat jelas tidak disebut."""
    if not p:
        return ""
    out = [p["activity"].capitalize()] if p.get("activity") else []
    top = " ".join(x for x in (p.get("top"), p.get("pattern") if p.get("pattern") != "polos" else "", f"lengan {p['sleeve']}" if p.get("sleeve") else "") if x)
    out += [f"baju {top}"] if top else []
    out += [f"celana {p['bottom']}"] if p.get("bottom") else []
    on = [x for x in [p.get("head"), *(p.get("worn") or [])] if x]
    out += ["memakai " + " dan ".join(on)] if on else []
    out += ["membawa " + ", ".join(i.lower() for i in p["items"])] if p.get("items") else []
    out += [f"warna {p['color']}"] if p.get("color") else []
    out += [f"tinggi sekitar {p['height'][0]}-{p['height'][1]} cm"] if p.get("height") else []
    out += [f"perkiraan umur {p['age']}"] if p.get("age") else []
    out += [f"wajah mirip {p['face']} tetapi masih ragu"] if p.get("face") else []
    out += [f"kemunculan ke-{p['visit']} hari ini dengan pakaian mirip"] if (p.get("visit") or 0) > 1 else []
    text = ", ".join(out)
    return text[:1].upper() + text[1:]
