"""Deteksi multi-objek (orang, hewan, kendaraan), warna pakaian/kendaraan, aturan mencurigakan,
simpan foto/klip lokal, sinkronisasi ke SQLite + Supabase, analisis Gemini Vision, dan Telegram."""
import os
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000|rw_timeout;12000000")
import collections
import json
import queue
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
import cv2
import ai_client
import ai_vision as ai
import automation
import cam_healer
import cam_net
import cameras_cfg
import config as C
import face_db
import gdrive_backup
import integrations
import r2_backup
import supa
import tg_bot
from ultralytics import YOLO

C.need_rtsp()
DATA = C.DATA
FONT = cv2.FONT_HERSHEY_SIMPLEX
_lock = threading.Lock()
_yolo_lock = threading.Lock()
_conv_q: queue.Queue = queue.Queue()
_sync_q: queue.Queue = queue.Queue()
_ai_q: queue.Queue = queue.Queue()
_plate_q: queue.Queue = queue.Queue()
S = {
    "small": None, "full": None, "person_time": 0.0, "person_uid": "", "person_sus": False,
    "recording": False, "last_frame": time.time(), "connecting": True, "active_url": "",
}


def fit_size(w: int, h: int, max_w: int = 1280, max_h: int = 720) -> tuple[int, int]:
    scale = min(1.0, max_w / max(1, w), max_h / max(1, h))
    return max(2, int(w * scale) & ~1), max(2, int(h * scale) & ~1)


def save_thumb(img, kind, stem):
    th = max(2, int(img.shape[0] * 480 / max(1, img.shape[1])))
    cv2.imwrite(str(DATA / "thumb" / f"{kind[0]}_{stem}.jpg"), cv2.resize(img, (480, th)),
                [cv2.IMWRITE_JPEG_QUALITY, 75])


def write_status(stream_ok, fps):
    try:
        with _lock:
            rec = S["recording"]
            lp = S["person_time"]
        C.atomic_write(DATA / "status.json", json.dumps({
            "ts": time.time(), "stream": stream_ok, "fps": round(fps, 1),
            "recording": rec, "last_person": lp}).encode())
    except OSError:
        pass


def push_heartbeat(stream_ok: bool, fps: float):
    try:
        now = time.time()
        du = shutil.disk_usage(DATA)
        rec_24h = False
        try:
            rs = json.loads((DATA / "rec_status.json").read_text(encoding="utf-8"))
            rec_24h = (now - rs.get("ts", 0) < 25) and bool(rs.get("recording"))
        except Exception:
            pass
        supa.upsert_camera_heartbeat(
            stream_ok, rec_24h, True, fps, round(du.free / 1e9, 1), round(du.total / 1e9, 1)
        )
    except Exception:
        pass


def annotate(full, detections: list[dict]):
    img = full.copy()
    th = max(2, img.shape[1] // 500)
    scale = max(0.5, img.shape[1] / 1280)
    for d in detections:
        x1, y1, x2, y2 = d["box"]
        if d["suspicious"]:
            color = (0, 0, 255)
        elif d.get("face_whitelisted"):
            color = (240, 200, 40)
        elif d["category"] == "person":
            color = (0, 210, 70)
        elif d["category"] == "vehicle":
            color = (0, 165, 255)
        else:
            color = (220, 200, 0)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, th)
        if d["suspicious"]:
            tag = "MENCURIGAKAN"
        elif d.get("face_whitelisted") and d.get("face_name"):
            tag = f"Keluarga: {d['face_name']}"
        else:
            tag = d["label"]
        if d["color"]:
            tag += f" ({d['color']})"
        if d["height_cm"]:
            tag += f" ~{d['height_cm']}cm"
        ty = max(24, y1 - 8)
        cv2.putText(img, tag, (x1, ty), FONT, 0.7 * scale, (0, 0, 0), th + 2)
        cv2.putText(img, tag, (x1, ty), FONT, 0.7 * scale, color, th)

    label = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    cv2.putText(img, label, (20, int(50 * scale)), FONT, 1.15 * scale, (0, 0, 0), th + 3)
    cv2.putText(img, label, (20, int(50 * scale)), FONT, 1.15 * scale, (255, 255, 255), th)
    return img


def notify_all_channels(img, title: str, message: str, event_payload: dict, suspicious: bool = False):
    try:
        jpg_b = b""
        if img is not None:
            w = min(1280, img.shape[1])
            h = max(2, int(img.shape[0] * w / max(1, img.shape[1])))
            resized = img if w == img.shape[1] else cv2.resize(img, (w, h))
            ok, jpg = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                jpg_b = jpg.tobytes()
        integrations.dispatch_alert(title, message, event_payload, suspicious=suspicious, jpg_bytes=jpg_b)
    except Exception as e:
        print("[detektor] notifikasi gagal:", e, flush=True)


