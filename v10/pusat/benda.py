"""Mengenali benda berdasarkan nama: mencari benda di gambar sekarang, paket yang ditaruh atau diambil, dan barang yang dipakai orang."""
from __future__ import annotations

import gc
import re
import threading
import time

from . import models

# Bahasa Indonesia -> nama di kosakata model. Yang tidak ada di sini dicoba langsung sebagai kata Inggris.
WORDS = {
    "sepeda": "bicycle", "motor": "motorcycle,scooter,motorbike", "sepeda motor": "motorcycle,scooter", "mobil": "car,sedan,van,suv", "truk": "truck", "bus": "bus", "becak": "rickshaw", "gerobak": "cart,wheelbarrow", "helm": "helmet,motorcycle helmet,bicycle helmet",
    "topi": "hat,baseball hat,cap,straw hat", "payung": "umbrella", "tas": "bag,handbag,tote bag,backpack,grocery bag", "ransel": "backpack", "koper": "luggage,suitcase,briefcase", "kunci": "key", "kacamata": "glasses,sunglasses",
    "sepatu": "shoe,running shoe,leather shoe,sneaker,boot", "sandal": "sandal,slipper,flip-flop", "jaket": "jacket,coat", "baju": "shirt,t-shirt,clothes,dress shirt", "celana": "pants,jeans,shorts", "handuk": "towel", "jemuran": "clothesline,laundry,clothes",
    "hp": "phone,cell phone,smartphone", "ponsel": "phone,cell phone,smartphone", "laptop": "laptop", "komputer": "computer,computer monitor,laptop", "tv": "television,computer monitor", "jam": "clock,watch", "kamera": "camera",
    "paket": "box,cardboard box,package,carton", "kardus": "cardboard box,box,carton", "kotak": "box,cardboard box", "karung": "sack", "kantong": "bag,grocery bag,plastic", "amplop": "envelope", "surat": "envelope,letter", "peti": "crate",
    "botol": "bottle,glass bottle,thermos bottle", "gelas": "cup,glass,mug", "piring": "plate", "mangkuk": "bowl", "galon": "water jug,jug,bottle", "sapu": "broom", "tangga": "ladder,stairs", "selang": "hose,garden hose",
    "kursi": "chair,folding chair,armchair,stool", "meja": "table,desk,side table", "bangku": "bench", "sofa": "couch,sofa", "kasur": "bed,mattress", "lemari": "cabinet,wardrobe,cupboard", "rak": "shelf,rack", "lampu": "lamp,light,street light,light fixture",
    "kipas": "fan,mechanical fan,ceiling fan", "ac": "air conditioner", "pintu": "door", "pagar": "fence,gate,picket fence", "jendela": "window", "tong sampah": "waste container,recycling bin,bin,garbage", "sampah": "garbage,waste,waste container", "pot": "flowerpot,pot,vase",
    "tanaman": "plant,potted plant,houseplant", "bunga": "flower,bouquet", "pohon": "tree", "daun": "leaf", "buah": "fruit", "pisang": "banana", "apel": "apple", "jeruk": "orange,orange fruit",
    "kucing": "cat,kitten", "anjing": "dog,puppy", "ayam": "chicken,rooster,hen", "burung": "bird", "tikus": "rat,mouse", "ular": "snake", "sangkar": "bird cage,cage", "kandang": "cage,bird cage,chicken coop", "ikan": "fish", "kambing": "goat", "sapi": "cow",
    "bola": "ball,football,basketball,soccer ball", "mainan": "toy,toy car,stuffed toy", "boneka": "doll,stuffed toy,teddy", "layangan": "kite", "stroller": "baby carriage,stroller", "kereta bayi": "baby carriage",
    "pisau": "knife", "gunting": "scissors", "palu": "hammer", "obeng": "screwdriver", "gergaji": "saw", "tali": "rope", "kabel": "cable,wire,electrical cable", "pipa": "pipe", "kayu": "wood,lumber,log", "batu": "rock,stone", "bata": "brick", "genteng": "roof", "ban": "tire,wheel", "tabung gas": "cylinder,tank",
    "gas": "cylinder,tank", "api": "fire,flame", "asap": "smoke", "orang": "person,man,woman", "anak": "child,boy,girl", "bayi": "baby", "buku": "book", "kertas": "paper", "bendera": "flag", "spanduk": "banner", "papan": "signboard,board",
}
PACKAGES = {"box", "cardboard box", "storage box", "package", "carton", "shoe box", "mail slot", "gift bag", "gift wrap", "wrapping paper", "grocery bag", "tote bag", "envelope", "sack", "crate", "bag", "cooler", "gift", "gift box", "matchbox"}
# Bukan barang yang ditaruh orang: makhluk hidup, kendaraan (dijaga terpisah), dan bagian bangunan atau alam.
NOT_THINGS = re.compile(r"\b(person|people|man|woman|boy|girl|child|baby|crowd|pedestrian|car|van|suv|sedan|truck|bus|motorcycle|scooter|motorbike|moped|vehicle|taxi|dog|puppy|cat|kitten|bird|chicken|rooster|hen|animal|"
                        r"door|gate|fence|window|wall|floor|ground|road|path|street|sky|cloud|tree|leaf|grass|lawn|shadow|light|lamp|sun|sunlight|rain|puddle|water|rendering|night)\b")


