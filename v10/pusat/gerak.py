"""Gerak-gerik orang dari titik tubuh (17 titik pose). Semua hitungan murni, supaya bisa diuji tanpa kamera.
Satu contoh = {"t": waktu, "p": titik (x, y) 0..1, "c": yakin tiap titik, "box": kotak orang}."""
from __future__ import annotations

import math

ASPECT = 16 / 9
KEEP = 15          # detik contoh yang disimpan

# nama -> (alasan di pesan, tingkat siang, tingkat jam rawan atau siaga, masih percobaan)
GESTURES = {
    "memanjat": ("diduga memanjat", 1, 2, True),
    "mengintip": ("diduga mengintip", 1, 1, True),
    "berkelahi": ("diduga berkelahi", 1, 2, True),
    "menoleh berkali-kali": ("menoleh ke kiri dan kanan berkali-kali", 0, 1, False),
    "memegang pintu atau pagar": ("memegang pintu atau pagar", 0, 1, False),
    "memegang kendaraan": ("memegang kendaraan parkir", 1, 1, False),
    "bersembunyi": ("diduga bersembunyi", 1, 1, False),
    "mengikuti orang lain": ("mengikuti orang lain", 0, 1, False),
}


def dist(a, b) -> float:
    return math.hypot((a[0] - b[0]) * ASPECT, a[1] - b[1])


def _mid(s, i, j):
    p, c = s["p"], s["c"]
    return ((p[i][0] + p[j][0]) / 2, (p[i][1] + p[j][1]) / 2) if min(c[i], c[j]) > .45 else None


def _tall(s) -> float:
    return max(.02, s["box"][3] - s["box"][1])


def _last(samples, sec):
    return [s for s in samples if samples[-1]["t"] - s["t"] <= sec] if samples else []


def _in(box, p, grow=.0) -> bool:
    return box[0] - grow < p[0] < box[2] + grow and box[1] - grow < p[1] < box[3] + grow


def climbing(samples) -> bool:
    """Seluruh badan naik sementara ukurannya tetap dan tangannya pernah di atas bahu. Orang yang berjalan menjauh juga naik di gambar, tetapi mengecil."""
    w = _last(samples, 7)
    if len(w) < 4:
        return False
    low = max(w, key=lambda s: s["box"][3])
    now = w[-1]
    if now["t"] <= low["t"]:
        return False
    tall = _tall(low)
    up, size = (low["box"][3] - now["box"][3]) / tall, _tall(now) / tall
    side = abs((low["box"][0] + low["box"][2]) - (now["box"][0] + now["box"][2])) / 2 * ASPECT / tall
    reach = sum(any(s["c"][i] > .45 and s["c"][j] > .45 and s["p"][i][1] < s["p"][j][1] for i, j in ((9, 5), (10, 6))) for s in w)
    return up > .3 and size > .8 and side < .6 and reach >= 2


def head_turns(samples) -> int:
    """Berapa kali kepala berganti arah, dihitung dari letak hidung terhadap kedua bahu."""
    n, way = 0, 0
    for s in _last(samples, 12):
        m = _mid(s, 5, 6)
        if not m or s["c"][0] < .45:
            continue
        wide = max(abs(s["p"][5][0] - s["p"][6][0]), _tall(s) * .12 / ASPECT)
        k = (s["p"][0][0] - m[0]) / wide
        now = 1 if k > .22 else -1 if k < -.22 else 0
        if now and now != way:
            n += bool(way)
            way = now
    return n


def lean(s) -> float:
    """Kemiringan badan dalam derajat, 0 berarti tegak."""
    a, b = _mid(s, 5, 6), _mid(s, 11, 12)
    return math.degrees(math.atan2(abs(a[0] - b[0]) * ASPECT, b[1] - a[1])) if a and b and b[1] > a[1] else 0.0


def still(samples, sec) -> bool:
    w = _last(samples, sec + 1)
    if not w or w[-1]["t"] - w[0]["t"] < sec:
        return False
    foot = lambda s: ((s["box"][0] + s["box"][2]) / 2, s["box"][3])
    return max(dist(foot(s), foot(w[-1])) for s in w) < _tall(w[-1]) * .22


def peeking(samples, areas) -> bool:
    """Diam sambil membungkuk dengan kepala di depan pintu, jendela, atau kendaraan yang ditandai."""
    if not areas or not still(samples, 3):
        return False
    w = _last(samples, 4)
    hit = [s for s in w if 16 < lean(s) < 70 and s["c"][0] > .4 and any(_in(a, s["p"][0], .02) for a in areas)]
    return len(hit) >= max(3, len(w) * .6)