def to_h264(src, thumb_path=None, clip_uid="", is_sus: bool = False):
    if not src or not src.exists():
        return
    tmp = src.with_name(src.stem + "_conv.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-movflags", "+faststart", str(tmp)]
    try:
        r = (subprocess.run(cmd, creationflags=0x00004000, stderr=subprocess.PIPE, text=True)
             if os.name == "nt"
             else subprocess.run(["nice", "-n", "19"] + cmd, stderr=subprocess.PIPE, text=True))
    except Exception as e:
        print("[detektor] konversi klip gagal:", e, flush=True)
        return
    if r.returncode == 0 and tmp.is_file():
        src.unlink(missing_ok=True)
        dst = src.with_name(src.stem.replace("_raw", "") + ".mp4")
        tmp.replace(dst)
        if clip_uid:
            _sync_q.put(("clip", clip_uid, dst.name, bool(is_sus)))
    else:
        tmp.unlink(missing_ok=True)
        if thumb_path is not None:
            thumb_path.unlink(missing_ok=True)
        print("[detektor] ffmpeg gagal konversi klip:", (r.stderr or "").strip(), flush=True)


def convert_worker():
    while True:
        item = _conv_q.get()
        src, thumb_path, clip_uid = item[:3]
        is_sus = bool(item[3]) if len(item) > 3 else False
        try:
            to_h264(src, thumb_path, clip_uid, is_sus=is_sus)
        finally:
            _conv_q.task_done()


def sync_worker():
    while True:
        job = _sync_q.get()
        try:
            kind = job[0]
            if kind == "event":
                ev_kw = job[1]
                supa.record_event(**ev_kw)
                if ev_kw.get("local_photo"):
                    pfile = DATA / "foto" / ev_kw["local_photo"]
                    if r2_backup.is_configured() and (C.R2_BACKUP_MODE == "all_clips" or ev_kw.get("suspicious")):
                        r2_backup.backup_file(pfile, f"photos/{ev_kw['local_photo']}", "image/jpeg")
                    if gdrive_backup.is_configured() and (C.GDRIVE_BACKUP_MODE in ("all_clips", "all_with_24h") or ev_kw.get("suspicious")):
                        gdrive_backup.backup_file(pfile, "photos", "image/jpeg")
            elif kind == "clip":
                uid, clip_name = job[1], job[2]
                is_sus = bool(job[3]) if len(job) > 3 else False
                supa.update_event_clip(uid, clip_name, upload_clip=True)
                cfile = DATA / "klip" / clip_name
                if r2_backup.is_configured() and (C.R2_BACKUP_MODE == "all_clips" or is_sus):
                    r2_backup.backup_file(cfile, f"clips/{clip_name}", "video/mp4")
                if gdrive_backup.is_configured() and (C.GDRIVE_BACKUP_MODE in ("all_clips", "all_with_24h") or is_sus):
                    gdrive_backup.backup_file(cfile, "clips", "video/mp4")
            elif kind == "ai":
                _, uid, summary, age_range = job
                supa.update_event_ai(uid, summary, age_range)
            elif kind == "live":
                supa.upload_bytes(job[1], "live/latest.jpg", "image/jpeg")
        except Exception as e:
            print("[detektor] sync worker error:", e, flush=True)
        finally:
            _sync_q.task_done()


def ai_worker():
    while True:
        uid, jpg_bytes, context_note = _ai_q.get()
        try:
            res = ai.analyze_event_photo(jpg_bytes, context_note)
            if res:
                parts = [res.get("summary", "").strip()]
                if res.get("clothing_desc") and res["clothing_desc"] != "-":
                    parts.append(f"Pakaian: {res['clothing_desc']}")
                if res.get("vehicle_desc") and res["vehicle_desc"] != "-":
                    parts.append(f"Kendaraan: {res['vehicle_desc']}")
                if res.get("plate_number") and res["plate_number"] != "-":
                    parts.append(f"Plat: {res['plate_number']}")
                summary = " · ".join(p for p in parts if p)
                age_range = res.get("age_range", "")
                _sync_q.put(("ai", uid, summary, age_range))
        except Exception as e:
            print("[detektor] ai worker error:", e, flush=True)
        finally:
            _ai_q.task_done()