def overlap(a, b) -> float:
    from .detect import iou
    return iou(a, b)


class Eyes:
    """Model kosakata besar. Dibuka saat dibutuhkan dan ditutup lagi setelah 15 menit menganggur, supaya memori laptop longgar."""

    def __init__(self):
        self.model = None
        self.used = self.took = 0.0
        self.error = ""
        self._lock = threading.Lock()

    def ready(self) -> bool:
        return models.have("yoloe-26s-seg-pf.pt") is not None

    def light_enough(self) -> bool:
        """Cukup cepat dan cukup memori untuk pekerjaan otomatis di belakang layar? Pencarian yang diminta orang tidak dibatasi."""
        return self.took < 5 and (self.model is not None or models.free_ram() > 1.3)

    def see(self, img, conf: float = .25, size: int = 640) -> list[tuple]:
        """Daftar (nama, yakin, kotak piksel). Melempar RuntimeError bila modelnya belum siap."""
        with self._lock:
            if self.model is None:
                p = models.get("yoloe-26s-seg-pf.pt")
                if not p:
                    raise RuntimeError("Model pencari benda sedang diunduh, coba lagi beberapa menit lagi")
                self.model = models.ultralytics_yolo()(str(p))
                self.model.predict(img, imgsz=size, conf=conf, verbose=False)
            t = time.time()
            r = self.model.predict(img, imgsz=size, conf=conf, verbose=False)[0]
            self.used, self.took = time.time(), time.time() - t
            names = self.model.names
            return [(names[int(b.cls[0])], float(b.conf[0]), tuple(float(v) for v in b.xyxy[0])) for b in r.boxes]

    def rest(self):
        if self.model is None or time.time() - self.used < 900 or not self._lock.acquire(blocking=False):
            return
        try:
            self.model = None
            gc.collect()
        finally:
            self._lock.release()

    def names(self) -> set[str]:
        return set(self.model.names.values()) if self.model is not None else set()


eyes = Eyes()


def translate(word: str) -> list[str]:
    """Nama benda dalam kosakata model. Kosong bila katanya tidak dikenal."""
    w = re.sub(r"[^a-z0-9 /-]", "", word.lower()).strip()
    w = re.sub(r"^(cari|temukan|carikan|di ?mana|ada)\s+", "", w)
    w = re.sub(r"(nya|ku|mu)$", "", w) if w not in WORDS else w
    if w in WORDS:
        return WORDS[w].split(",")
    first = [k for k in sorted(WORDS, key=len, reverse=True) if re.search(rf"\b{re.escape(k)}\b", w)]
    return WORDS[first[0]].split(",") if first else []


