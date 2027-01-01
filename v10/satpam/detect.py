"""Pendeteksi: gerakan dulu (ringan), baru model orang/kendaraan/hewan. Satu rangkaian kemunculan
menjadi satu kejadian, supaya HP tidak kebanjiran pesan."""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import alerts, camera
from .camera import ptz, reader
from .core import DATA, HOME, MEDIA, atomic_write, cfg, in_window, log
from .record import recorder
from .siren import siren
from .store import db

COCO = {0: ("orang", "Orang"), 1: ("kendaraan", "Sepeda"), 2: ("kendaraan", "Mobil"), 3: ("kendaraan", "Motor"), 5: ("kendaraan", "Bus"),
        7: ("kendaraan", "Truk"), 14: ("hewan", "Burung"), 15: ("hewan", "Kucing"), 16: ("hewan", "Anjing")}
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


class Track:
    def __init__(self, kind, label, box, conf, now):
        self.kind, self.label, self.box, self.conf = kind, label, box, conf
        self.first = self.last = now
        self.home = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        self.hits, self.moved, self.who, self.stranger, self.plate, self.tries = 1, 0.0, "", 0, "", 0

    def update(self, box, conf, label, now):
        self.box, self.last, self.hits = box, now, self.hits + 1
        if conf > self.conf:
            self.conf, self.label = conf, label
        c = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        size = max(0.03, math.hypot(box[2] - box[0], box[3] - box[1]))
        self.moved = max(self.moved, math.dist(c, self.home) / size)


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
        self.tracks = [t for t in self.tracks if now - t.last < (1800 if t.kind == "kendaraan" and t.moved < 0.3 and t.hits > 2 else GAP)]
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
        self.model = None
        self.error = ""
        self.fps = 0.0
        self.boxes: list[dict] = []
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

    # --- model
    def load_model(self):
        """Muat YOLO di belakang layar. Selama belum siap, gerakan tetap dicatat."""
        if self.model or time.time() < self._retry:
            return
        self._retry = time.time() + 300

        def go():
            try:
                from ultralytics import YOLO
                spot = next((p for p in (DATA / "models" / "yolov8n.pt", HOME / "yolov8n.pt") if p.is_file()), DATA / "models" / "yolov8n.pt")
                spot.parent.mkdir(exist_ok=True)
                self.model = YOLO(str(spot))
                self.error = ""
            except Exception as e:
                self.error = f"Pendeteksi orang belum siap: {e}"[:180]
                log.warning(self.error)
        threading.Thread(target=go, daemon=True, name="muat-yolo").start()

    def _wanted(self) -> list[int]:
        on = {"orang": cfg.detect_person, "kendaraan": cfg.detect_vehicle, "hewan": cfg.detect_animal}
        return [i for i, (k, _) in COCO.items() if on[k]]

    def predict(self, frame) -> list[tuple]:
        h, w = frame.shape[:2]
        classes = self._wanted()
        if not classes:
            return []
        r = self.model.predict(frame, imgsz=416, conf=cfg.confidence, classes=classes, verbose=False)[0]
        out = []
        for b in r.boxes:
            c = int(b.cls[0])
            if c not in COCO:
                continue
            x1, y1, x2, y2 = (float(v) for v in b.xyxy[0])
            box = (x1 / w, y1 / h, x2 / w, y2 / h)
            if zone_hit((box[0] + box[2]) / 2, box[3], "abaikan"):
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
        if pct > 60:
            self._bg = None
            return 0.0
        return pct if self._warm > 8 else 0.0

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
            self._close_if_done(force=True)
            return
        if ptz.moving:
            self._bg, self.boxes, self._motion_since = None, [], 0.0
            self.tracker = Tracker()  # setelah kamera bergeser, posisi lama tidak berlaku
            self._close_if_done()
            return
        pct = self.motion(frame)
        moving = pct >= cfg.motion_area
        if moving:
            if now - self._motion_last > 1.5:
                self._motion_since = now
            self._motion_last = now
        busy = now - self._motion_last < 3 or self.event
        if self.model and now >= self._next_ai and (busy or now >= self._next_ai + 8):
            t = time.time()
            dets = self.predict(frame)
            self._slow = 0.8 * self._slow + 0.2 * (time.time() - t)
            self._next_ai = now + max(0.3, self._slow * 1.5)  # laptop lama: sisakan waktu untuk pekerjaan lain
            self._tracks(frame, self.tracker.update(dets, now), now)
        elif now - self._next_ai > 2:
            self.boxes = []
        if moving and cfg.notify_motion and not self.event and now - self._motion_since > (2.5 if self.model else 1.2) and now - self.last_person > GAP:
            if not any(now - t.last < 5 for t in self.tracker.tracks if t.kind != "kendaraan" or t.moved > 0.3):
                self._open("gerakan", "Gerakan", "normal", [], frame, now)
        if self.event and self.event["kind"] == "gerakan" and moving:
            self.event["seen"] = now
        self._close_if_done()

    def _tracks(self, frame, seen: list[Track], now: float):
        boxes = []
        for t in seen:
            boxes.append({"label": t.who or t.label, "kind": t.kind, "box": [round(v, 4) for v in t.box], "conf": round(t.conf, 2)})
            if t.hits < 2:
                continue
            if t.kind == "kendaraan" and t.moved < 0.3:
                continue  # parkir
            if t.kind == "orang":
                self.last_person = now
            level, reasons = self._judge(t, now)
            if self.event and (self.event["kind"] != "gerakan" or self.event["kind"] == t.kind):
                self._extend(t, level, reasons, frame, now)
            else:
                if self.event:
                    self._promote(t, level, reasons, frame, now)
                else:
                    self._open(t.kind, t.label, level, reasons, frame, now, t)
            self._identify(t, frame)
            if t.kind == "orang" and cfg.mode == "siaga" and cfg.siren_auto and not t.who and t.hits >= 3:
                siren.start("Orang terdeteksi saat siaga", auto=True)
        self.boxes = boxes

    def _judge(self, t: Track, now: float) -> tuple[str, list[str]]:
        reasons, lv = [], 0
        cx, foot = (t.box[0] + t.box[2]) / 2, t.box[3]
        if t.kind in ("orang", "kendaraan") and zone_hit(cx, min(foot, 0.999), "bahaya"):
            reasons.append("masuk zona bahaya")
            lv = 2
        if t.kind == "orang" and not t.who:
            if cfg.mode == "siaga":
                reasons.append("saat siaga")
                lv = 2
            if in_window(cfg.night_start, cfg.night_end):
                reasons.append("jam rawan")
                lv = max(lv, 1)
            if now - t.first > cfg.loiter_seconds:
                reasons.append("mondar-mandir")
                lv = max(lv, 1)
            if t.stranger >= 2:
                reasons.append("wajah tidak dikenal")
                lv = max(lv, 1)
        return LEVELS[lv], reasons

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
    def _photo(self, frame, t: Track | None) -> bytes:
        import cv2
        img = frame.copy()
        if t:
            h, w = img.shape[:2]
            color = {"orang": (60, 90, 255), "kendaraan": (255, 170, 40), "hewan": (90, 200, 90)}.get(t.kind, (255, 255, 255))
            p1, p2 = (int(t.box[0] * w), int(t.box[1] * h)), (int(t.box[2] * w), int(t.box[3] * h))
            cv2.rectangle(img, p1, p2, color, 3)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 84])[1].tobytes()

    def _open(self, kind, label, level, reasons, frame, now, t: Track | None = None):
        eid = db.add_event(kind, label, level, reasons, start=now)
        rel = f"{time.strftime('%Y-%m')}/{eid}.jpg"
        atomic_write(MEDIA / rel, self._photo(frame, t))
        db.set_event(eid, photo=rel)
        self.event = {"id": eid, "kind": kind, "label": label, "level": level, "reasons": list(reasons), "start": now, "seen": now,
                      "photo": rel, "best": t.conf * self._size(t) if t else 0, "who": "", "plate": "", "owner": "", "sent": ""}
        # Foto pertama dikirim setelah jeda singkat supaya nama/plat sempat terbaca dan fotonya yang terbaik.
        threading.Timer(0.3 if level == "bahaya" else 2.5, self._notify, (self.event,)).start()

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
            db.set_event(ev["id"], end=now, level=ev["level"], reasons=ev["reasons"], label=ev["label"], who=ev["who"], plate=ev["plate"])

    def caption(self, ev: dict) -> str:
        icon = {"normal": {"orang": "🚶", "kendaraan": "🚗", "hewan": "🐈"}.get(ev["kind"], "👁"), "waspada": "⚠️", "bahaya": "🚨"}[ev["level"]]
        who = ev["who"] or ev["label"]
        lines = [f"{icon} {who} · {time.strftime('%d/%m %H:%M:%S', time.localtime(ev['start']))}", cfg.camera_name]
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
            btn = [[("🎬 Klip", f"clip:{ev['id']}"), ("📷 Foto sekarang", "photo")], [("🚨 Sirine", "siren:ask"), ("☰ Menu", "menu")]]
            alerts.send(self.caption(ev), MEDIA / ev["photo"], "photo", ev["level"], btn)
        except Exception:
            log.exception("Notifikasi gagal dibuat")

    def _close_if_done(self, force: bool = False):
        ev = self.event
        if not ev or (not force and time.time() - ev["seen"] < GAP and time.time() - ev["start"] < 600):
            return
        self.event = None
        db.set_event(ev["id"], end=ev["seen"], level=ev["level"], reasons=ev["reasons"], label=ev["label"], who=ev["who"], plate=ev["plate"])
        self._pool.submit(self._clip, ev)

    def _clip(self, ev: dict):
        try:
            start, end = ev["start"] - 6, min(ev["seen"] + 4, ev["start"] + 90)
            rel = ev["photo"].replace(".jpg", ".mp4")
            if not recorder.clip(start, end, MEDIA / rel):
                return
            db.set_event(ev["id"], clip=rel)
            if ev.get("told") and ev["level"] != "normal":
                alerts.send("🎬 Klip: " + self.caption(ev), MEDIA / rel, "video", ev["level"])
        except Exception:
            log.exception("Klip gagal dibuat")


detector = Detector()
