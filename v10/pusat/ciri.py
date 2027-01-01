"""Ciri orang dari beberapa gambar: pakaian, penutup kepala, perkiraan umur, perkiraan tinggi, dan kunjungan berulang.
Satu gambar tidak pernah cukup; yang tidak jelas dibiarkan kosong, bukan ditebak."""
from __future__ import annotations

import json
import math
import threading
import time
from collections import Counter

from .core import log
from .store import db

# --------------------------------------------------------------------------- pakaian


def skin(img) -> float:
    """Bagian gambar yang berwarna kulit, 0 sampai 1."""
    import cv2
    import numpy as np
    if img is None or img.size < 30:
        return 0.0
    y, cr, cb = (c.astype(int) for c in cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)))
    return float(np.mean((y > 45) & (cr > 136) & (cr < 180) & (cb > 80) & (cb < 128) & (cr - cb > 14)))


def patch(frame, p, r: float):
    h, w = frame.shape[:2]
    x, y, r = int(p[0] * w), int(p[1] * h), max(2, int(r * h))
    return frame[max(0, y - r):y + r, max(0, x - r):x + r] if 0 <= x < w and 0 <= y < h else None


def sleeves(frame, pts, conf) -> str:
    """Lengan pendek bila lengan bawah terlihat sebagai kulit, panjang bila sewarna bajunya."""
    import numpy as np
    votes, tall = [], abs(pts[11][1] - pts[5][1]) or abs(pts[12][1] - pts[6][1])
    for sh, el, wr, hip in ((5, 7, 9, 11), (6, 8, 10, 12)):
        if min(conf[sh], conf[el], conf[wr]) < .6:
            continue
        mid = lambda a, b, k: (pts[a][0] + (pts[b][0] - pts[a][0]) * k, pts[a][1] + (pts[b][1] - pts[a][1]) * k)
        r = max(.006, tall * .06)
        arm, body, upper = patch(frame, mid(el, wr, .4), r), patch(frame, mid(sh, hip, .35), r * 1.6), patch(frame, mid(sh, el, .35), r)
        if any(x is None or not x.size for x in (arm, body, upper)):
            continue
        far = float(np.linalg.norm(np.median(arm.reshape(-1, 3), 0) - np.median(body.reshape(-1, 3), 0)))
        s, b = skin(arm), skin(body)
        # Jaket krem atau cokelat mirip warna kulit. Lengan pendek harus berganti warna di antara lengan atas dan bawah.
        cut = float(np.linalg.norm(np.median(arm.reshape(-1, 3), 0) - np.median(upper.reshape(-1, 3), 0)))
        votes.append("pendek" if s > .6 and (b < .35 or far > 55) and cut > 35 and skin(upper) < .4 else "panjang" if s < .25 and far < 60 else "")
    votes = [v for v in votes if v]
    return votes[0] if votes and len(set(votes)) == 1 else ""


def chest(frame, pts, conf):
    """Bagian tengah dada dan perut, tanpa lengan dan tepi badan. None bila orangnya menyamping atau tidak jelas."""
    if min(conf[i] for i in (5, 6, 11, 12)) < .6:
        return None
    h, w = frame.shape[:2]
    l, r = sorted(((pts[5][0] + pts[11][0]) / 2 * w, (pts[6][0] + pts[12][0]) / 2 * w))
    t, b = (pts[5][1] + pts[6][1]) / 2 * h, (pts[11][1] + pts[12][1]) / 2 * h
    if r - l < 24 or b - t < 30 or (r - l) < (b - t) * .28:
        return None
    return frame[int(t + (b - t) * .18):int(b - (b - t) * .15), int(l + (r - l) * .08):int(r - (r - l) * .08)]