def place(b: tuple, size: tuple) -> str:
    """Letak benda dengan kata biasa."""
    h, w = size
    x, y = (b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h
    col, row = "kiri" if x < .36 else "kanan" if x > .64 else "tengah", "atas" if y < .36 else "bawah" if y > .64 else ""
    return f"{col} {row}".strip()


def find(frame, word: str, ask=None) -> dict:
    """Cari satu benda di gambar. Bila tidak ketemu, empat bagian gambar diperiksa lagi lebih dekat."""
    import cv2
    want = translate(word)
    if not want and ask:
        want = [x.strip().lower() for x in ask(word).split(",") if re.fullmatch(r"[A-Za-z0-9 /-]{2,30}", x.strip())][:4]
    want = want or [word.lower().strip()]
    h, w = frame.shape[:2]
    first = eyes.see(frame, .2)
    known = eyes.names()
    if not any(n in known for n in want):
        raise ValueError(f"Saya belum mengenal benda '{word[:40]}'. Coba nama lain yang lebih umum, misalnya tas, sepeda, atau kardus.")
    got = [(n, c, b) for n, c, b in first if n in want]
    if not got:
        for x in (0, w * 2 // 5):
            for y in (0, h * 2 // 5):
                part = frame[y:y + h * 3 // 5, x:x + w * 3 // 5]
                for n, c, b in eyes.see(part, .25):
                    box = (b[0] + x, b[1] + y, b[2] + x, b[3] + y)
                    if n in want and not any(overlap(box, g[2]) > .4 for g in got):
                        got.append((n, c, box))
    clean: list = []
    for g in sorted(got, key=lambda g: -g[1]):
        if not any(overlap(g[2], k[2]) > .5 for k in clean):
            clean.append(g)
    img = frame.copy()
    for n, (_, c, b) in enumerate(clean, 1):
        p, q = (int(b[0]), int(b[1])), (int(b[2]), int(b[3]))
        cv2.rectangle(img, p, q, (60, 220, 90), 3)
        cv2.putText(img, str(n), (p[0] + 4, max(22, p[1] - 8)), cv2.FONT_HERSHEY_SIMPLEX, .9, (255, 255, 255), 3)
    return {"word": word, "items": [{"sure": round(c * 100), "where": place(b, (h, w))} for _, c, b in clean[:12]], "photo": cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 84])[1].tobytes()}


def found_text(d: dict) -> str:
    n = d["items"]
    if not n:
        return f"🔎 {d['word'].capitalize()} tidak terlihat di gambar sekarang. Benda yang terlalu kecil, jauh, atau tertutup bisa terlewat."
    return f"🔎 {d['word'].capitalize()}: {len(n)} terlihat\n" + "\n".join(f"{i}. Di {x['where']}" + (", kurang yakin" if x["sure"] < 40 else "") for i, x in enumerate(n, 1))


# --------------------------------------------------------------------------- paket
def changed(a, b, box) -> bool:
    """Apakah isi kotak itu benar-benar berubah, bukan model yang berganti pendapat? Perubahan cahaya di sekelilingnya dikurangi dulu."""
    import cv2
    import numpy as np
    x1, y1, x2, y2 = (int(v) for v in box)
    m = max(6, (x2 - x1) // 3, (y2 - y1) // 3)
    ox, oy = max(0, x1 - m), max(0, y1 - m)
    p, q = (cv2.GaussianBlur(f[oy:y2 + m, ox:x2 + m], (5, 5), 0).astype(np.float32) for f in (a, b))
    if p.shape != q.shape or min(p.shape[:2]) < 8:
        return False
    d, ring = q - p, np.ones(p.shape[:2], bool)
    ring[max(0, y1) - oy:y2 - oy, max(0, x1) - ox:x2 - ox] = False
    d = np.abs(d - (np.median(d[ring], 0) if ring.any() else 0)).max(-1)
    return bool((~ring).any()) and float((d[~ring] > 18).mean()) > .45


def packages(before, after, people: list, skip: list = ()) -> tuple[list, list]:
    """Barang yang muncul dan yang hilang antara dua gambar tanpa orang: daftar (kotak, apakah tampak seperti paket).
    people: jejak kaki orang (0..1) selama kejadian. Nama dari model sering meleset untuk kardus, jadi yang dipercaya
    adalah ada tidaknya benda di tempat yang gambarnya memang berubah."""
    h, w = after.shape[:2]
    ok = lambda b: .0004 < (b[2] - b[0]) * (b[3] - b[1]) / (w * h) < .1
    near = lambda b: not people or any(b[0] / w - .18 < x < b[2] / w + .18 and b[1] / h - .2 < y < b[3] / h + .2 for x, y in people)
    free = lambda b: not any(overlap(b, (s[0] * w, s[1] * h, s[2] * w, s[3] * h)) > .15 for s in skip)
    a, b = (eyes.see(f, .15) for f in (before, after))

    def only(here, there):
        out = []
        for n, c, x in sorted(here, key=lambda d: (d[0] not in PACKAGES, -d[1])):
            if c >= .3 and not NOT_THINGS.search(n) and ok(x) and near(x) and free(x) and not any(overlap(x, y) > .4 for _, _, y in there) and not any(overlap(x, k) > .2 for k, _ in out) and changed(before, after, x):
                out.append((x, n in PACKAGES))
        return out
    new, gone = only(b, a), only(a, b)
    # Benda lama yang tertutup benda baru juga tampak hilang (dan sebaliknya): yang dipercaya yang tampak seperti paket.
    def sure(mine, other):
        return [x for x in mine if x[1] or not any(y[1] and overlap(x[0], y[0]) > .1 for y in other)]
    return sure(new, gone), sure(gone, new)
