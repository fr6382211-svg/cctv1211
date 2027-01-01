"""Pendeteksi: gerakan dulu (ringan), baru model orang/kendaraan/hewan. Satu rangkaian kemunculan
menjadi satu kejadian, supaya HP tidak kebanjiran pesan."""
from __future__ import annotations

import importlib.util
import itertools
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import ai, alerts, camera, profile
from .camera import ptz, reader
from .core import DATA, HOME, MEDIA, NO_WINDOW, atomic_write, blur_zones, cfg, in_window, log
from .record import recorder
from .siren import siren
from .store import db

os.environ.setdefault("YOLO_AUTOINSTALL", "false")  # paket hanya dipasang oleh deps.py
COCO = {0: ("orang", "Orang"), 1: ("kendaraan", "Sepeda"), 2: ("kendaraan", "Mobil"), 3: ("kendaraan", "Motor"), 5: ("kendaraan", "Bus"),
        7: ("kendaraan", "Truk"), 14: ("hewan", "Burung"), 15: ("hewan", "Kucing"), 16: ("hewan", "Anjing"),
        24: ("barang", "Ransel"), 26: ("barang", "Tas"), 28: ("barang", "Koper"),
        34: ("benda", "Tongkat"), 43: ("benda", "Pisau"), 76: ("benda", "Gunting"), 25: ("benda", "Payung"), 67: ("benda", "HP")}
LEVELS = ("normal", "waspada", "bahaya")
GAP = 12  # detik tanpa kemunculan sebelum kejadian ditutup


def inside(x: float, y: float, pts: list) -> bool:
    hit, j = False, len(pts) - 1
    for i in range(len(pts)):
        (xi, yi), (xj, yj) = pts[i], pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def zone_hit(x: float, y: float, kind: str) -> bool:
    return any(z["type"] == kind and inside(x, y, z["points"]) for z in cfg.zones)


def iou(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    i = w * h
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)