def holding(samples, area) -> bool:
    """Tangan berada di dalam area selama sedikitnya dua detik sementara orangnya diam."""
    w = _last(samples, 3)
    if len(w) < 3 or w[-1]["t"] - w[0]["t"] < 1.8 or not still(samples, 1.8):
        return False
    return sum(any(s["c"][i] > .5 and _in(area, s["p"][i]) for i in (9, 10)) for s in w) >= len(w) * .75


def hiding(samples, areas) -> bool:
    """Jongkok atau hanya sebagian badan yang terlihat, diam lama di dekat kendaraan atau pagar."""
    if not areas or not still(samples, 7):
        return False
    w = _last(samples, 8)
    def low(s):
        legs = max(s["c"][i] for i in (13, 14, 15, 16))
        a, b, k = _mid(s, 5, 6), _mid(s, 11, 12), _mid(s, 13, 14)
        return s["c"][5] > .4 and legs < .3 or bool(a and b and k and k[1] - b[1] < (b[1] - a[1]) * .35)
    foot = ((w[-1]["box"][0] + w[-1]["box"][2]) / 2, w[-1]["box"][3])
    full = any(max(s["c"][i] for i in (15, 16)) > .5 and not low(s) for s in samples if s not in w) or len(samples) > len(w) + 3
    return full and sum(low(s) for s in w) >= len(w) * .8 and any(_in(a, foot, .05) for a in areas)


def following(a: list, b: list) -> bool:
    """Apakah b berjalan di jejak a dengan jeda 1 sampai 6 detik? a dan b berisi (waktu, x, y) sekali per detik."""
    a, b = [p for p in a if b and b[-1][0] - p[0] <= 16], [p for p in b if b[-1][0] - p[0] <= 9]
    if len(a) < 8 or len(b) < 7:
        return False
    go = lambda v: dist(v[0][1:], v[-1][1:])
    if go(b) < .25 or go(a) < .25:
        return False
    for lag in range(1, 7):
        near = []
        for t, x, y in b:
            q = min(a, key=lambda p: abs(p[0] - (t - lag)))
            if abs(q[0] - (t - lag)) <= .8:
                near.append(dist((x, y), q[1:]))
        if len(near) >= 6 and sum(near) / len(near) < .06 and max(near) < .11:
            return True
    return False


def swings(samples) -> int:
    """Berapa kali berturut-turut tangan berpindah cepat dibanding badannya sendiri."""
    w, n = _last(samples, 5), 0
    for p, q in zip(w, w[1:]):
        gap = q["t"] - p["t"]
        fast = 0.0
        for i, j in ((9, 5), (10, 6)):
            if min(p["c"][i], p["c"][j], q["c"][i], q["c"][j]) > .45:
                rel = lambda s: (s["p"][i][0] - s["p"][j][0], s["p"][i][1] - s["p"][j][1])
                fast = max(fast, dist(rel(p), rel(q)) / _tall(q))
        n = n + 1 if gap < 1.3 and fast > .2 else 0
    return n


def fighting(a: list, b: list) -> bool:
    """Dua orang sangat dekat dan tangan keduanya terus bergerak cepat."""
    if not a or not b or abs(a[-1]["t"] - b[-1]["t"]) > 2:
        return False
    p, q = a[-1]["box"], b[-1]["box"]
    gap = max(p[0], q[0]) - min(p[2], q[2])
    level = abs(p[3] - q[3]) < .5 * max(_tall(a[-1]), _tall(b[-1]))
    return gap * ASPECT < .1 * max(_tall(a[-1]), _tall(b[-1])) and level and swings(a) >= 4 and swings(b) >= 4


def find(me, people: list, doors: list, cars: list, trial: bool) -> list[str]:
    """Gerak-gerik satu orang saat ini. doors dan cars berisi kotak area."""
    s, out = me.skel, []
    if len(s) < 3:
        return out
    if head_turns(s) >= 3:
        out.append("menoleh berkali-kali")
    if any(holding(s, a) for a in doors):
        out.append("memegang pintu atau pagar")
    foot = s[-1]["box"][3]
    if any(holding(s, a) and a[1] < foot < a[3] + .1 for a in cars):
        out.append("memegang kendaraan")
    if hiding(s, doors + cars):
        out.append("bersembunyi")
    if any(o is not me and following(o.path, me.path) for o in people):
        out.append("mengikuti orang lain")
    if trial:
        if climbing(s):
            out.append("memanjat")
        if peeking(s, doors + cars):
            out.append("mengintip")
        if any(o is not me and fighting(s, o.skel) for o in people):
            out.append("berkelahi")
    return out