def pattern(img) -> str:
    """polos | bergaris | bermotif, dari banyaknya dan arah perubahan terang di kain."""
    import cv2
    import numpy as np
    if img is None or min(img.shape[:2]) < 20:
        return ""
    g = cv2.cvtColor(cv2.resize(img, (40, 56), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0) / 8, cv2.Sobel(g, cv2.CV_32F, 0, 1) / 8
    m = np.hypot(gx, gy)
    busy = float((m > 9).mean())
    if busy < .2:
        return "polos"
    if busy < .48:
        return ""          # lipatan kain atau gambar kecil di dada: belum tentu motif
    a, b, c = float((gx * gx).sum()), float((gy * gy).sum()), float((gx * gy).sum())
    return "bergaris" if math.hypot(a - b, 2 * c) / max(1.0, a + b) > .62 else "bermotif"


HEAD = {"hat": "topi", "baseball hat": "topi", "cap": "topi", "golf cap": "topi", "jockey cap": "topi", "straw hat": "topi", "cowboy hat": "topi", "helmet": "helm", "motorcycle helmet": "helm", "bicycle helmet": "helm",
        "safety helmet": "helm", "football helmet": "helm", "hood": "tudung jaket", "hoodie": "tudung jaket", "scarf": "kerudung", "veil": "kerudung"}
WORN = {"jacket": "jaket", "coat": "jaket", "leather jacket": "jaket", "denim jacket": "jaket", "ski jacket": "jaket", "waterproof jacket": "jaket", "raincoat": "jas hujan", "hoodie": "jaket", "suit": "jas",
        "dress": "gaun", "maxi dress": "gaun", "mask": "masker", "glasses": "kacamata", "sunglasses": "kacamata hitam"}


def worn(found: list[tuple], size: tuple) -> tuple[str, list[str]]:
    """Penutup kepala dan pakaian luar dari daftar (nama, yakin, kotak) pada potongan gambar satu orang."""
    h, w = size
    head = max(((c, HEAD[n]) for n, c, b in found if n in HEAD and c >= .5 and (b[1] + b[3]) / 2 < h * .3 and w * .1 < (b[0] + b[2]) / 2 < w * .9), default=(0, ""))[1]
    return head, sorted({WORN[n] for n, c, b in found if n in WORN and c >= .55 and w * .1 < (b[0] + b[2]) / 2 < w * .9})[:3]


def often(v: list, least: int = 1, share: float = .5) -> str:
    """Nilai terbanyak, hanya bila cukup sering."""
    if not v:
        return ""
    name, n = Counter(v).most_common(1)[0]
    return name if n >= least and n >= len(v) * share else ""


def signature(img) -> list[float]:
    """Sidik warna satu potong pakaian, untuk membandingkan orang yang datang lagi."""
    import cv2
    import numpy as np
    if img is None or min(img.shape[:2]) < 10:
        return []
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img[:, int(w * .2):max(1, int(w * .8))], cv2.COLOR_BGR2HSV)
    f = cv2.calcHist([hsv], [0, 1], None, [12, 4], [0, 180, 0, 256]).ravel()
    v = cv2.calcHist([hsv], [2], None, [6], [0, 256]).ravel()
    out = np.concatenate([f / max(1, f.sum()), v / max(1, v.sum())])
    return [round(float(x), 4) for x in out]


def alike(a: list, b: list) -> float:
    """0 sampai 1. Warna dan terang dinilai terpisah, diambil yang paling berbeda."""
    if not a or not b or len(a) != len(b):
        return 0.0
    near = lambda p, q: sum(math.sqrt(x * y) for x, y in zip(p, q))
    return min(near(a[:48], b[:48]), near(a[48:], b[48:]))


def visit(eid: str, top: list, bottom: list, now: float) -> int:
    """Kunjungan keberapa hari ini dengan pakaian yang mirip. Jeda di bawah tiga menit dihitung kunjungan yang sama."""
    if not top or not bottom:
        return 0
    day = time.mktime((*time.localtime(now)[:3], 0, 0, 0, 0, 0, -1))
    db.x("DELETE FROM visits WHERE last<?", day)
    best = (.88, None)
    for r in db.q("SELECT * FROM visits"):
        sig = json.loads(r["sig"])
        s = min(alike(top, sig[0]), alike(bottom, sig[1]))
        if s > best[0]:
            best = (s, r)
    r = best[1]
    if not r:
        db.x("INSERT INTO visits(first,last,n,sig,events) VALUES(?,?,1,?,?)", now, now, json.dumps([top, bottom]), json.dumps([eid]))
        return 1
    n = r["n"] + (now - r["last"] > 180)
    db.x("UPDATE visits SET last=?,n=?,events=? WHERE id=?", now, n, json.dumps((json.loads(r["events"]) + [eid] if eid not in json.loads(r["events"]) else json.loads(r["events"]))[-20:]), r["id"])
    return n


# --------------------------------------------------------------------------- umur
AGES = (("anak", 0, 2), ("remaja", 2, 3), ("dewasa", 3, 7), ("lansia", 7, 9))   # 0-9, 10-19, 20-59, 60 ke atas
_age = {"net": None, "lock": threading.Lock(), "bad": 0.0}