def crosses(a, b, p, q) -> int:
    """Langkah a->b memotong garis p->q? 1 = ke arah masuk (sisi kanan garis), -1 = keluar, 0 = tidak."""
    side = lambda u, v, w: (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    s1, s2 = side(p, q, a), side(p, q, b)
    if (s1 > 0) == (s2 > 0) or side(a, b, p) * side(a, b, q) > 0:
        return 0
    return 1 if s2 > 0 else -1


def lying(points, conf, box_wh) -> bool | None:
    """Dari titik bahu dan pinggul: True terbaring, False tegak, None tidak cukup jelas."""
    sh, hip = [i for i in (5, 6) if conf[i] > 0.4], [i for i in (11, 12) if conf[i] > 0.4]
    if not sh or not hip:
        return None
    mid = lambda ids: (sum(points[i][0] for i in ids) / len(ids), sum(points[i][1] for i in ids) / len(ids))
    (x1, y1), (x2, y2) = mid(sh), mid(hip)
    if math.hypot(x2 - x1, y2 - y1) < 8:
        return None
    lean = math.degrees(math.atan2(abs(x2 - x1), abs(y2 - y1)))
    if lean > 55 and box_wh[0] > box_wh[1] * 0.9:
        return True
    return False if lean < 35 and y1 < y2 else None


class Track:
    ids = itertools.count(1)

    def __init__(self, kind, label, box, conf, now):
        self.id = next(Track.ids)
        self.kind, self.label, self.box, self.conf = kind, label, box, conf
        self.first = self.last = now
        self.home = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        self.trail = [(now, self.home[0], box[3])]   # jejak kaki 2 detik terakhir
        self.far = 0.0            # jarak sekarang dari tempat pertama, dalam ukuran benda
        self.parked = self.stood = self.fell = self.ran = self.told = False
        self.down = self.near = self.posed = 0.0
        self.pose, self.pose_since = "", 0.0
        self.path = [(now, self.home[0], box[3])]    # satu titik per detik, paling lama semenit
        self.grow, self.tall0 = 1.0, box[3] - box[1]
        self.beside, self.beside_what, self.beside_at = 0.0, "", 0.0   # lama berada di dekat kendaraan parkir
        self.items: dict[str, int] = {}
        self.looked, self.tops, self.bottoms, self.colors = 0.0, [], [], []
        self.profile: dict = {}
        self.gone = 0
        self.rest, self.still = self.home, now       # tempat dan waktu mulai diam
        self.counted = self.illegal = False
        self.crossed: dict[int, float] = {}
        self.hits, self.moved, self.who, self.stranger, self.plate, self.tries = 1, 0.0, "", 0, "", 0

    def update(self, box, conf, label, now):
        self.box, self.last, self.hits = box, now, self.hits + 1
        if conf > self.conf:
            self.conf, self.label = conf, label
        c = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        size = max(0.03, math.hypot(box[2] - box[0], box[3] - box[1]))
        self.far = math.dist(c, self.home) / size
        self.moved = max(self.moved, self.far)
        if math.dist(c, self.rest) > size * 0.15:
            self.rest, self.still = c, now
        self.trail = [p for p in self.trail if now - p[0] < 2] + [(now, c[0], box[3])]
        if now - self.path[-1][0] >= 1:
            self.path = [p for p in self.path if now - p[0] < 60] + [(now, c[0], box[3])]
            self.grow = (box[3] - box[1]) / max(.02, self.tall0)


class Tracker:
    """Mengikuti benda antar gambar. Yang diam (mobil parkir) diingat 30 menit walau sesekali tidak terlihat."""

    def __init__(self):
        self.tracks: list[Track] = []

    def update(self, dets: list[tuple], now: float) -> list[Track]:
        pairs = []
        for i, t in enumerate(self.tracks):
            for j, d in enumerate(dets):
                if t.kind != d[0]:
                    continue
                o = iou(t.box, d[2])
                dist = math.dist(((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2), ((d[2][0] + d[2][2]) / 2, (d[2][1] + d[2][3]) / 2))
                size = math.hypot(t.box[2] - t.box[0], t.box[3] - t.box[1])
                near = now - t.last < 4 and dist < size * 0.8
                if o > 0.25 or near:
                    pairs.append((o + (0.1 if near else 0), i, j))
        used_t, used_d, seen = set(), set(), []
        for _, i, j in sorted(pairs, reverse=True):
            if i not in used_t and j not in used_d:
                used_t.add(i)
                used_d.add(j)
                k, lab, box, conf = dets[j]
                self.tracks[i].update(box, conf, lab, now)
                seen.append(self.tracks[i])
        for j, (k, lab, box, conf) in enumerate(dets):
            if j not in used_d:
                t = Track(k, lab, box, conf, now)
                self.tracks.append(t)
                seen.append(t)
        self.tracks = [t for t in self.tracks if now - t.last < (1800 if t.kind == "kendaraan" and (t.parked or t.moved < 0.3) and t.hits > 2 else 60 if t.kind == "barang" else GAP)]
        return seen


class Faces:
    """Pengenal wajah keluarga (YuNet + SFace), diunduh sekali, berjalan di laptop."""
    ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
    FILES = {"face_detection_yunet_2023mar.onnx": ("face_detection_yunet/", 200_000), "face_recognition_sface_2021dec.onnx": ("face_recognition_sface/", 30_000_000)}
    MATCH = 0.40

    def __init__(self):
        self.det = self.rec = None
        self.error = ""
        self._retry = 0.0
        self._lock = threading.Lock()

    def ready(self) -> bool:
        if self.rec is not None:
            return True
        if time.time() < self._retry:
            return False
        with self._lock:
            self._retry = time.time() + 900
            try:
                import cv2
                paths = []
                for name, (sub, least) in self.FILES.items():
                    p = next((x for x in (DATA / "models" / name, DATA.parent / "models" / name) if x.is_file() and x.stat().st_size >= least), None)
                    if p is None:
                        with urllib.request.urlopen(self.ZOO + sub + name, timeout=180) as r:
                            raw = r.read()
                        if len(raw) < least:
                            raise OSError("unduhan model wajah tidak lengkap")
                        p = DATA / "models" / name
                        atomic_write(p, raw)
                    paths.append(str(p))
                self.det = cv2.FaceDetectorYN.create(paths[0], "", (320, 320), 0.8)
                self.rec = cv2.FaceRecognizerSF.create(paths[1], "")
                self.error = ""
            except Exception as e:
                self.error = f"Model wajah belum siap: {e}"[:160]
        return self.rec is not None

    def vector(self, img) -> tuple[list | None, object]:
        import cv2
        import numpy as np
        if img is None or min(img.shape[:2]) < 30 or not self.ready():
            return None, None
        with self._lock:
            h, w = img.shape[:2]
            k = min(1.0, 800 / max(h, w))
            small = cv2.resize(img, (int(w * k), int(h * k))) if k < 1 else img
            self.det.setInputSize((small.shape[1], small.shape[0]))
            _, found = self.det.detect(small)
            if found is None or not len(found):
                return None, None
            f = max(found, key=lambda r: r[2] * r[3]).copy()
            f[:14] /= k
            if min(f[2], f[3]) < 28:
                return None, None
            v = self.rec.feature(self.rec.alignCrop(img, f)).flatten().astype(float)
        v /= np.linalg.norm(v) or 1
        x, y, fw, fh = (int(n) for n in f[:4])
        m = fw // 3
        return [round(float(n), 5) for n in v], img[max(0, y - m):y + fh + m, max(0, x - m):x + fw + m]

    def who(self, img) -> tuple[str, str]:
        """('dikenal', nama) | ('asing', '') | ('', '') bila tidak bisa dipastikan."""
        known = db.q("SELECT name,vec FROM faces")
        if not known:
            return "", ""
        v, _ = self.vector(img)
        if not v:
            return "", ""
        best, name = max((sum(a * b for a, b in zip(v, json.loads(k["vec"]))), k["name"]) for k in known)
        return ("dikenal", name) if best >= self.MATCH else ("asing", "")

    def add(self, name: str, jpg: bytes) -> tuple[bool, str]:
        import cv2
        import numpy as np
        name = name.strip()[:40]
        if not name:
            return False, "Nama belum diisi"
        try:
            img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
        except cv2.error:
            img = None
        if img is None:
            return False, "Foto tidak bisa dibaca"
        self._retry = 0.0
        if not self.ready():
            return False, self.error or "Model wajah sedang disiapkan"
        v, crop = self.vector(img)
        if not v:
            return False, "Wajah tidak terlihat jelas. Coba foto dari depan di tempat terang."
        fid = db.x("INSERT INTO faces(name,vec,created) VALUES(?,?,?)", name, json.dumps(v), time.time())
        rel = f"wajah/{fid}.jpg"
        atomic_write(MEDIA / rel, cv2.imencode(".jpg", crop)[1].tobytes())
        db.x("UPDATE faces SET photo=? WHERE id=?", rel, fid)
        return True, f"Wajah {name} tersimpan"


class Detector:
    def __init__(self):
        self.model = self.pose = None
        self.name, self.size = "", 416
        self.error = ""
        self.fps = 0.0
        self._boxes: list[dict] = []
        self.box_seq = 0
        self._sharp = self._dim_since = self._tamper_at = 0.0
        self._dimmed = False
        self.last_person = 0.0
        self.tracker = Tracker()
        self.faces = Faces()
        self.event: dict | None = None      # kejadian yang sedang berlangsung
        self._bg = None
        self._slow = 0.25
        self._next_ai = 0.0
        self._retry = 0.0
        self._warm = 0
        self._motion_since = 0.0
        self._motion_last = 0.0
        self._last_sent: dict[str, float] = {}
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="klip")
        self._look = ThreadPoolExecutor(1, thread_name_prefix="kenali")
        self._ocr = None
        self._ocr_retry = 0.0
        self._beat = time.time()
        self._moves: list[dict] = []        # bagian gambar yang sedang bergerak
        self._want = 0.0                    # ada yang minta analisa sekarang
        self._seen_at = 0.0
        self._lamp = False
        self._story_at = 0.0
        self._gray = False
        self._odd = (0, False)
        self._fire_at = self._fire_told = 0.0
        self._flames: list[tuple] = []

    @property
    def boxes(self) -> list[dict]:
        """Benda yang dikenali, ditambah gerakan yang belum dikenali."""
        mid = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        def known(m):
            x, y = mid(m)
            for o in self._boxes:
                b = o["box"]
                if b[0] - .03 < x < b[2] + .03 and b[1] - .03 < y < b[3] + .03:
                    return True
            return False
        return self._boxes + [m for m in self._moves if not known(m["box"])]

    @boxes.setter
    def boxes(self, v: list[dict]):
        if v or self._boxes:
            self._boxes = v
            self.box_seq += 1

    def _show_moves(self, v: list[dict]):
        if v or self._moves:
            self._moves = v
            self.box_seq += 1

    # --- model
    def load_model(self):
        """Muat YOLO di belakang layar. Selama belum siap, gerakan tetap dicatat."""
        if self.model or time.time() < self._retry:
            return
        self._retry = time.time() + 300

        def go():
            try:
                self.model, self.name = self._best_model()
                self.error = ""
                log.info("Model deteksi: %s", self.name)
                try:
                    self.pose = self._open_model("yolo26n-pose", 320, True)
                except Exception as e:
                    log.warning("Deteksi jatuh belum siap: %s", e)
            except Exception as e:
                self.error = f"Pendeteksi orang belum siap: {e}"[:180]
                log.warning(self.error)
        threading.Thread(target=go, daemon=True, name="muat-yolo").start()

    @staticmethod
    def _open_model(name: str, size: int, fast: bool):
        """Buka satu model. fast: diubah dulu ke OpenVINO, yang lebih cepat di prosesor laptop."""
        import numpy as np
        import ultralytics
        from ultralytics import YOLO
        ultralytics.settings.update({"sync": False})   # jangan kirim statistik pemakaian ke luar
        ultralytics.settings.update({"sync": False})  # jangan mengirim statistik pemakaian
        folder = DATA / "models"
        folder.mkdir(exist_ok=True)
        pt = next((p for p in (folder / f"{name}.pt", HOME / f"{name}.pt") if p.is_file() and p.stat().st_size > 2_000_000), folder / f"{name}.pt")
        task = "pose" if name.endswith("-pose") else "detect"
        m = YOLO(str(pt), task=task)
        if fast and importlib.util.find_spec("openvino") and not (folder / f"{name}.tanpa-openvino").is_file():
            out = folder / f"{name}-{size}_openvino_model"
            try:
                if not (out / "siap").is_file():
                    # Di proses terpisah: prosesor yang terlalu tua bisa membuat OpenVINO mematikan seluruh program.
                    p = subprocess.run([sys.executable, "-m", "v10.pusat.detect", "--ubah", str(pt), str(size), str(out)], stdin=subprocess.DEVNULL,
                                       capture_output=True, text=True, errors="ignore", timeout=900, creationflags=NO_WINDOW)
                    if p.returncode:
                        (folder / f"{name}.tanpa-openvino").touch()
                        raise OSError((p.stderr.strip().splitlines() or [f"kode {p.returncode}"])[-1])
                q = YOLO(str(out), task=task)
                q.predict(np.zeros((720, 1280, 3), np.uint8), imgsz=size, verbose=False)
                return q
            except Exception as e:
                log.warning("OpenVINO tidak bisa dipakai di laptop ini: %s", str(e)[:200])
                shutil.rmtree(out, ignore_errors=True)
                m = YOLO(str(pt), task=task)
        m.predict(np.zeros((720, 1280, 3), np.uint8), imgsz=size, verbose=False)
        return m

    def _best_model(self):
        """YOLO26 bila paketnya sudah cukup baru, kalau tidak YOLOv8. Ukuran gambar menyesuaikan kecepatan laptop."""
        import numpy as np
        from ultralytics import __version__
        new = tuple(int(x) for x in __version__.split(".")[:2]) >= (8, 4)
        for name in (("yolo26n", "yolov8n") if new else ("yolov8n",)):
            try:
                for size in (640, 416):
                    m = self._open_model(name, size, True)
                    blank = np.zeros((720, 1280, 3), np.uint8)
                    t = time.time()
                    for _ in range(3):
                        m.predict(blank, imgsz=size, verbose=False)
                    self._slow = (time.time() - t) / 3
                    self.size = size
                    if self._slow < 0.16:
                        break
                return m, f"{name} {self.size} ({self._slow * 1000:.0f} ms)"
            except Exception as e:
                if name == "yolov8n":
                    raise
                log.warning("Model %s belum bisa dipakai: %s", name, str(e)[:200])

    def _wanted(self) -> list[int]:
        on = {"orang": cfg.detect_person, "kendaraan": cfg.detect_vehicle, "hewan": cfg.detect_animal, "barang": cfg.detect_bag, "benda": cfg.detect_item}
        return [i for i, (k, _) in COCO.items() if on[k]]

    def predict(self, frame) -> list[tuple]:
        h, w = frame.shape[:2]
        classes = self._wanted()
        if not classes:
            return []
        r = self.model.predict(frame, imgsz=self.size, conf=cfg.confidence, classes=classes, verbose=False)[0]
        out = []
        for b in r.boxes:
            c = int(b.cls[0])
            if c not in COCO:
                continue
            x1, y1, x2, y2 = (float(v) for v in b.xyxy[0])
            box = (x1 / w, y1 / h, x2 / w, y2 / h)
            if zone_hit((box[0] + box[2]) / 2, box[3], "abaikan") or (COCO[c][1] in profile.WEAPONS and float(b.conf[0]) < 0.55):
                continue
            out.append((*COCO[c], box, float(b.conf[0])))
        return out

    def motion(self, frame) -> float:
        """Persen gambar yang berubah. Lampu menyala/IR berganti (seluruh gambar berubah) tidak dihitung."""
        import cv2
        import numpy as np
        g = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), (7, 7), 0)
        if self._bg is None:
            self._bg, self._warm = g.astype("float32"), 0
            return 0.0
        diff = cv2.threshold(cv2.absdiff(g, cv2.convertScaleAbs(self._bg)), 18, 255, cv2.THRESH_BINARY)[1]
        cv2.accumulateWeighted(g, self._bg, 0.08)
        self._warm += 1
        for z in cfg.zones:
            if z["type"] == "abaikan":
                cv2.fillPoly(diff, [np.array([[x * 320, y * 180] for x, y in z["points"]], np.int32)], 0)
        diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        pct = cv2.countNonZero(diff) / 576
        self._regions = [] if pct > 60 or self._warm <= 8 else self._areas(diff)
        if pct > 60:
            self._bg = None
            return 0.0
        return pct if self._warm > 8 else 0.0

    @staticmethod
    def _areas(diff) -> list[dict]:
        """Kotak di sekitar bagian yang bergerak, paling banyak empat yang terbesar."""
        import cv2
        import numpy as np
        found = cv2.findContours(cv2.dilate(diff, np.ones((9, 9), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
        rects = sorted((cv2.boundingRect(c) for c in found), key=lambda r: -r[2] * r[3])[:4]
        return [{"id": -i - 1, "label": "Gerakan", "kind": "gerakan", "box": [round(x / 320, 4), round(y / 180, 4), round((x + w) / 320, 4), round((y + h) / 180, 4)], "conf": 1}
                for i, (x, y, w, h) in enumerate(rects) if w * h > 60]

    # --- lingkaran utama
    def loop(self, stop: threading.Event):
        seq, n, t0 = 0, 0, time.time()
        while not stop.is_set():
            self._beat = time.time()
            self.load_model()
            new = reader.wait(seq, 2)
            if new == seq:
                self.fps = 0.0
                self._close_if_done()
                continue
            seq, n = new, n + 1
            if time.time() - t0 > 5:
                self.fps, n, t0 = round(n / (time.time() - t0), 1), 0, time.time()
            try:
                self.step(reader.frame, time.time())
            except Exception:
                log.exception("Deteksi gagal pada satu gambar")
                stop.wait(1)

    def step(self, frame, now: float):
        if cfg.mode == "privasi":
            self._bg, self.boxes, self.tracker = None, [], Tracker()
            self._show_moves([])
            self._close_if_done(force=True)
            return
        if ptz.moving:
            self._bg, self.boxes, self._motion_since = None, [], 0.0
            self._show_moves([])
            self._sharp = self._dim_since = 0.0
            self._flames = []
            self.tracker = Tracker()  # setelah kamera bergeser, posisi lama tidak berlaku
            self._close_if_done()
            return
        self._tamper(frame, now)
        self._fire(frame, now)
        pct = self.motion(frame)
        moving = pct >= cfg.motion_area
        self._show_moves(self._regions if moving and cfg.notify_motion else [])
        if moving:
            if now - self._motion_last > 1.5:
                self._motion_since = now
            self._motion_last = now
        busy = now - self._motion_last < 3 or self.event
        if self.model and now >= self._next_ai and (busy or self._want or now >= self._next_ai + 8):
            t = time.time()
            self._want = 0.0
            dets = self.predict(frame)
            self._slow = 0.8 * self._slow + 0.2 * (time.time() - t)
            self._next_ai = now + max(0.12, self._slow * 2)  # laptop lama: sisakan waktu untuk pekerjaan lain
            self._gray = profile.colorless(frame)
            self._tracks(frame, self.tracker.update([d for d in dets if d[0] != "benda"], now), now, [d for d in dets if d[0] == "benda"])
            self._seen_at = now
        elif now - self._next_ai > 2:
            self.boxes = []
        if moving and cfg.notify_motion and not self.event and now - self._motion_since > (1.0 if self.model else 0.4) and now - self.last_person > GAP:
            if not any(now - t.last < 5 for t in self.tracker.tracks if t.kind != "kendaraan" or t.moved > 0.3):
                self._open("gerakan", "Gerakan", "normal", [], frame, now)  # kotak gerakannya ikut digambar di foto
        if self.event and self.event["kind"] == "gerakan" and moving:
            self.event["seen"] = now
        self._close_if_done()

    def _tracks(self, frame, seen: list[Track], now: float, things: list[tuple] = ()):
        boxes = []
        people = [t for t in seen if t.kind == "orang"]
        crowd = len(people) if cfg.crowd and len(people) >= cfg.crowd else 0
        for t in people:
            self._carry(t, seen, things)
        for t in seen:
            if t.kind == "barang":
                self._bag(t, frame, now)
                if not t.told:
                    continue  # tas yang sedang dibawa orang tidak perlu ditampilkan
            boxes.append({"id": t.id, "label": (t.who or t.label) + (" jatuh" if t.fell else ""), "kind": t.kind, "box": [round(v, 4) for v in t.box], "conf": round(t.conf, 2)})
            if t.hits < 2 or t.kind == "barang":
                continue
            self._tally(t)
            if t.kind == "kendaraan":
                if not t.parked and t.moved >= 0.3 and now - t.still > 120:
                    t.home, t.far, t.moved = t.rest, 0.0, 0.0   # baru datang lalu parkir: kejadiannya selesai
                if t.moved < 0.3:
                    t.parked = t.parked or (now - t.still > 120 and t.hits > 5)
                    if not t.illegal and not self.event and self._blocking(t, now):
                        t.illegal = True
                        self._open(t.kind, t.label, "waspada", ["parkir di area terlarang"], frame, now, t)
                    continue  # parkir
                t.gone = t.gone + 1 if t.far > 0.5 else 0
                if t.parked and t.gone < 3:
                    continue  # kotaknya goyang sebentar, belum tentu berpindah
            if t.kind == "orang":
                self.last_person = now
                self._pose(t, frame, now)
            level, reasons = self._judge(t, now, crowd)
            self._study(t, frame, level, reasons, now)
            boxes[-1]["info"] = profile.describe({k: t.profile.get(k) for k in ("activity", "top", "color")})
            boxes[-1]["score"] = t.profile.get("score")
            if self.event and (self.event["kind"] != "gerakan" or self.event["kind"] == t.kind):
                self._extend(t, level, reasons, frame, now)
            else:
                if self.event:
                    self._promote(t, level, reasons, frame, now)
                else:
                    self._open(t.kind, t.label, level, reasons, frame, now, t)
            self._identify(t, frame)
            if t.kind == "orang" and self.armed() and cfg.siren_auto and not t.who and t.hits >= 3:
                siren.start("Orang terdeteksi saat siaga", auto=True)
        self.boxes = boxes

    @staticmethod
    def armed() -> bool:
        return cfg.mode == "siaga" or bool(cfg.night_siaga and in_window(cfg.night_start, cfg.night_end))

    @staticmethod
    def _carry(t: Track, seen: list[Track], things):
        """Catat barang yang menempel pada orang. Benda tajam baru dipercaya setelah tiga kali terlihat."""
        x1, y1, x2, y2 = t.box
        m = (y2 - y1) * .12
        for name, b in [(d[1], d[2]) for d in things] + [(o.label, o.box) for o in seen if o.kind == "barang"]:
            if x1 - m < (b[0] + b[2]) / 2 < x2 + m and y1 - m < (b[1] + b[3]) / 2 < y2 + m:
                t.items[name] = t.items.get(name, 0) + 1

    def _beside(self, t: Track, now: float) -> str:
        """Kendaraan parkir yang sedang didekati orang ini, dan sejak kapan."""
        foot, mid = t.box[3], (t.box[0] + t.box[2]) / 2
        for v in self.tracker.tracks:
            if v.kind == "kendaraan" and v.parked and v.box[0] - .04 < mid < v.box[2] + .04 and v.box[1] < foot < v.box[3] + .12:
                t.beside_at, t.beside_what = now, v.label.lower()
                t.beside = t.beside or now
                return t.beside_what
        if now - t.beside_at > 3:
            t.beside, t.beside_what = 0.0, ""
        return t.beside_what

    def _study(self, t: Track, frame, level: str, reasons: list[str], now: float):
        """Perbarui profil sekali sedetik."""
        if t.profile and now - t.looked < 1 and t.profile["level"] == level:
            return
        t.looked = now
        often = lambda v: max(set(v), key=v.count) if v else ""
        if t.kind == "orang":
            if not self._gray and t.box[3] - t.box[1] > .12 and len(t.tops) < 15 and not t.fell:
                a, b = profile.clothes(frame, t.box)
                t.tops += [a] if a else []
                t.bottoms += [b] if b else []
            t.profile = {"activity": profile.activity(t, profile.turns(t.path) >= 2, t.beside_what, now - t.first), "top": often(t.tops), "bottom": often(t.bottoms),
                         "items": [n for n, c in t.items.items() if c >= 3], "score": profile.score(LEVELS.index(level), reasons, bool(t.who))}
        else:
            if t.kind == "kendaraan" and not self._gray and len(t.colors) < 15:
                c = profile.main_color(profile.crop(frame, t.box, .25, .75))
                t.colors += [c] if c else []
            t.profile = {"color": often(t.colors), "score": profile.score(LEVELS.index(level), reasons, False)}
        t.profile["level"] = level

    def analyze(self) -> dict:
        """Lihat keadaan detik ini juga, tanpa menunggu ada gerakan."""
        if cfg.mode == "privasi":
            raise RuntimeError("Mode privasi aktif, kamera ditutup")
        if not self.model or not reader.online():
            raise RuntimeError(self.error or "Kamera atau pendeteksi belum siap")
        asked = self._want = time.time()
        while self._seen_at < asked and time.time() - asked < 6:
            time.sleep(.05)
        if self._seen_at < asked:
            raise RuntimeError("Kamera sedang bergerak atau laptop sibuk. Coba lagi sebentar.")
        now, out = time.time(), []
        for t in self.tracker.tracks:
            if now - t.last < 2 and t.kind in ("orang", "kendaraan", "hewan"):
                if not t.profile:  # baru sekali terlihat, atau kendaraan yang diam
                    self._study(t, reader.frame, "normal", [], now)
                p = t.profile
                out.append({"label": t.who or t.label, "kind": t.kind, "text": profile.describe(p), "score": p["score"], "plate": t.plate})
        out.sort(key=lambda x: -x["score"])
        return {"at": now, "items": out, "photo": self._photo(reader.frame, None, True)}

    def _judge(self, t: Track, now: float, crowd: int = 0) -> tuple[str, list[str]]:
        reasons, lv = [], 0
        armed, late = self.armed(), in_window(cfg.night_start, cfg.night_end)
        cx, foot = (t.box[0] + t.box[2]) / 2, t.box[3]
        if t.kind in ("orang", "kendaraan") and zone_hit(cx, min(foot, 0.999), "bahaya"):
            reasons.append("masuk zona bahaya")
            lv = 2
        if t.kind == "orang" and not t.who:
            if armed:
                reasons.append("saat siaga")
                lv = 2
            if late:
                reasons.append("jam rawan")
                lv = max(lv, 1)
            if now - t.first > cfg.loiter_seconds:
                reasons.append("mondar-mandir" if profile.turns(t.path) >= 2 else "berlama-lama di lokasi")
                lv = max(lv, 1)
            near = self._beside(t, now)
            if near and cfg.vehicle_seconds and now - t.beside > cfg.vehicle_seconds:
                reasons.append("lama di dekat kendaraan parkir")
                lv = max(lv, 1)
            if t.pose == "jongkok" and now - t.pose_since > 3 and (near or late):
                reasons.append("jongkok di tempat rawan")
                lv = max(lv, 1)
            if t.stranger >= 2:
                reasons.append("wajah tidak dikenal")
                lv = max(lv, 1)
            if cfg.detect_odd and self._odd_hour(now):
                reasons.append("jam yang biasanya sepi")
        if t.kind == "orang":
            for name, why in profile.WEAPONS.items():
                if t.items.get(name, 0) >= 3:
                    reasons.append(why)
                    lv = max(lv, 2 if late or armed else 1)
            if t.fell:
                reasons.append("orang jatuh")
                lv = 2
            if cfg.detect_run and self._running(t):
                reasons.append("berlari")
                lv = max(lv, 1 if late and not t.who else 0)
            if crowd:
                reasons.append("ramai")
                lv = max(lv, 1)
        if t.kind == "kendaraan" and t.parked and cfg.detect_parked:
            reasons.append(f"{t.label.lower()} yang parkir berpindah")
            lv = max(lv, 2 if late or armed else 1)
        if t.kind == "kendaraan" and not t.illegal and self._blocking(t, now):
            t.illegal = True
            reasons.append("parkir di area terlarang")
            lv = max(lv, 1)
        for way in self._lines(t, now):
            reasons.append(way)
            if way == "salah arah":
                lv = max(lv, 1)
        return LEVELS[lv], reasons

    def _lines(self, t: Track, now: float) -> list[str]:
        if len(t.trail) < 2 or t.kind not in ("orang", "kendaraan"):
            return []
        out, a, b = [], t.trail[-2][1:], t.trail[-1][1:]
        for i, z in enumerate(z for z in cfg.zones if z["type"] in ("garis", "searah")):
            way = crosses(a, b, *z["points"])
            if way and now - t.crossed.get(i, 0) > 3:
                t.crossed[i] = now
                if z["type"] == "searah":
                    if way < 0:
                        out.append("salah arah")
                    continue
                out.append("masuk lewat garis" if way > 0 else "keluar lewat garis")
                if t.kind == "orang":
                    self.count(way)
        return out

    @staticmethod
    def _blocking(t: Track, now: float) -> bool:
        return now - t.still > cfg.park_seconds and zone_hit((t.box[0] + t.box[2]) / 2, min(t.box[3], .999), "parkir")

    @staticmethod
    def _tally(t: Track):
        """Hitungan harian: tiap orang atau kendaraan yang lewat dihitung sekali per kemunculan."""
        if not t.counted and t.hits >= 3 and (t.kind == "orang" or (t.kind == "kendaraan" and t.moved >= .3)):
            t.counted = True
            db.tally("Orang" if t.kind == "orang" else t.label)

    def _odd_hour(self, now: float) -> bool:
        """Jam ini tidak pernah ada orang pada 14 hari terakhir, padahal catatannya sudah cukup."""
        key = int(now // 3600)
        if self._odd[0] != key:
            first = db.one("SELECT min(day) d FROM health")["d"]
            old = bool(first) and first <= time.strftime("%Y-%m-%d", time.localtime(now - 7 * 86400))
            hour = time.strftime("%H", time.localtime(now))
            self._odd = (key, old and not db.one("SELECT 1 FROM events WHERE kind='orang' AND start>? AND start<? AND strftime('%H',start,'unixepoch','localtime')=?", now - 14 * 86400, now - 3600, hour))
        return self._odd[1]

    def _fire(self, frame, now: float):
        """Indikasi api: nyala oranye-kuning yang bentuknya terus berubah tetapi tetap di satu tempat selama 8 detik.
        Lampu berbentuk tetap, kendaraan berpindah, dan gambar malam tanpa warna tidak dihitung."""
        import cv2
        import numpy as np
        if not cfg.detect_fire or now - self._fire_at < .5:
            return
        self._fire_at = now
        small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA).astype(np.int16)
        b, g, r = small[..., 0], small[..., 1], small[..., 2]
        m = ((r > 200) & (g > 80) & (b < 150) & (r > g + 25) & (g > b + 20)).astype(np.uint8)
        for o in self._boxes:
            if o["kind"] != "orang":
                continue
            x1, y1, x2, y2 = o["box"]
            m[int(y1 * 180):int(y2 * 180) + 1, int(x1 * 320):int(x2 * 320) + 1] = 0
        self._flames = [f for f in self._flames if now - f[0] < 8] + [(now, m)]
        if len(self._flames) < 12 or now - self._flames[0][0] < 6:
            return
        masks = [f[1] for f in self._flames]
        areas = [int(x.sum()) for x in masks]
        if sum(a > 60 for a in areas) < len(areas) * .85 or max(areas) > 320 * 180 * .5:
            return
        same = [float((p & q).sum()) / max(1, int((p | q).sum())) for p, q in zip(masks, masks[1:])]
        spots = [(float(xs.mean()), float(ys.mean())) for ys, xs in (np.nonzero(x) for x in masks) if len(xs)]
        drift = max(max(s[i] for s in spots) - min(s[i] for s in spots) for i in (0, 1))
        if not (.15 < sum(same) / len(same) < .88 and drift < 40) or now - self._fire_told < 600 or self.event:
            return
        self._fire_told = now
        ys, xs = np.nonzero(masks[-1]) if areas[-1] else ([0], [0])
        t = Track("api", "Indikasi api", (min(xs) / 320, min(ys) / 180, (max(xs) + 1) / 320, (max(ys) + 1) / 180), .6, now)
        self._open("api", "Indikasi api", "bahaya", ["nyala seperti api"], frame, now, t)

    @staticmethod
    def today() -> dict:
        try:
            d = json.loads(db.meta("lewat") or "{}")
        except ValueError:
            d = {}
        day = time.strftime("%Y-%m-%d")
        return d if d.get("day") == day else {"day": day, "in": 0, "out": 0}

    def count(self, way: int):
        d = self.today()
        d["in" if way > 0 else "out"] += 1
        db.set_meta("lewat", json.dumps(d))

    @staticmethod
    def _running(t: Track) -> bool:
        """Lebih dari 1,7 kali tinggi badan per detik, terus-menerus sekitar satu detik."""
        tall = (t.box[3] - t.box[1]) * 9 / 16
        old = [p for p in t.trail if 0.8 <= t.trail[-1][0] - p[0] <= 1.6]
        if not old or tall < 0.03 or t.hits < 5:
            return t.ran
        ts, x, y = old[-1]
        t2, x2, y2 = t.trail[-1]
        if math.hypot(x2 - x, (y2 - y) * 9 / 16) / tall / (t2 - ts) > 1.7:
            t.ran = True
        return t.ran

    def _pose(self, t: Track, frame, now: float):
        """Orang yang tadinya berdiri lalu terbaring sedikitnya 4 detik."""
        if not self.pose or t.fell or now - t.posed < 0.8 or t.box[3] - t.box[1] < 0.08:
            return
        t.posed = now
        h, w = frame.shape[:2]
        bw, bh = (t.box[2] - t.box[0]) * w, (t.box[3] - t.box[1]) * h
        m = 0.15 * max(bw, bh)
        crop = frame[max(0, int(t.box[1] * h - m)):int(t.box[3] * h + m), max(0, int(t.box[0] * w - m)):int(t.box[2] * w + m)]
        r = self.pose.predict(crop, imgsz=320, conf=0.35, verbose=False)[0]
        if r.keypoints is None or r.keypoints.conf is None or not len(r.keypoints.conf):
            down = None
        else:
            k = max(range(len(r.boxes)), key=lambda n: float(r.boxes.xywh[n][2] * r.boxes.xywh[n][3]))
            down = lying(r.keypoints.xy[k].tolist(), r.keypoints.conf[k].tolist(), (bw, bh))
            pose = "" if down else profile.posture(r.keypoints.xy[k].tolist(), r.keypoints.conf[k].tolist())
            if pose != t.pose:
                t.pose, t.pose_since = pose, now
        down = down if cfg.detect_fall else None
        if down is False:
            t.stood, t.down = True, 0.0
        elif down and t.stood:
            t.down = t.down or now
            t.fell = now - t.down >= 4

    def _bag(self, t: Track, frame, now: float):
        c = ((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2)
        for p in self.tracker.tracks:
            if p.kind == "orang" and now - p.last < 5:
                size = p.box[3] - p.box[1]
                if p.box[0] - size * .5 < c[0] < p.box[2] + size * .5 and p.box[1] - .1 < c[1] < p.box[3] + .15:
                    t.near = now
        if t.told or t.far > 0.4 or t.hits < 6 or now - max(t.first, t.near) < cfg.bag_seconds or self.event:
            return
        t.told = True
        self._open("barang", f"{t.label} tertinggal", "waspada", ["barang tertinggal"], frame, now, t)

    def _tamper(self, frame, now: float):
        """Gambar yang mendadak kehilangan hampir semua detail berarti lensa ditutup, disemprot, atau diburamkan."""
        import cv2
        if not cfg.detect_tamper or now - self._tamper_at < 1:
            return
        self._tamper_at = now
        sharp = float(cv2.Laplacian(cv2.cvtColor(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
        if not self._sharp:
            self._sharp = sharp
        elif self._sharp > 20 and sharp < self._sharp * 0.12:
            self._dim_since = self._dim_since or now
            if now - self._dim_since > 8 and not self._dimmed:
                self._dimmed = True
                eid = db.add_event("sistem", "Kamera tertutup atau buram", "bahaya", ["kamera ditutup"], start=now)
                rel = f"{time.strftime('%Y-%m')}/{eid}.jpg"
                atomic_write(MEDIA / rel, self._photo(frame, None))
                db.set_event(eid, photo=rel)
                alerts.send("🚨 Kamera tertutup, dirusak, atau buram. Periksa sekarang.", MEDIA / rel, "photo", "bahaya", [[("📷 Foto sekarang", "photo"), ("🚨 Sirine", "siren:ask")]])
            elif now - self._dim_since > 900:
                self._sharp = sharp  # memang keadaan barunya, misalnya kabut atau lampu mati
        else:
            self._dim_since, self._dimmed = 0.0, False
            self._sharp += (sharp - self._sharp) * 0.02

    # --- mengenali wajah & plat (di belakang layar, tidak menahan deteksi)
    def _identify(self, t: Track, frame):
        if self._look._work_queue.qsize() > 1 or t.who or t.plate or t.tries >= 12:
            return
        x1, y1, x2, y2 = t.box
        h, w = frame.shape[:2]
        crop = frame[max(0, int((y1 - 0.02) * h)):int(y2 * h), max(0, int((x1 - 0.02) * w)):int((x2 + 0.02) * w)]
        ev = self.event
        if t.kind == "orang" and db.one("SELECT 1 FROM faces LIMIT 1"):
            t.tries += 1

            def face(crop=crop.copy()):
                st, name = self.faces.who(crop)
                if st == "dikenal":
                    t.who = name
                    if ev:
                        ev["who"] = name
                elif st == "asing":
                    t.stranger += 1
            self._look.submit(face)
        elif t.kind == "kendaraan" and cfg.read_plates and t.label != "Sepeda" and (x2 - x1) > 0.08:
            t.tries += 1

            def plate(crop=crop.copy()):
                p = self.read_plate(crop)
                if p:
                    t.plate = p
                    if ev and ev.get("plate") != p:
                        info = db.seen_plate(p)
                        ev["plate"] = p
                        ev["owner"] = info["owner"]
            self._look.submit(plate)

    def read_plate(self, img) -> str:
        from .plates import find_plate
        if self._ocr is None:
            if time.time() < self._ocr_retry:
                return ""
            self._ocr_retry = time.time() + 600
            try:
                from rapidocr_onnxruntime import RapidOCR
                self._ocr = RapidOCR()
            except Exception:
                return ""
        try:
            res = self._ocr(img)[0] or []
            return find_plate([str(r[1]) for r in res])
        except Exception:
            return ""

    # --- kejadian
    def _photo(self, frame, t: Track | None, everything: bool = False) -> bytes:
        import cv2
        img = blur_zones(frame).copy()
        for b in self.boxes if everything else self._moves if not t else ():
            h, w = img.shape[:2]
            x1, y1, x2, y2 = (int(v * (w if i % 2 == 0 else h)) for i, v in enumerate(b["box"]))
            cv2.rectangle(img, (x1, y1), (x2, y2), (60, 220, 255) if b["kind"] == "gerakan" else (60, 90, 255), 2)
            cv2.putText(img, b["label"].encode("ascii", "ignore").decode(), (x1, max(16, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 2)
        if t:
            h, w = img.shape[:2]
            color = {"orang": (60, 90, 255), "kendaraan": (255, 170, 40), "hewan": (90, 200, 90), "barang": (0, 200, 255)}.get(t.kind, (255, 255, 255))
            p1, p2 = (int(t.box[0] * w), int(t.box[1] * h)), (int(t.box[2] * w), int(t.box[3] * h))
            cv2.rectangle(img, p1, p2, color, 3)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 84])[1].tobytes()

    def _open(self, kind, label, level, reasons, frame, now, t: Track | None = None):
        eid = db.add_event(kind, label, level, reasons, start=now)
        rel = f"{time.strftime('%Y-%m')}/{eid}.jpg"
        atomic_write(MEDIA / rel, self._photo(frame, t))
        db.set_event(eid, photo=rel)
        self.event = {"id": eid, "kind": kind, "label": label, "level": level, "reasons": list(reasons), "start": now, "seen": now,
                      "photo": rel, "best": t.conf * self._size(t) if t else 0, "who": "", "plate": "", "owner": "", "sent": "", "profile": {}}
        if t:
            self._keep_profile(self.event, t)
        self._light(self.event, now)
        # Foto pertama dikirim setelah jeda singkat supaya nama/plat sempat terbaca dan fotonya yang terbaik.
        threading.Timer(0.3 if level == "bahaya" else 0.8 if kind == "gerakan" else 1.2, self._notify, (self.event,)).start()

    @staticmethod
    def _size(t: Track) -> float:
        return (t.box[2] - t.box[0]) * (t.box[3] - t.box[1])

    def _promote(self, t, level, reasons, frame, now):
        """Gerakan biasa ternyata orang/kendaraan."""
        ev = self.event
        ev.update(kind=t.kind, label=t.label)
        db.x("UPDATE events SET kind=? WHERE id=?", t.kind, ev["id"])
        db.set_event(ev["id"], label=t.label)
        ev["best"] = 0
        self._extend(t, level, reasons, frame, now)
        if ev["sent"] == "gerakan":
            ev["sent"] = ""
        threading.Timer(0.5, self._notify, (ev,)).start()

    def _extend(self, t, level, reasons, frame, now):
        ev = self.event
        ev["seen"] = now
        names = ev["label"].split(", ")
        if t.label not in names and len(names) < 4:
            ev["label"] += f", {t.label}"
        if t.kind == "orang" and ev["kind"] != "orang":
            ev["kind"], ev["best"] = "orang", 0
            db.x("UPDATE events SET kind='orang' WHERE id=?", ev["id"])
        self._keep_profile(ev, t)
        self._light(ev, now)
        new = [r for r in reasons if r not in ev["reasons"]]
        ev["reasons"] += new
        score = t.conf * self._size(t)
        if score > ev["best"] * 1.25 and (t.kind == ev["kind"]):
            ev["best"] = score
            atomic_write(MEDIA / ev["photo"], self._photo(frame, t))
        if LEVELS.index(level) > LEVELS.index(ev["level"]):
            ev["level"] = level
            threading.Timer(0.2, self._notify, (ev,)).start()
        if new or now - ev.get("saved", 0) > 5:
            ev["saved"] = now
            db.set_event(ev["id"], end=now, level=ev["level"], reasons=ev["reasons"], label=ev["label"], who=ev["who"], plate=ev["plate"], profile=ev["profile"])

    @staticmethod
    def _keep_profile(ev: dict, t: Track):
        """Kejadian menyimpan profil orang yang paling mengkhawatirkan, dengan skor tertingginya."""
        p = t.profile
        if not p or t.kind not in ("orang", "kendaraan") or (t.kind == "kendaraan" and ev["kind"] == "orang"):
            return
        old = ev["profile"]
        if not old or p["score"] >= old.get("score", 0) or old.get("id") == t.id:
            ev["profile"] = {**p, "id": t.id, "score": max(p["score"], old.get("score", 0))}

    def _light(self, ev: dict, now: float):
        """Lampu kamera menyala saat ada orang di jam rawan, lalu mati lagi setelah kejadiannya selesai."""
        if self._lamp or ev["kind"] != "orang" or not cfg.night_light or not in_window(cfg.night_start, cfg.night_end) or ev.get("lamp"):
            return
        ev["lamp"] = self._lamp = True

        def go():
            if not camera.light(True)[0]:
                self._lamp = False
        threading.Thread(target=go, daemon=True).start()

    def caption(self, ev: dict) -> str:
        icon = {"normal": {"orang": "🚶", "kendaraan": "🚗", "hewan": "🐈", "barang": "🎒", "api": "🔥"}.get(ev["kind"], "👁"), "waspada": "⚠️", "bahaya": "🚨"}[ev["level"]]
        who = ev["who"] or ev["label"]
        lines = [f"{icon} {who} · {time.strftime('%d/%m %H:%M:%S', time.localtime(ev['start']))}", cfg.camera_name]
        if profile.describe(ev["profile"]):
            lines.append(profile.describe(ev["profile"]))
        if ev["kind"] == "orang" and ev["profile"]:
            lines.append(f"Skor ancaman: {ev['profile']['score']}/100")
        if ev["reasons"]:
            lines.append("Alasan: " + ", ".join(ev["reasons"]))
        if ev["plate"]:
            lines.append(f"Plat: {ev['plate']}" + (f" ({ev['owner']})" if ev["owner"] else ""))
        return "\n".join(lines)

    def _notify(self, ev: dict):
        """Kirim foto sekali per kejadian, dan sekali lagi bila tingkatnya naik."""
        try:
            if ev["sent"] == ev["level"] or (ev["sent"] and LEVELS.index(ev["level"]) <= max(0, LEVELS.index(ev["sent"]) if ev["sent"] in LEVELS else 0)):
                return
            now = time.time()
            if ev["level"] == "normal":
                if now - self._last_sent.get(ev["kind"], 0) < cfg.notify_cooldown:
                    return
                self._last_sent[ev["kind"]] = now
            ev["sent"] = ev["level"] if ev["kind"] != "gerakan" else "gerakan"
            ev["told"] = True
            check = [[("✅ Benar", f"inc:benar:{ev['id']}"), ("❌ Alarm palsu", f"inc:palsu:{ev['id']}")]] if ev["level"] != "normal" else []
            btn = check + [[("🎬 Klip", f"clip:{ev['id']}"), ("📷 Foto sekarang", "photo")], [("🚨 Sirine", "siren:ask"), ("☰ Menu", "menu")]]
            alerts.send(self.caption(ev), MEDIA / ev["photo"], "photo", ev["level"], btn)
        except Exception:
            log.exception("Notifikasi gagal dibuat")

    def _close_if_done(self, force: bool = False):
        ev = self.event
        if not ev or (not force and time.time() - ev["seen"] < GAP and time.time() - ev["start"] < 600):
            return
        self.event = None
        db.set_event(ev["id"], end=ev["seen"], level=ev["level"], reasons=ev["reasons"], label=ev["label"], who=ev["who"], plate=ev["plate"], profile=ev["profile"])
        if self._lamp:
            self._lamp = False
            if not siren.active:
                threading.Thread(target=camera.light, args=(False,), daemon=True).start()
        self._pool.submit(self._clip, ev)

    def _story(self, ev: dict) -> str:
        """Ringkasan kejadian dari layanan AI, hanya dari catatan teks. Gambar tidak dikirim."""
        if not (cfg.ai_events and ai.ready()) or ev["kind"] not in ("orang", "kendaraan") or (ev["level"] == "normal" and time.time() - self._story_at < 120):
            return ""
        self._story_at = time.time()
        facts = f"{self.caption(ev)}\nTingkat: {ev['level']}\nLama: {max(1, round(ev['seen'] - ev['start']))} detik"
        return ai.ask(facts, "Kamu petugas CCTV rumah. Ringkas kejadian ini dalam 2 sampai 3 kalimat bahasa Indonesia, hanya dari data yang diberikan, lalu satu saran tindakan. Jangan menambah fakta. Tanpa format.", 300)[:600]

    def _clip(self, ev: dict):
        story = ""
        try:
            story = self._story(ev)
            if story:
                db.set_event(ev["id"], note=story)
        except Exception:
            log.exception("Ringkasan AI gagal")
        try:
            start, end = ev["start"] - 6, min(ev["seen"] + 4, ev["start"] + 90)
            rel = ev["photo"].replace(".jpg", ".mp4")
            if not recorder.clip(start, end, MEDIA / rel):
                return
            db.set_event(ev["id"], clip=rel)
            if ev.get("told") and ev["level"] != "normal":
                alerts.send("🎬 Klip: " + self.caption(ev) + (f"\n\n🤖 {story}" if story else ""), MEDIA / rel, "video", ev["level"])
        except Exception:
            log.exception("Klip gagal dibuat")


detector = Detector()


def convert(pt: str, size: int, out: str):
    """Ubah model ke OpenVINO dan coba sekali. Folder tujuan baru terisi bila semuanya berhasil."""
    import numpy as np
    from ultralytics import YOLO
    task = "pose" if "-pose" in pathlib.Path(pt).name else "detect"
    made = pathlib.Path(YOLO(pt, task=task).export(format="openvino", imgsz=size, verbose=False))
    YOLO(str(made), task=task).predict(np.zeros((720, 1280, 3), np.uint8), imgsz=size, verbose=False)
    shutil.rmtree(out, ignore_errors=True)
    made.replace(out)
    (pathlib.Path(out) / "siap").touch()


if __name__ == "__main__" and "--ubah" in sys.argv:
    convert(sys.argv[2], int(sys.argv[3]), sys.argv[4])