def plate_worker():
    """Worker khusus membaca Plat Nomor + Merek/Model Mobil & Motor dan menyimpan ke database ranking."""
    while True:
        uid, crop_jpg, photo_name, cam_id, det_iso, base_label = _plate_q.get()
        try:
            res = ai_client.analyze_vehicle_plate(crop_jpg, f"Kendaraan terdeteksi ({base_label})")
            if not res or not res.get("has_vehicle"):
                continue
            plate = res.get("plate_number", "")
            vtype = res.get("vehicle_type") or base_label
            brand = res.get("vehicle_brand", "")
            model = res.get("vehicle_model", "")
            color = res.get("vehicle_color", "")
            notes = res.get("notes", "")
            model_str = " ".join(x for x in (brand, model) if x).strip()
            tags = []
            if plate:
                tags.append(f"Plat: {plate}")
            if model_str:
                tags.append(f"{vtype} {model_str}")
            desc_parts = [p for p in (vtype, model_str, color) if p]
            vnote = " ".join(desc_parts)
            if plate:
                vnote = f"[{plate}] {vnote}" if vnote else f"[{plate}]"
            if notes:
                vnote = f"{vnote} ({notes})"

            mark_sus = False
            extra_reason = ""
            if plate:
                photo_remote = ""
                if photo_name:
                    pfile = DATA / "foto" / photo_name
                    if pfile.is_file() and C.has_supabase():
                        photo_remote = supa.upload_media(pfile, f"photos/{photo_name}", "image/jpeg")
                rec = supa.record_plate_sighting(
                    plate_number=plate,
                    vehicle_type=vtype,
                    vehicle_brand=brand,
                    vehicle_model=model,
                    vehicle_color=color,
                    detected_at=det_iso,
                    photo_path=photo_remote,
                    local_photo=photo_name,
                    camera_id=cam_id,
                    notes=notes,
                )
                if rec:
                    cnt = rec.get("visit_count", 1)
                    owner = rec.get("owner_label", "")
                    if owner:
                        tags.append(f"Pemilik: {owner}")
                    print(f"[plat] {plate} ({vnote}) · kunjungan #{cnt} · status={rec.get('status')}", flush=True)
                    if rec.get("status") == "watchlist":
                        mark_sus = True
                        extra_reason = f"Plat Watchlist: {plate}"
                        pfile = DATA / "foto" / photo_name if photo_name else None
                        ev_w = {
                            "event": "watchlist_plate", "uid": uid, "camera_id": cam_id,
                            "plate_number": plate, "vehicle": vnote, "owner_label": owner,
                            "visit_count": cnt, "category": "vehicle", "label": vtype, "suspicious": True,
                        }
                        integrations.dispatch_alert(
                            f"🚨 PLAT WATCHLIST: {plate}",
                            f"Kendaraan: {vnote}\nLabel: {owner or 'Dipantau'}\nKunjungan ke-{cnt}",
                            ev_w, suspicious=True,
                            jpg_bytes=pfile.read_bytes() if (pfile and pfile.is_file()) else crop_jpg,
                        )
                        automation.evaluate_event(ev_w, photo_path=pfile)
            if tags or vnote:
                supa.append_event_vehicle_info(uid, tags, vnote, mark_suspicious=mark_sus, extra_reason=extra_reason)
        except Exception as e:
            print("[plat] plate worker error:", e, flush=True)
        finally:
            _plate_q.task_done()


