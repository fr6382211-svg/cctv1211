"""Detektor YOLO Lokal v10 (mengambil video dari go2rtc lokal -> 0 koneksi tambahan ke EZVIZ).
- Deteksi orang/hewan/kendaraan lokal (tanpa internet)
- Pembacaan plat nomor lewat OCR lokal (plate_ocr.py)
- Notifikasi langsung dikirim tanpa menunggu AI
- Ringkasan DeepSeek dimasukkan ke ai_queue (background non-blocking)"""
from __future__ import annotations

import collections
import datetime
import os
import pathlib
import subprocess
import threading
import time
import uuid
from .. import db
from ..ai import deepseek_pool, person_profiler, plate_ocr
from ..settings import cfg, find_ffmpeg, parse_roi
from . import hud_overlay
from .hub import hub

_COCO_MAP = {
    0: ("Orang", "person"),
    1: ("Sepeda", "vehicle"),
    2: ("Mobil", "vehicle"),
    3: ("Motor", "vehicle"),
    5: ("Bus", "vehicle"),
    7: ("Truk", "vehicle"),
    15: ("Kucing", "animal"),
    16: ("Anjing", "animal"),
}


class DetectorEngine:
    def __init__(self, source_fn=None, notifier_fn=None):
        self._source_fn = source_fn or (lambda: hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL)
        self._notifier_fn = notifier_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_frame_ts = 0.0
        self.last_person_ts = 0.0
        self._person_streak_start: float = 0.0
        self.latest_jpg: bytes = b""
        self.latest_jpg_ts: float = 0.0
        self.mjpeg_clients: int = 0
        self.fps = 0.0
        self.frame_luma = 128.0
        self.night_active = False
        self.online = False
        self.last_error = ""
        # (waktu, JPEG) ~10 fps selama ~10 detik; JPEG agar RAM tetap belasan MB, bukan ratusan MB
        self._pre_frames: collections.deque = collections.deque(maxlen=100)
        self._clip_slots = threading.BoundedSemaphore(2)
        self.latest_person_profile: dict = {}
        self.latest_person_profile_ts: float = 0.0
        self.latest_detections: list[dict] = []
        self.latest_detections_ts: float = 0.0
        self.last_motion_ts: float = 0.0
        self.last_motion_pct: float = 0.0
        self._motion_bg = None
        self._model = None
        self._model_thread: threading.Thread | None = None
        self._model_retry_at = 0.0
        self._predict_lock = threading.Lock()
        self._last_frame = None
        self._static_objs: list[dict] = []

    def detect_pixel_motion(self, frame) -> tuple[bool, float, list[tuple[int, int, int, int]]]:
        """Sensor gerakan pixel real-time (<2ms CPU) untuk menangkap SEMUA pergerakan (terlihat jelas maupun samar) di detik itu juga."""
        if not cfg.MOTION_DETECT_ENABLED or frame is None:
            return False, 0.0, []
        try:
            import cv2
            fh, fw = frame.shape[:2]
            small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (9, 9), 0)
            if self._motion_bg is None:
                self._motion_bg = gray.astype("float32")
                return False, 0.0, []
            bg_u8 = cv2.convertScaleAbs(self._motion_bg)
            diff = cv2.absdiff(bg_u8, gray)
            _, thresh = cv2.threshold(diff, int(cfg.MOTION_DIFF_THRESH), 255, cv2.THRESH_BINARY)
            thresh = cv2.dilate(thresh, None, iterations=2)
            # Perbarui latar adaptif secara halus agar perubahan cahaya matahari tidak memicu alarm palsu
            cv2.accumulateWeighted(gray.astype("float32"), self._motion_bg, 0.08)

            changed_px = int(cv2.countNonZero(thresh))
            total_px = 320 * 180
            pct = round((changed_px / total_px) * 100.0, 2)
            # Abaikan kilatan lampu/switch IR mendadak (>75% seluruh frame berubah sekaligus)
            if pct > 75.0 or pct < float(cfg.MOTION_MIN_AREA_PCT):
                return False, pct, []

            contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            sx, sy = fw / 320.0, fh / 180.0
            min_cnt_area = max(18.0, total_px * (float(cfg.MOTION_MIN_AREA_PCT) / 100.0) * 0.45)
            boxes: list[tuple[int, int, int, int]] = []
            for c in sorted(contours, key=cv2.contourArea, reverse=True)[:4]:
                if cv2.contourArea(c) < min_cnt_area:
                    continue
                x, y, w, h = cv2.boundingRect(c)
                boxes.append((int(x * sx), int(y * sy), int((x + w) * sx), int((y + h) * sy)))
            if not boxes:
                return False, pct, []
            return True, pct, boxes
        except Exception:
            return False, 0.0, []

    def _ensure_model(self):
        """Muat YOLO di background & coba lagi tiap menit (mis. internet mati saat pertama kali mengunduh model)."""
        if self._model is not None or time.time() < self._model_retry_at:
            return
        if self._model_thread and self._model_thread.is_alive():
            return
        self._model_retry_at = time.time() + 60.0

        def _load():
            try:
                from ultralytics import YOLO
                self._model = YOLO("yolov8n.pt")
                self.last_error = ""
            except Exception as e:
                self.last_error = f"Model deteksi orang belum siap, dicoba lagi otomatis: {str(e)[:160]}"
        self._model_thread = threading.Thread(target=_load, daemon=True, name="v10-yolo-load")
        self._model_thread.start()

    def _predict(self, frame) -> list:
        if self._model is None:
            return []
        with self._predict_lock:  # dipakai bersama oleh loop deteksi dan /analisa
            return self._model.predict(frame, imgsz=cfg.YOLO_IMGSZ, conf=cfg.CONF, verbose=False)

    def _note_person_seen(self, now_ts: float):
        """Hitung lama orang berada di depan kamera; jeda > 6 detik dianggap kedatangan baru."""
        if (now_ts - self.last_person_ts) > 6.0 or self._person_streak_start <= 0.0:
            self._person_streak_start = now_ts
        self.last_person_ts = now_ts

    def _track_static(self, label: str, box: tuple[int, int, int, int], now_ts: float) -> tuple[dict, bool]:
        """Kenali objek yang diam di tempat (mobil parkir) agar tidak dicatat sebagai kejadian baru tiap beberapa detik."""
        self._static_objs = [o for o in self._static_objs if now_ts - o["seen"] < 600.0]
        x1, y1, x2, y2 = box
        for o in self._static_objs:
            ax1, ay1, ax2, ay2 = o["box"]
            inter = max(0, min(x2, ax2) - max(x1, ax1)) * max(0, min(y2, ay2) - max(y1, ay1))
            union = (x2 - x1) * (y2 - y1) + (ax2 - ax1) * (ay2 - ay1) - inter
            if o["label"] == label and union > 0 and inter / union >= 0.6:
                o["seen"], o["box"] = now_ts, box
                return o, True
        o = {"label": label, "box": box, "seen": now_ts, "uid": "", "plate": "", "ocr_tries": 0, "ocr_ts": 0.0}
        self._static_objs.append(o)
        return o, False

    def _retry_plate(self, obj: dict, crop, now_ts: float):
        """Plat sering belum terbaca saat kendaraan masih bergerak: coba lagi beberapa kali setelah berhenti."""
        if not cfg.PLATE_OCR_ENABLED or obj["plate"] or obj["ocr_tries"] >= 5 or now_ts - obj["ocr_ts"] < 10.0:
            return
        obj["ocr_tries"] += 1
        obj["ocr_ts"] = now_ts
        plate = plate_ocr.extract_plate_from_image(crop)
        if plate:
            obj["plate"] = plate
            db.upsert_plate(plate, vehicle_type=obj["label"])
            if obj["uid"]:
                db.set_event_plate(obj["uid"], plate)

    def is_stream_online(self) -> bool:
        return self.online and (time.time() - self.last_frame_ts) < 15.0

    def is_person_active(self) -> bool:
        return (time.time() - self.last_person_ts) < 15.0

    def _is_in_time_window(self, start_hhmm: str, end_hhmm: str) -> bool:
        if not (start_hhmm and end_hhmm):
            return False
        now_hhmm = datetime.datetime.now().strftime("%H:%M")
        return (now_hhmm >= start_hhmm or now_hhmm <= end_hhmm) if start_hhmm > end_hhmm else (start_hhmm <= now_hhmm <= end_hhmm)

    def _is_night_hours(self) -> bool:
        return self._is_in_time_window(cfg.SUSPICIOUS_START, cfg.SUSPICIOUS_END)

    def _is_night_vision_window(self) -> bool:
        return self._is_in_time_window(cfg.NIGHT_START, cfg.NIGHT_END)

    def is_night_vision_active(self) -> bool:
        mode = cfg.NIGHT_VISION_MODE
        if mode == "off":
            return False
        if mode in ("enhance", "ir", "color"):
            return True
        return self._is_night_vision_window() or (self.frame_luma < 68.0)

    def _enhance_night_frame(self, frame):
        try:
            import cv2
            mode = cfg.NIGHT_VISION_MODE
            if mode == "off" or not self.night_active:
                return frame
            if self.frame_luma >= 95.0 and mode == "auto":
                return frame
            alpha = 1.45 if mode in ("ir", "enhance") else 1.35
            beta = 26 if self.frame_luma < 60.0 else 16
            out = cv2.convertScaleAbs(frame, alpha=alpha, beta=beta)
            if mode == "ir":
                gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
                return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            return out
        except Exception:
            return frame

    def _is_quiet_hours(self) -> bool:
        return self._is_in_time_window(cfg.QUIET_START, cfg.QUIET_END)

    def point_in_danger_zone(self, cx_norm: float, cy_norm: float) -> bool:
        roi = parse_roi(cfg.DANGER_ROI)
        if not roi:
            return False
        x1, y1, x2, y2 = roi
        return (x1 <= cx_norm <= x2) and (y1 <= cy_norm <= y2)

    def _save_clip_async(self, uid: str, post_sec: float = 4.0):
        def _run():
            self._stop.wait(post_sec)  # ikut rekam beberapa detik sesudah kejadian
            frames = []
            for _ in range(5):
                try:
                    frames = list(self._pre_frames)
                    break
                except RuntimeError:  # deque sedang ditulis thread detektor
                    continue
            if len(frames) < 2:
                return
            with self._clip_slots:
                self._write_clip(uid, frames)
        threading.Thread(target=_run, daemon=True, name=f"v10-clip-{uid[:8]}").start()

    def _write_clip(self, uid: str, frames: list[tuple[float, bytes]]):
        klip_dir = cfg.DATA_DIR / "klip"
        raw_p, out_p = klip_dir / f"{uid}_raw.mp4", klip_dir / f"{uid}.mp4"
        try:
            import cv2
            import numpy as np
            klip_dir.mkdir(parents=True, exist_ok=True)
            span = frames[-1][0] - frames[0][0]
            fps = max(1.0, min(30.0, (len(frames) - 1) / span)) if span > 0 else 10.0
            vw = None
            size = (0, 0)
            for _, enc in frames:
                fr = cv2.imdecode(np.frombuffer(enc, np.uint8), cv2.IMREAD_COLOR)
                if fr is None:
                    continue
                if vw is None:
                    size = (fr.shape[1], fr.shape[0])
                    vw = cv2.VideoWriter(str(raw_p), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
                    if not vw.isOpened():
                        return
                if (fr.shape[1], fr.shape[0]) == size:
                    vw.write(fr)
            if vw is None:
                return
            vw.release()
            ff = find_ffmpeg()
            if ff:
                tmp_p = klip_dir / f"{uid}_enc_raw.mp4"
                r = subprocess.run(
                    [ff, "-y", "-loglevel", "error", "-i", str(raw_p), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp_p)],
                    timeout=60, capture_output=True,
                )
                if r.returncode == 0 and tmp_p.is_file() and tmp_p.stat().st_size > 0:
                    tmp_p.replace(out_p)
                    raw_p.unlink(missing_ok=True)
                    return
                tmp_p.unlink(missing_ok=True)
            raw_p.replace(out_p)
        except Exception as e:
            self.last_error = f"Gagal menyimpan klip: {str(e)[:120]}"

    def handle_detection(
        self,
        label: str,
        category: str,
        jpg_bytes: bytes | None = None,
        crop_img=None,
        save_clip: bool = True,
        box_center_norm: tuple[float, float] | None = None,
        box_wh_norm: tuple[float, float] | None = None,
        nearby_items: list[str] | None = None,
        person_count: int = 1,
    ) -> dict:
        if cfg.PRIVACY_MODE:
            return {"skipped": "privacy_mode", "uid": "", "suspicious": False}

        uid = f"{datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}_{uuid.uuid4().hex[:6]}"
        reasons: list[str] = []
        suspicious = False
        now_ts = time.time()
        person_profile: dict = {}
        threat_score = 0

        if category == "person":
            self._note_person_seen(now_ts)
            in_danger = bool(box_center_norm and self.point_in_danger_zone(box_center_norm[0], box_center_norm[1]))
            loiter_hit = (now_ts - self._person_streak_start) >= cfg.LOITER_SECONDS
            if cfg.INSTANT_ALARM:
                suspicious = True
                reasons.append("Mode Siaga Aktif")
            if not cfg.SIAGA_MANUAL_ONLY:
                if self._is_night_hours():
                    suspicious = True
                    reasons.append("Jam Malam")
                if self.is_night_vision_active() and cfg.NIGHT_PERSON_ACTION == "siaga":
                    suspicious = True
                    reasons.append("Orang di Mode Penglihatan Malam (Auto-Siaga)")
            if in_danger:
                suspicious = True
                reasons.append("Masuk Zona Terlarang")
            if loiter_hit:
                suspicious = True
                reasons.append(f"Mondar-Mandir > {int(cfg.LOITER_SECONDS)} dtk")

            cx_n, cy_n = box_center_norm or (0.5, 0.5)
            w_n, h_n = box_wh_norm or (0.18, 0.48)
            motion = person_profiler.behavior_tracker.observe(cx_n, cy_n, w_n, h_n, now_ts=now_ts)
            person_profile = person_profiler.build_person_profile(
                crop_img,
                box_wh_norm=(w_n, h_n),
                motion=motion,
                nearby_items=nearby_items,
                person_count=person_count,
                is_night=self._is_night_hours() or self.is_night_vision_active(),
                in_danger_zone=in_danger,
                loiter_triggered=loiter_hit,
                instant_alarm=cfg.INSTANT_ALARM,
            )
            person_profile["ts"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            threat_score = int(person_profile.get("threat_score") or 0)
            if person_profile.get("identity_status") == "known" and person_profile.get("danger_verdict") != "KRITIS":
                suspicious = False
                reasons = [f"Keluarga dikenal ({person_profile.get('identity_name')})"]
            elif person_profile.get("danger_verdict") in ("BERBAHAYA", "KRITIS"):
                suspicious = True
                if person_profile.get("danger_reason") and person_profile["danger_reason"] not in reasons:
                    reasons.append(f"Profil Bahaya ({person_profile['danger_verdict']} {threat_score}/100): {person_profile['danger_reason']}")
            self.latest_person_profile = dict(person_profile)
            self.latest_person_profile_ts = now_ts

        plate = ""
        if category == "vehicle" and cfg.PLATE_OCR_ENABLED and crop_img is not None:
            plate = plate_ocr.extract_plate_from_image(crop_img, refine_with_deepseek=False)
            if plate:
                db.upsert_plate(plate, vehicle_type=label)

        photo_rel = ""
        if jpg_bytes:
            photo_dir = cfg.DATA_DIR / "foto"
            photo_dir.mkdir(parents=True, exist_ok=True)
            fp = photo_dir / f"{uid}.jpg"
            fp.write_bytes(jpg_bytes)
            photo_rel = f"foto/{uid}.jpg"

        clip_rel = ""
        if save_clip and len(self._pre_frames) >= 4:
            clip_rel = f"klip/{uid}.mp4"
            self._save_clip_async(uid)

        ev = db.insert_event(
            uid=uid,
            label=label,
            category=category,
            suspicious=suspicious,
            reasons=reasons,
            photo_path=photo_rel,
            clip_path=clip_rel,
            camera_id=cfg.CAMERA_ID,
            plate_number=plate,
            person_profile=person_profile,
            threat_score=threat_score,
        )
        # Picu sirine kontinu & lampu CCTV otomatis:
        # Mode Siaga Manual (v17.0): sirine otomatis aktif jika Mode Siaga ON (cfg.INSTANT_ALARM) atau ancaman KRITIS (senjata/bahaya tinggi)
        siaga_trigger = bool(cfg.INSTANT_ALARM or (person_profile.get("danger_verdict") == "KRITIS"))
        legacy_night_trigger = (not cfg.SIAGA_MANUAL_ONLY) and (self._is_night_hours() or self.is_night_vision_active())
        if suspicious and cfg.SIREN_AUTO_ENABLED and (siaga_trigger or legacy_night_trigger) and (
            category == "person" or "Masuk Zona Terlarang" in reasons
        ) and not (not cfg.SIAGA_MANUAL_ONLY and self.is_night_vision_active() and cfg.NIGHT_PERSON_ACTION == "normal" and not self._is_night_hours() and not cfg.INSTANT_ALARM and person_profile.get("danger_verdict") != "KRITIS"):
            try:
                from ..services import siren as siren_svc
                siren_svc.siren.trigger_alarm(
                    reason=f"{label}: {person_profile.get('activity') or ', '.join(reasons) or 'Tanda Bahaya'}",
                    by="auto_detector",
                    mode="auto",
                )
            except Exception:
                pass

        # Kirim notifikasi langsung (tidak pernah menunggu DeepSeek!); Hormati Jam Hening untuk non-mencurigakan
        quiet_skip = self._is_quiet_hours() and not suspicious
        want_notify = suspicious or category == "person" or (category == "motion" and cfg.MOTION_NOTIFY_ALL)
        if callable(self._notifier_fn) and not quiet_skip and want_notify:
            try:
                self._notifier_fn(ev, jpg_bytes)
            except Exception:
                pass
        # Masukkan ke antrean DeepSeek non-blocking
        db.enqueue_ai(uid, {
            "uid": uid,
            "ts": ev["ts"],
            "label": label,
            "category": category,
            "suspicious": suspicious,
            "reasons": reasons,
            "plate_number": plate,
            "camera_id": cfg.CAMERA_ID,
            "person_profile": person_profile,
        })
        return ev

    def analyze_live_frame(self, use_deepseek: bool = True) -> tuple[dict, bytes]:
        """Jalankan analisa profil orang on-demand pada frame live terbaru (untuk tombol App & /analisa Telegram)."""
        frame = self._last_frame
        jpg = self.latest_jpg or b""
        if frame is None:
            if self.latest_person_profile:
                return {"ok": True, "found": True, "cached": True, "profile": dict(self.latest_person_profile), "summary": ""}, jpg
            return {"ok": False, "found": False, "message": "Belum ada frame kamera live yang tersedia saat ini."}, jpg
        try:
            import cv2
            fh, fw = frame.shape[:2]
            if self._model is None:
                annotated = hud_overlay.draw_detection_hud(
                    self._enhance_night_frame(frame),
                    self.latest_detections if (time.time() - self.latest_detections_ts) < 4.0 else [],
                    fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                    siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                    enabled=cfg.HUD_OVERLAY_ENABLED,
                )
                ok_j, enc = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 78])
                if ok_j:
                    jpg = enc.tobytes()
                if self.latest_person_profile:
                    return {"ok": True, "found": True, "cached": True, "profile": dict(self.latest_person_profile), "summary": ""}, jpg
                return {"ok": True, "found": False, "message": "Model YOLO sedang memuat, belum ada orang terdeteksi."}, jpg
            results = self._predict(frame)
            person_boxes = []
            companion_items: list[str] = []
            det_objs: list[dict] = []
            for r in results:
                for box in (r.boxes or []):
                    cid = int(box.cls[0])
                    x1, y1, x2, y2 = [max(0, int(v)) for v in box.xyxy[0].tolist()]
                    if cid == 0:
                        person_boxes.append((x1, y1, x2, y2, (x2 - x1) * (y2 - y1)))
                    elif cid in person_profiler.COMPANION_COCO:
                        nm, icat = person_profiler.COMPANION_COCO[cid]
                        companion_items.append(nm)
                        det_objs.append({"box": (x1, y1, x2, y2), "label": nm, "category": icat, "title": nm, "is_weapon": icat == "weapon"})
                    elif cid in _COCO_MAP:
                        lbl_o, cat_o = _COCO_MAP[cid]
                        det_objs.append({"box": (x1, y1, x2, y2), "label": lbl_o, "category": cat_o, "title": lbl_o})
            if not person_boxes:
                self.latest_detections = det_objs
                self.latest_detections_ts = time.time()
                annotated = hud_overlay.draw_detection_hud(
                    self._enhance_night_frame(frame), det_objs,
                    fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                    siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                    enabled=cfg.HUD_OVERLAY_ENABLED,
                )
                ok_j, enc = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 78])
                if ok_j:
                    jpg = enc.tobytes()
                return {"ok": True, "found": False, "message": "Saat ini tidak ada orang terdeteksi di depan kamera (kondisi aman/kosong)."}, jpg
            person_boxes.sort(key=lambda b: b[4], reverse=True)
            x1, y1, x2, y2, _ = person_boxes[0]
            crop = frame[y1:y2, x1:x2]
            cx_n = ((x1 + x2) / 2.0) / max(1, fw)
            cy_n = ((y1 + y2) / 2.0) / max(1, fh)
            w_n = max(1, x2 - x1) / max(1, fw)
            h_n = max(1, y2 - y1) / max(1, fh)
            motion = person_profiler.behavior_tracker.observe(cx_n, cy_n, w_n, h_n)
            prof = person_profiler.build_person_profile(
                crop,
                box_wh_norm=(w_n, h_n),
                motion=motion,
                nearby_items=companion_items,
                person_count=len(person_boxes),
                is_night=self._is_night_hours() or self.is_night_vision_active(),
                in_danger_zone=self.point_in_danger_zone(cx_n, cy_n),
                instant_alarm=cfg.INSTANT_ALARM,
            )
            prof["ts"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            summary = ""
            provider = "Lokal CV"
            if use_deepseek:
                ai_res = deepseek_pool.summarize_event({
                    "ts": prof["ts"],
                    "label": "Orang",
                    "category": "person",
                    "suspicious": prof["danger_verdict"] in ("BERBAHAYA", "KRITIS"),
                    "reasons": prof.get("flags") or [],
                    "camera_id": cfg.CAMERA_ID,
                    "person_profile": prof,
                })
                if ai_res.get("person_profile"):
                    prof = ai_res["person_profile"]
                summary = ai_res.get("summary") or ""
                provider = ai_res.get("provider") or provider
            # Bangun kotak deteksi berlabel lengkap untuk foto analisa
            for idx_p, (px1, py1, px2, py2, _) in enumerate(person_boxes):
                if idx_p == 0:
                    t1 = f"ORANG: {prof.get('identity_label', 'Asing')} ({prof.get('threat_score', 0)}/100)"
                    t2 = f"{prof.get('upper_color', '')} | {prof.get('motion', '')}"
                    det_objs.insert(0, {
                        "box": (px1, py1, px2, py2), "label": "Orang", "category": "person",
                        "title": t1, "subtitle": t2, "verdict": prof.get("danger_verdict", "AMAN"),
                        "identity_status": prof.get("identity_status", "unconfigured"),
                    })
                else:
                    det_objs.append({"box": (px1, py1, px2, py2), "label": "Orang", "category": "person", "title": f"Orang #{idx_p + 1}"})
            self.latest_detections = det_objs
            self.latest_detections_ts = time.time()
            annotated = hud_overlay.draw_detection_hud(
                self._enhance_night_frame(frame), det_objs,
                fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                enabled=cfg.HUD_OVERLAY_ENABLED,
            )
            ok_j, enc = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok_j:
                jpg = enc.tobytes()
            self.latest_person_profile = dict(prof)
            self.latest_person_profile_ts = time.time()
            return {"ok": True, "found": True, "profile": prof, "summary": summary, "provider": provider}, jpg
        except Exception as e:
            return {"ok": False, "found": False, "message": f"Gagal menganalisa frame live: {e}"}, jpg

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-detector")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        try:
            os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
            os.environ.setdefault("OMP_NUM_THREADS", "2")
            os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
            import socket
            import urllib.parse
            import cv2
            from ..services import ptz as ptz_svc
            try:
                cv2.setLogLevel(0)
            except Exception:
                pass
        except Exception as e:
            self.last_error = f"Dependensi detektor lokal belum terpasang: {e}"
            return

        last_pre = 0.0
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|stimeout;5000000|rw_timeout;8000000"
        last_det = 0.0
        last_event_ts = 0.0
        prev_t = 0.0
        retry_delay = 1.2

        while not self._stop.is_set():
            self._ensure_model()
            src = self._source_fn()
            if not src:
                self.online = False
                self._stop.wait(2.5)
                continue
            u = urllib.parse.urlsplit(src)
            if u.hostname:
                try:
                    with socket.create_connection((u.hostname, u.port or 554), timeout=1.5):
                        pass
                except OSError:
                    self.online = False
                    self._stop.wait(retry_delay)
                    retry_delay = min(4.0, retry_delay + 0.6)
                    continue
                if u.hostname == "127.0.0.1":
                    stats = hub.stream_stats()
                    if (stats.get("producers") or 0) < 1 and not hub.upstream_reachable(timeout=1.2):
                        self.online = False
                        self._stop.wait(retry_delay)
                        retry_delay = min(4.0, retry_delay + 0.6)
                        continue
            cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
            if not cap.isOpened():
                cap.release()
                self.online = False
                self._stop.wait(retry_delay)
                retry_delay = min(4.0, retry_delay + 0.6)
                continue
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass

            retry_delay = 1.2
            self.online = True
            if self._model is not None:
                self.last_error = ""
            try:
                db.record_camera_health("online", camera_ip=u.hostname or "", fps=self.fps, message="Stream RTSP tersambung stabil")
            except Exception:
                pass
            stale_since = time.time()
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    if time.time() - stale_since > 3.0:
                        self.online = False
                        try:
                            db.record_camera_health("reconnecting", camera_ip=u.hostname or "", fps=0.0, message="Frame putus — menyambung ulang cepat")
                        except Exception:
                            pass
                        break
                    self._stop.wait(0.2)
                    continue
                stale_since = time.time()
                now = time.time()
                self.last_frame_ts = now
                self._last_frame = frame
                if now - last_pre >= 0.095:
                    last_pre = now
                    ok_pre, enc_pre = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ok_pre:
                        self._pre_frames.append((now, enc_pre.tobytes()))
                self._ensure_model()
                jpg_interval = 0.06 if self.mjpeg_clients > 0 else 0.50
                if now - self.latest_jpg_ts >= jpg_interval:
                    try:
                        gray_small = cv2.resize(frame, (64, 36))
                        self.frame_luma = round(float(gray_small.mean()), 1)
                    except Exception:
                        pass
                    self.night_active = self.is_night_vision_active()
                    disp_frame = self._enhance_night_frame(frame)
                    hud_dets = self.latest_detections if (now - self.latest_detections_ts) < 3.5 else []
                    disp_frame = hud_overlay.draw_detection_hud(
                        disp_frame,
                        hud_dets,
                        fps=self.fps,
                        danger_roi_str=cfg.DANGER_ROI,
                        siaga_on=cfg.INSTANT_ALARM,
                        night_on=self.night_active,
                        enabled=cfg.HUD_OVERLAY_ENABLED,
                    )
                    q_jpg = 72 if self.mjpeg_clients > 0 else 75
                    ok_live, enc_live = cv2.imencode(".jpg", disp_frame, [cv2.IMWRITE_JPEG_QUALITY, q_jpg])
                    if ok_live:
                        self.latest_jpg = enc_live.tobytes()
                        self.latest_jpg_ts = now
                if prev_t > 0 and 0.01 <= (now - prev_t) <= 1.0:
                    self.fps = round(0.85 * self.fps + 0.15 * (1.0 / (now - prev_t)), 1)
                prev_t = now

                if cfg.PRIVACY_MODE:
                    self._pre_frames.clear()  # jangan sampai klip berikutnya memuat gambar saat privasi aktif
                    continue
                if ptz_svc.is_moving():
                    # Kamera sendiri yang berputar: seluruh gambar berubah, bukan gerakan di halaman
                    self._motion_bg = None
                    self._static_objs.clear()
                has_motion, motion_pct, motion_boxes = self.detect_pixel_motion(frame)
                if has_motion:
                    self.last_motion_ts = now
                    self.last_motion_pct = motion_pct
                # Jika ada gerakan -> LANGSUNG jalankan deteksi di detik itu juga (abaikan jeda DETECT_INTERVAL!)
                if not has_motion and (now - last_det < cfg.DETECT_INTERVAL):
                    continue
                last_det = now
                event_gap = float(cfg.MOTION_COOLDOWN_SEC if has_motion else 8.0)
                try:
                    fh, fw = frame.shape[:2]
                    results = self._predict(frame)
                    person_boxes = []
                    other_hits = []
                    companion_items: list[str] = []
                    for r in results:
                        for box in (r.boxes or []):
                            cid = int(box.cls[0])
                            x1, y1, x2, y2 = [max(0, int(v)) for v in box.xyxy[0].tolist()]
                            if cid in person_profiler.COMPANION_COCO:
                                companion_items.append(person_profiler.COMPANION_COCO[cid][0])
                            if cid not in _COCO_MAP:
                                continue
                            lbl, cat = _COCO_MAP[cid]
                            if cat not in cfg.DETECT_CLASSES:
                                continue
                            if cat == "person":
                                person_boxes.append((x1, y1, x2, y2, (x2 - x1) * (y2 - y1)))
                            else:
                                other_hits.append((lbl, cat, x1, y1, x2, y2))

                    # Update pelacak gerak orang & kotak HUD di setiap frame deteksi
                    hud_boxes: list[dict] = []
                    for (lbl_o, cat_o, ox1, oy1, ox2, oy2) in other_hits:
                        hud_boxes.append({"box": (ox1, oy1, ox2, oy2), "label": lbl_o, "category": cat_o, "title": lbl_o})

                    if person_boxes:
                        self._note_person_seen(now)
                        person_boxes.sort(key=lambda b: b[4], reverse=True)
                        px1, py1, px2, py2, _ = person_boxes[0]
                        cx_n = ((px1 + px2) / 2.0) / max(1, fw)
                        cy_n = ((py1 + py2) / 2.0) / max(1, fh)
                        w_n = max(1, px2 - px1) / max(1, fw)
                        h_n = max(1, py2 - py1) / max(1, fh)
                        motion = person_profiler.behavior_tracker.observe(cx_n, cy_n, w_n, h_n, now_ts=now)
                        live_p = person_profiler.build_person_profile(
                            frame[py1:py2, px1:px2],
                            box_wh_norm=(w_n, h_n),
                            motion=motion,
                            nearby_items=companion_items,
                            person_count=len(person_boxes),
                            is_night=self._is_night_hours() or self.is_night_vision_active(),
                            in_danger_zone=self.point_in_danger_zone(cx_n, cy_n),
                            loiter_triggered=(now - self._person_streak_start) >= cfg.LOITER_SECONDS,
                            instant_alarm=cfg.INSTANT_ALARM,
                        )
                        live_p["ts"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        self.latest_person_profile = live_p
                        self.latest_person_profile_ts = now
                        for idx_p, (bx1, by1, bx2, by2, _) in enumerate(person_boxes):
                            if idx_p == 0:
                                hud_boxes.insert(0, {
                                    "box": (bx1, by1, bx2, by2), "label": "Orang", "category": "person",
                                    "title": f"{live_p.get('identity_label', 'ORANG')} ({live_p.get('threat_score', 0)}/100)",
                                    "subtitle": f"Baju {live_p.get('upper_color', '-')} | {live_p.get('motion', '-')}",
                                    "verdict": live_p.get("danger_verdict", "AMAN"),
                                    "identity_status": live_p.get("identity_status", "unconfigured"),
                                    "suspicious": live_p.get("danger_verdict") in ("BERBAHAYA", "KRITIS"),
                                })
                            else:
                                hud_boxes.append({"box": (bx1, by1, bx2, by2), "label": "Orang", "category": "person", "title": f"Orang #{idx_p + 1}"})
                        self.latest_detections = hud_boxes
                        self.latest_detections_ts = now

                        if now - last_event_ts >= event_gap:
                            last_event_ts = now
                            ann_ev = hud_overlay.draw_detection_hud(
                                self._enhance_night_frame(frame), hud_boxes,
                                fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                                siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                                enabled=cfg.HUD_OVERLAY_ENABLED,
                            )
                            ok_jpg, enc = cv2.imencode(".jpg", ann_ev, [cv2.IMWRITE_JPEG_QUALITY, 78])
                            self.handle_detection(
                                "Orang", "person", enc.tobytes() if ok_jpg else None,
                                crop_img=frame[py1:py2, px1:px2],
                                box_center_norm=(cx_n, cy_n),
                                box_wh_norm=(w_n, h_n),
                                nearby_items=companion_items,
                                person_count=len(person_boxes),
                            )
                    else:
                        if has_motion and motion_boxes:
                            for (mx1, my1, mx2, my2) in motion_boxes[:3]:
                                hud_boxes.append({
                                    "box": (mx1, my1, mx2, my2),
                                    "label": "Gerakan",
                                    "category": "motion",
                                    "title": f"GERAKAN ({motion_pct:.1f}%)",
                                    "verdict": "WASPADA" if cfg.INSTANT_ALARM else "AMAN",
                                })
                        self.latest_detections = hud_boxes
                        self.latest_detections_ts = now
                        fresh = None
                        for hit in other_hits:
                            obj, is_static = self._track_static(hit[0], hit[2:], now)
                            if is_static and obj["uid"]:
                                if hit[1] == "vehicle":
                                    self._retry_plate(obj, frame[hit[3]:hit[5], hit[2]:hit[4]], now)
                            elif fresh is None:
                                fresh = (hit, obj)
                        if fresh and (now - last_event_ts >= event_gap):
                            last_event_ts = now
                            (lbl, cat, x1, y1, x2, y2), obj = fresh
                            ann_ev = hud_overlay.draw_detection_hud(
                                self._enhance_night_frame(frame), hud_boxes,
                                fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                                siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                                enabled=cfg.HUD_OVERLAY_ENABLED,
                            )
                            ok_jpg, enc = cv2.imencode(".jpg", ann_ev, [cv2.IMWRITE_JPEG_QUALITY, 78])
                            cx_n = ((x1 + x2) / 2.0) / max(1, fw)
                            cy_n = ((y1 + y2) / 2.0) / max(1, fh)
                            crop = frame[y1:y2, x1:x2] if cat == "vehicle" else None
                            ev_o = self.handle_detection(
                                lbl, cat, enc.tobytes() if ok_jpg else None,
                                crop_img=crop, box_center_norm=(cx_n, cy_n),
                            )
                            obj["uid"], obj["plate"] = ev_o.get("uid") or "-", ev_o.get("plate_number") or ""
                        elif has_motion and motion_boxes and (now - last_event_ts >= event_gap):
                            last_event_ts = now
                            mx1, my1, mx2, my2 = motion_boxes[0]
                            cx_n = ((mx1 + mx2) / 2.0) / max(1, fw)
                            cy_n = ((my1 + my2) / 2.0) / max(1, fh)
                            ann_ev = hud_overlay.draw_detection_hud(
                                self._enhance_night_frame(frame), hud_boxes,
                                fps=self.fps, danger_roi_str=cfg.DANGER_ROI,
                                siaga_on=cfg.INSTANT_ALARM, night_on=self.night_active,
                                enabled=cfg.HUD_OVERLAY_ENABLED,
                            )
                            ok_jpg, enc = cv2.imencode(".jpg", ann_ev, [cv2.IMWRITE_JPEG_QUALITY, 78])
                            self.handle_detection(
                                f"Gerakan ({motion_pct:.1f}%)", "motion", enc.tobytes() if ok_jpg else None,
                                box_center_norm=(cx_n, cy_n),
                            )
                except Exception as e:
                    self.last_error = str(e)
            cap.release()
            self._stop.wait(2.5)


detector = DetectorEngine()