def age_scores(face) -> list[float] | None:
    """Peluang empat kelompok umur dari satu potongan wajah. None bila model belum siap."""
    import cv2
    import numpy as np
    from . import models
    if time.time() < _age["bad"]:
        return None
    p = models.get("fairface.onnx")
    if not p:
        return None
    try:
        with _age["lock"]:
            if _age["net"] is None:
                _age["net"] = cv2.dnn.readNetFromONNX(str(p))
            rgb = cv2.cvtColor(cv2.resize(face, (224, 224)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255
            _age["net"].setInput(((rgb - (.485, .456, .406)) / (.229, .224, .225)).transpose(2, 0, 1)[None].astype(np.float32))
            raw = np.asarray(_age["net"].forward("age_output")).ravel()
    except cv2.error as e:
        _age.update(bad=time.time() + 3600, net=None)
        log.warning("Perkiraan umur belum bisa dipakai: %s", str(e)[:160])
        return None
    e = np.exp(raw - raw.max())
    e /= e.sum()
    return [float(e[a:b].sum()) for _, a, b in AGES]


def face_square(img, box):
    """Potongan persegi di sekitar wajah, dengan tepi yang dipanjangkan bila wajahnya di pinggir gambar."""
    import cv2
    x, y, w, h = (int(v) for v in box)
    s = int(max(w, h) * 1.5)
    pad = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_REPLICATE)
    cx, cy = x + w // 2 + s, y + h // 2 + s
    return pad[max(0, cy - s // 2):cy + s // 2, max(0, cx - s // 2):cx + s // 2]


def age_group(samples: list[list[float]]) -> str:
    """Kelompok umur setelah sedikitnya tiga gambar wajah, hanya bila satu kelompok jelas menang."""
    if len(samples) < 3:
        return ""
    avg = [sum(s[i] for s in samples) / len(samples) for i in range(4)]
    top = max(range(4), key=avg.__getitem__)
    return AGES[top][0] if avg[top] >= .6 else ""


# --------------------------------------------------------------------------- tinggi badan
FOCAL = 1.03   # perkiraan lensa 4 mm: tinggi gambar setara sudut 52 derajat


def _ratio(tilt: float, head: float, foot: float) -> float:
    """Tinggi orang dibagi tinggi kamera, dari posisi kepala dan kaki di gambar (0 atas, 1 bawah)."""
    a, b = (math.tan(tilt + math.atan((y - .5) / FOCAL)) for y in (head, foot))
    return 1 - a / b if b > .02 else -1.0


def solve(points: list[dict]) -> dict:
    """Cari kemiringan dan tinggi kamera dari orang yang tingginya diketahui, berdiri di dua tempat atau lebih."""
    if len(points) < 2:
        raise ValueError("Butuh dua tempat berdiri")
    feet = sorted(p["foot"] for p in points)
    if feet[-1] - feet[0] < .08:
        raise ValueError("Dua tempatnya terlalu berdekatan. Berdirilah lebih jauh atau lebih dekat ke kamera.")
    best = None
    for i in range(0, 1001):   # kemiringan 0 sampai 50 derajat
        tilt = math.radians(i / 20)
        r = [_ratio(tilt, p["head"], p["foot"]) for p in points]
        if min(r) < .05 or max(r) > 3:
            continue
        cam = [p["cm"] / x for p, x in zip(points, r)]
        mean = sum(cam) / len(cam)
        err = max(abs(mean * x - p["cm"]) for p, x in zip(points, r))
        if best is None or err < best[0]:
            best = (err, tilt, mean)
    if not best or best[0] > 4 or not 120 <= best[2] <= 1200:
        raise ValueError("Hasil ukurnya tidak cocok. Pastikan seluruh badan terlihat, berdiri tegak, dan orangnya sama, lalu ulangi.")
    return {"tilt": best[1], "cam": best[2], "error": round(best[0], 1)}


def calibration() -> dict:
    try:
        return json.loads(db.meta("ukur_tinggi") or "{}")
    except ValueError:
        return {}


def height_of(box, cal: dict) -> float:
    """Tinggi dalam cm untuk satu gambar, 0 bila badannya terpotong atau hasilnya tidak masuk akal."""
    if not cal.get("cam") or box[1] < .015 or box[3] > .985 or box[3] - box[1] < .12:
        return 0.0
    cm = cal["cam"] * _ratio(cal["tilt"], box[1], box[3])
    return cm if 60 <= cm <= 220 else 0.0


def height_range(samples: list[float]) -> list[int]:
    """Rentang tinggi dari sedikitnya lima gambar berdiri tegak. Kosong bila hasilnya berubah-ubah."""
    if len(samples) < 5:
        return []
    s = sorted(samples)
    mid, spread = s[len(s) // 2], s[int(len(s) * .8)] - s[int(len(s) * .2)]
    if spread > 14:
        return []
    half = max(5.0, spread / 2 + 2, mid * .025)
    return [round(mid - half), round(mid + half)]