def detect_loop(model):
    prev = None
    last_snap = {"person": 0.0, "animal": 0.0, "vehicle": 0.0}
    last_notify = 0.0
    last_gemini = 0.0
    last_plate = 0.0
    last_env_mtime = 0.0
    last_cloud_cfg = 0.0
    person_streak_start = 0.0
    last_person_seen = 0.0

    while True:
        time.sleep(C.DETECT_INTERVAL)
        now_loop = time.time()
        try:
            mt = C.ENV_PATH.stat().st_mtime if C.ENV_PATH.is_file() else 0.0
            if mt > last_env_mtime:
                last_env_mtime = mt
                C.reload_settings()
        except OSError:
            pass
        if now_loop - last_cloud_cfg > 20.0:
            last_cloud_cfg = now_loop
            if supa.pull_cloud_settings():
                try:
                    last_env_mtime = C.ENV_PATH.stat().st_mtime if C.ENV_PATH.is_file() else last_env_mtime
                except OSError:
                    pass

        with _lock:
            small, full, recording = S["small"], S["full"], S["recording"]
        if small is None:
            continue

        H, W = small.shape[:2]
        x1, y1 = int(C.ROI[0] * W), int(C.ROI[1] * H)
        x2, y2 = int(C.ROI[2] * W), int(C.ROI[3] * H)
        roi = small[y1:y2, x1:x2]
        if roi.size == 0:
            continue

        rh, rw = roi.shape[:2]
        mw = min(320, max(32, rw))
        mh = max(32, int(mw * rh / max(1, rw)))
        g = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(roi, (mw, mh)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        moved = False
        if prev is not None and prev.shape == g.shape:
            _, th = cv2.threshold(cv2.absdiff(prev, g), 25, 255, cv2.THRESH_BINARY)
            roi_frac = (rw * rh) / max(1, W * H)
            motion_thresh = max(15, int(C.MOTION_PIXELS * roi_frac))
            moved = cv2.countNonZero(th) > motion_thresh
        prev = g
        if not (moved or recording):
            continue

        cls_ids, cls_lookup = ai.active_classes(C.DETECT_CLASSES)
        with _yolo_lock:
            res = model(roi, classes=cls_ids, conf=C.CONF, imgsz=C.YOLO_IMGSZ, verbose=False)[0]
        now = time.time()
        if len(res.boxes) == 0:
            if now - last_person_seen > 5.0:
                person_streak_start = 0.0
            continue

        src_full = full if full is not None else small
        FH, FW = src_full.shape[:2]
        sx, sy = FW / max(1, W), FH / max(1, H)
        night_mode = ai.is_night_ir(src_full)
        dt_now = datetime.now()
        face_check = bool(C.FACE_WHITELIST_ENABLED and face_db.has_members())

        dets = []
        has_person = False
        for b in res.boxes:
            cid = int(b.cls[0])
            cat, lbl = cls_lookup.get(cid, ("person", "Orang"))
            conf_v = float(b.conf[0])
            bx1, by1, bx2, by2 = b.xyxy[0].tolist()
            fx1, fy1 = int((bx1 + x1) * sx), int((by1 + y1) * sy)
            fx2, fy2 = int((bx2 + x1) * sx), int((by2 + y1) * sy)
            face_name = ""
            face_whitelisted = False
            if cat == "person":
                has_person = True
                if face_check:
                    crop = src_full[max(0, fy1):min(FH, fy2), max(0, fx1):min(FW, fx2)]
                    fr = face_db.recognize_in_person_crop(crop)
                    if fr["matched"]:
                        face_name = fr["name"]
                        face_whitelisted = bool(fr["whitelist"])
                    elif fr["face_found"]:
                        face_name = "Orang Tidak Dikenal"
            dets.append({
                "category": cat, "label": lbl, "conf": conf_v,
                "box": (fx1, fy1, fx2, fy2),
                "norm": (fx1 / max(1, FW), fy1 / max(1, FH), fx2 / max(1, FW), fy2 / max(1, FH)),
                "color": ai.detect_color_label(src_full, (fx1, fy1, fx2, fy2), cat, lbl, night_mode),
                "suspicious": False, "reasons": [],
                "face_name": face_name,
                "face_whitelisted": face_whitelisted,
                "height_cm": ai.estimate_height_cm(
                    (fx1 / max(1, FW), fy1 / max(1, FH), fx2 / max(1, FW), fy2 / max(1, FH)),
                    C.HEIGHT_REF,
                ) if cat == "person" else None,
            })

        if has_person:
            if person_streak_start == 0.0 or (now - last_person_seen > 5.0):
                person_streak_start = now
            last_person_seen = now
            streak = now - person_streak_start
            in_night = ai.in_night_window(dt_now, C.SUSPICIOUS_START, C.SUSPICIOUS_END)
            for d in dets:
                if d["category"] != "person":
                    continue
                reasons = []
                if C.INSTANT_ALARM:
                    reasons.append("Mode Siaga Penuh")
                if not d.get("face_whitelisted"):
                    if in_night:
                        reasons.append("Jam Rawan")
                    if streak >= C.LOITER_SECONDS:
                        reasons.append(f"Berlama-lama ({int(streak)}d)")
                    if ai.in_danger_roi(d["norm"], C.DANGER_ROI):
                        reasons.append("Zona Terlarang")
                if reasons:
                    d["suspicious"] = True
                    d["reasons"] = reasons
        elif now - last_person_seen > 5.0:
            person_streak_start = 0.0

        any_suspicious = any(d["suspicious"] for d in dets)
        # Pilih objek utama untuk dicatat (prioritas: mencurigakan > orang > kendaraan > hewan)
        prio = {"person": 2, "vehicle": 1, "animal": 0}
        primary = max(dets, key=lambda d: (1 if d["suspicious"] else 0, prio.get(d["category"], 0), d["conf"]))
        pcat = primary["category"]
        cd = 5.0 if any_suspicious else (C.SNAP_COOLDOWN if pcat == "person" else max(10.0, C.SNAP_COOLDOWN * 2))

        if now - last_snap.get(pcat, 0.0) > cd:
            last_snap[pcat] = now
            stamp = dt_now.strftime("%Y-%m-%d_%H-%M-%S")
            uid = f"{stamp}_{uuid.uuid4().hex[:6]}"
            photo_name = f"{stamp}.jpg"
            img = annotate(src_full, dets)
            photo_file = DATA / "foto" / photo_name
            cv2.imwrite(str(photo_file), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            save_thumb(img, "foto", stamp)

            colors = list(dict.fromkeys(d["color"] for d in dets if d["color"]))
            for d in dets:
                if d.get("face_whitelisted") and d.get("face_name"):
                    tag_f = f"Keluarga: {d['face_name']}"
                    if tag_f not in colors:
                        colors.insert(0, tag_f)
            reasons = list(dict.fromkeys(r for d in dets for r in d["reasons"]))
            upload_photo = (pcat == "person") or any_suspicious
            _sync_q.put(("event", {
                "local_uid": uid,
                "camera_id": C.CAMERA_ID,
                "detected_at": dt_now.astimezone().isoformat(),
                "category": pcat,
                "label": primary["label"],
                "confidence": primary["conf"],
                "colors": colors,
                "suspicious": any_suspicious,
                "reasons": reasons,
                "est_height_cm": primary["height_cm"],
                "local_photo": photo_name,
                "upload_photo": upload_photo,
            }))
            print(f"[detektor] deteksi [{primary['label']}]{' MENCURIGAKAN' if any_suspicious else ''}: {stamp}", flush=True)

            if has_person or any_suspicious:
                with _lock:
                    S["person_time"] = now
                    S["person_uid"] = uid
                    S["person_sus"] = any_suspicious

            ev_payload = {
                "event": "detection",
                "uid": uid,
                "camera_id": C.CAMERA_ID,
                "detected_at": dt_now.astimezone().isoformat(),
                "category": pcat,
                "label": primary["label"],
                "confidence": round(float(primary["conf"]), 3),
                "suspicious": any_suspicious,
                "reasons": reasons,
                "colors": colors,
                "est_height_cm": primary["height_cm"],
                "face_name": primary.get("face_name", ""),
                "face_whitelisted": bool(primary.get("face_whitelisted")),
            }
            threading.Thread(
                target=automation.evaluate_event,
                args=(ev_payload, photo_file),
                daemon=True,
            ).start()

            if C.has_ai_vision() and (any_suspicious or (has_person and now - last_gemini > C.GEMINI_COOLDOWN)):
                if not any_suspicious or (now - last_gemini > 15.0):
                    last_gemini = now
                    gw = min(1024, src_full.shape[1])
                    gh = max(2, int(src_full.shape[0] * gw / max(1, src_full.shape[1])))
                    gimg = src_full if gw == src_full.shape[1] else cv2.resize(src_full, (gw, gh))
                    ok_g, gjpg = cv2.imencode(".jpg", gimg, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok_g:
                        ctx = f"{primary['label']}, warna={colors}, alasan={reasons}"
                        _ai_q.put((uid, gjpg.tobytes(), ctx))

            veh_dets = [d for d in dets if d["category"] == "vehicle"]
            if veh_dets and C.PLATE_AI_ENABLED and C.has_ai_vision() and (now - last_plate > C.PLATE_COOLDOWN):
                last_plate = now
                best_v = max(veh_dets, key=lambda d: (d["box"][2] - d["box"][0]) * (d["box"][3] - d["box"][1]))
                vx1, vy1, vx2, vy2 = best_v["box"]
                pw = int((vx2 - vx1) * 0.18)
                ph = int((vy2 - vy1) * 0.18)
                cx1, cy1 = max(0, vx1 - pw), max(0, vy1 - ph)
                cx2, cy2 = min(FW, vx2 + pw), min(FH, vy2 + ph)
                vcrop = src_full[cy1:cy2, cx1:cx2]
                if vcrop.size == 0 or vcrop.shape[1] < 80 or vcrop.shape[0] < 60:
                    vcrop = src_full
                if vcrop.shape[1] > 1024:
                    nh = max(2, int(vcrop.shape[0] * 1024 / vcrop.shape[1]))
                    vcrop = cv2.resize(vcrop, (1024, nh))
                ok_v, vjpg = cv2.imencode(".jpg", vcrop, [cv2.IMWRITE_JPEG_QUALITY, 88])
                if ok_v:
                    _plate_q.put((uid, vjpg.tobytes(), photo_name, C.CAMERA_ID, dt_now.astimezone().isoformat(), best_v["label"]))

            if (has_person or any_suspicious) and (now - last_notify > C.NOTIFY_COOLDOWN or any_suspicious):
                if not (primary.get("face_whitelisted") and not any_suspicious):
                    last_notify = now
                    title = f"{'🚨 MENCURIGAKAN' if any_suspicious else '📌 ' + primary['label']} Terdeteksi"
                    msg_lines = [f"Waktu: {stamp}"]
                    if primary.get("face_name"):
                        msg_lines.append(f"Wajah: {primary['face_name']}")
                    if colors:
                        msg_lines.append(f"Ciri: {', '.join(colors)}")
                    if reasons:
                        msg_lines.append(f"Alasan: {', '.join(reasons)}")
                    threading.Thread(
                        target=notify_all_channels,
                        args=(img, title, "\n".join(msg_lines), ev_payload, any_suspicious),
                        daemon=True,
                    ).start()
        elif has_person or any_suspicious:
            with _lock:
                S["person_time"] = now


def watchdog():
    while True:
        time.sleep(15)
        with _lock:
            lf = S["last_frame"]
            connecting = S["connecting"]
        if not connecting and time.time() - lf > 90:
            print("[detektor] Aliran frame macet >90 detik, memulai ulang detektor...", flush=True)
            os._exit(1)


def _make_capture(url: str, transport: str):
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = f"rtsp_transport;{transport}|stimeout;8000000|rw_timeout;12000000"
    open_prop = getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", None)
    read_prop = getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC", None)
    params = []
    if open_prop is not None:
        params.extend([open_prop, 8000])
    if read_prop is not None:
        params.extend([read_prop, 12000])
    if params:
        try:
            return cv2.VideoCapture(url, cv2.CAP_FFMPEG, params)
        except TypeError:
            pass
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    if open_prop is not None:
        cap.set(open_prop, 8000)
    if read_prop is not None:
        cap.set(read_prop, 12000)
    return cap


def open_cap():
    fail_streak = 0
    last_log_msg = ""
    last_log_ts = 0.0
    with _lock:
        S["connecting"] = True

    while True:
        C.reload_settings()
        url = C.DETECT_RTSP or C.RTSP
        info = cam_net.parse_rtsp(url)
        if not info["valid"]:
            write_status(False, 0)
            push_heartbeat(False, 0.0)
            time.sleep(8)
            continue

        # Cek TCP cepat agar tidak menunggu 30 detik timeout OpenCV jika kamera offline
        if not cam_net.tcp_reachable(info["host"], info["port"], timeout=2.5):
            fail_streak += 1
            msg = f"Kamera {info['host']}:{info['port']} tidak merespons (menunggu kamera online)"
            write_status(False, 0)
            push_heartbeat(False, 0.0)
            cam_net.write_diag("detector", False, msg, url)
            now = time.time()
            if msg != last_log_msg or now - last_log_ts >= 30:
                print(f"[detektor] {msg}", flush=True)
                last_log_msg, last_log_ts = msg, now
            if fail_streak >= 2:
                healed = cam_net.auto_heal_camera_ip(url)
                if healed:
                    fail_streak = 0
                    continue
            with _lock:
                S["last_frame"] = time.time()
            time.sleep(min(18, 5 + fail_streak * 3))
            continue

        if C.RTSP_TRANSPORT in ("tcp", "udp"):
            transport = C.RTSP_TRANSPORT
        else:
            transport = "udp" if (fail_streak >= 2 and fail_streak % 2 == 0) else "tcp"

        # Jika stream utama menolak koneksi kedua saat recorder aktif, coba sub-stream EZVIZ
        cand_url = url
        if fail_streak >= 3 and fail_streak % 3 == 0 and info["path"] in ("/h264_stream", "/h264/ch1/main/av_stream"):
            cand_url = cam_net.build_rtsp_url(url, new_path="/h264/ch1/sub/av_stream")

        cap = _make_capture(cand_url, transport)
        if cap.isOpened():
            with _lock:
                S["connecting"] = False
                S["active_url"] = url
                S["last_frame"] = time.time()
            cam_net.write_diag("detector", True, f"Kamera terhubung ({info['host']} via {transport.upper()})", cand_url)
            return cap

        cap.release()
        fail_streak += 1
        msg = f"Gagal membuka stream {info['host']}:{info['port']} via {transport.upper()}"
        cam_net.write_diag("detector", False, msg, cand_url)
        print(f"[detektor] {msg}, coba lagi...", flush=True)
        write_status(False, 0)
        push_heartbeat(False, 0.0)
        with _lock:
            S["last_frame"] = time.time()
        time.sleep(min(15, 5 + fail_streak * 2))


def _current_full_frame():
    with _lock:
        f = S["full"]
        return f.copy() if f is not None else None


def _extra_camera_worker(cam_id: str, cam_name: str, rtsp_url: str, model, stop_ev: threading.Event):
    """Worker ringan untuk kamera tambahan (maks 3): tulis live_{id}.jpg + deteksi YOLO + otomasi."""
    info = cam_net.parse_rtsp(rtsp_url)
    live_path = cameras_cfg.live_jpg_path(cam_id)
    prev_g = None
    last_snap = 0.0
    last_notify = 0.0
    fail_streak = 0

    while not stop_ev.is_set():
        if not info["valid"] or not cam_net.tcp_reachable(info["host"], info["port"], timeout=2.5):
            fail_streak += 1
            stop_ev.wait(min(20, 6 + fail_streak * 2))
            continue

        cap = _make_capture(rtsp_url, "tcp" if C.RTSP_TRANSPORT != "udp" else "udp")
        if not cap.isOpened():
            cap.release()
            fail_streak += 1
            stop_ev.wait(min(18, 6 + fail_streak * 2))
            continue

        fail_streak = 0
        print(f"[detektor:{cam_id}] Kamera tambahan '{cam_name}' terhubung ({info['host']})", flush=True)
        last_live_t = 0.0
        last_det_t = 0.0
        while not stop_ev.is_set():
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            now = time.time()
            if now - last_live_t >= 0.5:
                last_live_t = now
                try:
                    fh, fw = frame.shape[:2]
                    lw, lh = fit_size(fw, fh, 640, 360)
                    limg = frame if (fw == lw and fh == lh) else cv2.resize(frame, (lw, lh))
                    ok_j, jpg = cv2.imencode(".jpg", limg, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    if ok_j:
                        C.atomic_write(live_path, jpg.tobytes())
                except OSError:
                    pass

            if now - last_det_t < max(1.5, C.DETECT_INTERVAL):
                continue
            last_det_t = now
            g = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (240, 135)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
            moved = False
            if prev_g is not None and prev_g.shape == g.shape:
                _, th_m = cv2.threshold(cv2.absdiff(prev_g, g), 25, 255, cv2.THRESH_BINARY)
                moved = cv2.countNonZero(th_m) > max(20, C.MOTION_PIXELS // 2)
            prev_g = g
            if not moved:
                continue

            cls_ids, cls_lookup = ai.active_classes(C.DETECT_CLASSES)
            with _yolo_lock:
                res = model(frame, classes=cls_ids, conf=C.CONF, imgsz=C.YOLO_IMGSZ, verbose=False)[0]
            if len(res.boxes) == 0:
                continue

            FH, FW = frame.shape[:2]
            night_mode = ai.is_night_ir(frame)
            dt_now = datetime.now()
            in_night = ai.in_night_window(dt_now, C.SUSPICIOUS_START, C.SUSPICIOUS_END)
            face_check = bool(C.FACE_WHITELIST_ENABLED and face_db.has_members())
            dets = []
            for b in res.boxes:
                cid_b = int(b.cls[0])
                cat, lbl = cls_lookup.get(cid_b, ("person", "Orang"))
                fx1, fy1, fx2, fy2 = [int(v) for v in b.xyxy[0].tolist()]
                fname, fwhite = "", False
                if cat == "person" and face_check:
                    crop = frame[max(0, fy1):min(FH, fy2), max(0, fx1):min(FW, fx2)]
                    fr = face_db.recognize_in_person_crop(crop)
                    if fr["matched"]:
                        fname, fwhite = fr["name"], bool(fr["whitelist"])
                    elif fr["face_found"]:
                        fname = "Orang Tidak Dikenal"
                reasons = []
                if cat == "person":
                    if C.INSTANT_ALARM:
                        reasons.append("Mode Siaga Penuh")
                    if not fwhite and in_night:
                        reasons.append("Jam Rawan")
                dets.append({
                    "category": cat, "label": lbl, "conf": float(b.conf[0]),
                    "box": (fx1, fy1, fx2, fy2),
                    "norm": (fx1 / max(1, FW), fy1 / max(1, FH), fx2 / max(1, FW), fy2 / max(1, FH)),
                    "color": ai.detect_color_label(frame, (fx1, fy1, fx2, fy2), cat, lbl, night_mode),
                    "suspicious": bool(reasons), "reasons": reasons,
                    "face_name": fname, "face_whitelisted": fwhite, "height_cm": None,
                })

            any_sus = any(d["suspicious"] for d in dets)
            primary = max(dets, key=lambda d: (1 if d["suspicious"] else 0, d["conf"]))
            if now - last_snap > max(8.0, C.SNAP_COOLDOWN):
                last_snap = now
                stamp = dt_now.strftime("%Y-%m-%d_%H-%M-%S")
                uid = f"{cam_id}_{stamp}_{uuid.uuid4().hex[:5]}"
                photo_name = f"{cam_id}_{stamp}.jpg"
                img = annotate(frame, dets)
                pfile = DATA / "foto" / photo_name
                cv2.imwrite(str(pfile), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
                save_thumb(img, "foto", f"{cam_id}_{stamp}")
                colors = list(dict.fromkeys([f"Kamera: {cam_name}"] + [d["color"] for d in dets if d["color"]]))
                reasons = list(dict.fromkeys(r for d in dets for r in d["reasons"]))
                _sync_q.put(("event", {
                    "local_uid": uid, "camera_id": cam_id, "detected_at": dt_now.astimezone().isoformat(),
                    "category": primary["category"], "label": primary["label"], "confidence": primary["conf"],
                    "colors": colors, "suspicious": any_sus, "reasons": reasons, "est_height_cm": None,
                    "local_photo": photo_name, "upload_photo": (primary["category"] == "person") or any_sus,
                }))
                ev_payload = {
                    "event": "detection", "uid": uid, "camera_id": cam_id,
                    "detected_at": dt_now.astimezone().isoformat(),
                    "category": primary["category"], "label": primary["label"],
                    "suspicious": any_sus, "reasons": reasons, "colors": colors,
                    "face_name": primary.get("face_name", ""), "face_whitelisted": bool(primary.get("face_whitelisted")),
                }
                threading.Thread(target=automation.evaluate_event, args=(ev_payload, pfile), daemon=True).start()
                if (primary["category"] == "person" or any_sus) and (now - last_notify > C.NOTIFY_COOLDOWN or any_sus):
                    if not (primary.get("face_whitelisted") and not any_sus):
                        last_notify = now
                        title = f"{'🚨 MENCURIGAKAN' if any_sus else '📌 ' + primary['label']} ({cam_name})"
                        threading.Thread(
                            target=notify_all_channels,
                            args=(img, title, f"Kamera: {cam_name}\nWaktu: {stamp}", ev_payload, any_sus),
                            daemon=True,
                        ).start()
        cap.release()
        stop_ev.wait(4)


def extra_cameras_manager(model):
    """Pantau data/cameras.json dan jalankan worker deteksi untuk kamera tambahan."""
    workers: dict[str, tuple[str, threading.Event]] = {}
    while True:
        try:
            cams = cameras_cfg.list_cameras(include_secrets=True)
            desired = {
                c["id"]: (c.get("name", c["id"]), c.get("rtsp_url", ""))
                for c in cams
                if not c.get("primary") and c.get("enabled", True) and c.get("rtsp_url")
            }
            for cid in list(workers.keys()):
                old_url, ev = workers[cid]
                if cid not in desired or desired[cid][1] != old_url:
                    ev.set()
                    workers.pop(cid, None)
            for cid, (cname, url) in desired.items():
                if cid not in workers:
                    ev = threading.Event()
                    t = threading.Thread(target=_extra_camera_worker, args=(cid, cname, url, model, ev), daemon=True)
                    t.start()
                    workers[cid] = (url, ev)
        except Exception as e:
            print("[detektor] extra cameras manager error:", e, flush=True)
        time.sleep(10)


def main():
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg tidak ditemukan. Jalankan install.bat terlebih dahulu.")
    supa.ensure_bucket()
    model = YOLO("yolov8n.pt")
    threading.Thread(target=convert_worker, daemon=True).start()
    threading.Thread(target=sync_worker, daemon=True).start()
    threading.Thread(target=ai_worker, daemon=True).start()
    threading.Thread(target=plate_worker, daemon=True).start()
    threading.Thread(target=detect_loop, args=(model,), daemon=True).start()
    threading.Thread(target=extra_cameras_manager, args=(model,), daemon=True).start()
    def _is_person_active() -> bool:
        with _lock:
            return (time.time() - float(S.get("person_time") or 0.0)) < 15.0

    def _is_stream_online() -> bool:
        with _lock:
            return (time.time() - float(S.get("last_frame") or 0.0)) < 20.0

    threading.Thread(target=automation.daily_report_loop, args=(supa,), daemon=True).start()
    threading.Thread(target=automation.ptz_patrol_loop, args=(_is_person_active,), daemon=True).start()
    threading.Thread(target=gdrive_backup.gdrive_sync_loop, daemon=True).start()
    threading.Thread(target=cam_healer.healer_loop, args=(_is_stream_online,), daemon=True).start()
    threading.Thread(target=tg_bot.poll_forever, args=(_current_full_frame,), daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()

    cap = open_cap()
    fps_init = cap.get(cv2.CAP_PROP_FPS)
    fps_ema = fps_init if 5 <= fps_init <= 30 else 15.0
    buf = collections.deque(maxlen=max(1, int(C.PRE_SECONDS * 30)))
    writer = raw_path = thumb_path = None
    clip_uid = ""
    clip_sus = False
    clip_end = clip_start = handled = last_live = last_cloud_live = prev_frame_ts = last_url_chk = 0.0
    print(f"[detektor] jalan (fps~{fps_ema:.0f}, kelas={C.DETECT_CLASSES}, imgsz={C.YOLO_IMGSZ})", flush=True)

    while True:
        ok, frame = cap.read()
        now_chk = time.time()
        url_swapped = False
        if now_chk - last_url_chk >= 6.0:
            last_url_chk = now_chk
            with _lock:
                cur_active = S["active_url"]
            if C.DETECT_RTSP and cur_active and C.DETECT_RTSP != cur_active:
                print("[detektor] Alamat kamera berubah, beralih ke kamera baru...", flush=True)
                url_swapped = True

        if not ok or frame is None or url_swapped:
            if not url_swapped:
                print("[detektor] stream putus, menyambung ulang...", flush=True)
            cap.release()
            with _lock:
                S["small"] = S["full"] = None
                S["recording"] = False
                S["connecting"] = True
            buf.clear()
            prev_frame_ts = 0.0
            write_status(False, fps_ema)
            push_heartbeat(False, 0.0)
            if writer is not None:
                writer.release()
                writer = None
                _conv_q.put((raw_path, thumb_path, clip_uid, clip_sus))
                clip_uid = ""
                clip_sus = False
            time.sleep(1 if url_swapped else 4)
            cap = open_cap()
            continue

        now = time.time()
        if prev_frame_ts > 0:
            dt = now - prev_frame_ts
            if 0.02 <= dt <= 1.0:
                fps_ema = 0.9 * fps_ema + 0.1 * (1.0 / dt)
        prev_frame_ts = now

        fh, fw = frame.shape[:2]
        tw, th = fit_size(fw, fh)
        small = frame if (fw == tw and fh == th) else cv2.resize(frame, (tw, th))
        with _lock:
            S["last_frame"] = now
            S["small"] = small
            S["full"] = frame
            pt = S["person_time"]
            p_uid = S["person_uid"]
            p_sus = S["person_sus"]

        buf_max = max(1, int(C.PRE_SECONDS * fps_ema))
        buf.append(small)
        while len(buf) > buf_max:
            buf.popleft()

        if now - last_live >= 0.35:
            last_live = now
            try:
                lw, lh = fit_size(tw, th, 640, 360)
                live_img = small if (tw == lw and th == lh) else cv2.resize(small, (lw, lh))
                good, jpg = cv2.imencode(".jpg", live_img, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if good:
                    jpg_b = jpg.tobytes()
                    C.atomic_write(DATA / "live.jpg", jpg_b)
                    if C.has_supabase() and now - last_cloud_live >= 15.0:
                        last_cloud_live = now
                        _sync_q.put(("live", jpg_b))
            except OSError:
                pass
            write_status(True, fps_ema)
            push_heartbeat(True, fps_ema)

        if pt > handled:
            handled = pt
            clip_sus = clip_sus or bool(p_sus)
            if writer is None:
                stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                raw_path = DATA / "klip" / f"{stamp}_raw.mp4"
                thumb_path = DATA / "thumb" / f"k_{stamp}.jpg"
                clip_uid = p_uid
                rec_fps = max(5.0, min(30.0, round(fps_ema, 1)))
                w_cand = cv2.VideoWriter(str(raw_path), cv2.VideoWriter_fourcc(*"mp4v"), rec_fps, (tw, th))
                if w_cand.isOpened():
                    writer = w_cand
                    for f in buf:
                        if f.shape[1] == tw and f.shape[0] == th:
                            writer.write(f)
                    save_thumb(small, "klip", stamp)
                    clip_start = now
                    with _lock:
                        S["recording"] = True
                    print("[detektor] mulai klip:", stamp, flush=True)
                else:
                    w_cand.release()
                    clip_uid = ""
                    print("[detektor] gagal membuka VideoWriter untuk klip", flush=True)
            if writer is not None:
                clip_end = min(pt + C.POST_SECONDS, clip_start + C.MAX_CLIP_SECONDS)

        if writer is not None:
            if small.shape[1] == tw and small.shape[0] == th:
                writer.write(small)
            if now > clip_end:
                writer.release()
                writer = None
                with _lock:
                    S["recording"] = False
                _conv_q.put((raw_path, thumb_path, clip_uid, clip_sus))
                clip_uid = ""
                clip_sus = False
                print("[detektor] klip selesai", flush=True)


if __name__ == "__main__":
    main()
