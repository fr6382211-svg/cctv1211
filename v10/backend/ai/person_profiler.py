"""Engine Intelijen Profil Orang, Pakaian, Ciri-Ciri & Analisis Gerak-Gerik (CCTV Satpam v16.0).
Berjalan super ringan (<15ms di CPU laptop lama, tanpa GPU) menggunakan OpenCV HSV + pelacakan
lintasan lintas-frame + deteksi benda bawaan YOLO COCO, lalu diperkaya oleh Pool DeepSeek 2x5."""
from __future__ import annotations

import collections
import math
import threading
import time
from typing import Any

# Objek COCO pendamping di sekitar orang (0 beban inferensi ekstra karena 1x YOLO predict)
COMPANION_COCO = {
    24: ("Tas Ransel", "bag"),
    25: ("Payung", "item"),
    26: ("Tas Jinjing", "bag"),
    28: ("Koper", "bag"),
    34: ("Tongkat/Pentungan", "weapon"),
    39: ("Botol", "item"),
    43: ("Pisau/Benda Tajam", "weapon"),
    63: ("Laptop", "item"),
    67: ("HP/Ponsel", "item"),
    76: ("Gunting/Benda Tajam", "weapon"),
    1: ("Sepeda", "vehicle"),
    2: ("Mobil", "vehicle"),
    3: ("Motor", "vehicle"),
}

DANGER_ITEM_NAMES = {"Pisau/Benda Tajam", "Gunting/Benda Tajam", "Tongkat/Pentungan"}


def classify_hsv_color(h: float, s: float, v: float) -> str:
    """Konversi rata-rata HSV OpenCV (H:0-179, S:0-255, V:0-255) ke nama warna Bahasa Indonesia."""
    if v < 52:
        return "Hitam"
    if s < 38:
        if v > 190:
            return "Putih"
        if v > 120:
            return "Abu-abu Terang"
        return "Abu-abu Gelap"
    if v < 85 and s < 95:
        return "Gelap/Cokelat Tua"
    # Hue OpenCV 0..179
    if h < 9 or h >= 170:
        return "Merah" if v > 100 else "Merah Marun"
    if h < 20:
        return "Oranye" if v > 135 else "Cokelat"
    if h < 34:
        return "Kuning" if v > 135 else "Cokelat Zaitun"
    if h < 78:
        return "Hijau" if v > 100 else "Hijau Tua"
    if h < 102:
        return "Biru Muda/Toska"
    if h < 132:
        return "Biru" if v > 105 else "Biru Dongker"
    if h < 152:
        return "Ungu"
    return "Merah Muda"


def _analyze_zone_color(zone_bgr) -> tuple[str, bool, bool]:
    """Analisis warna dominan & pola (bermotif/polos) + apakah bernuansa gelap pada potongan BGR.
    Mengembalikan (nama_warna, is_patterned, is_dark)."""
    try:
        import cv2
        import numpy as np
        if zone_bgr is None or getattr(zone_bgr, "size", 0) < 36:
            return "Tidak Jelas", False, False
        # Fokus ke 60% bagian tengah agar tidak terkontaminasi background di tepi kotak
        zh, zw = zone_bgr.shape[:2]
        y0, y1 = max(0, int(zh * 0.12)), max(1, int(zh * 0.88))
        x0, x1 = max(0, int(zw * 0.2)), max(1, int(zw * 0.8))
        roi = zone_bgr[y0:y1, x0:x1]
        if roi.size < 24:
            roi = zone_bgr
        small = cv2.resize(roi, (24, 24), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        h_ch = hsv[:, :, 0].astype(float)
        s_ch = hsv[:, :, 1].astype(float)
        v_ch = hsv[:, :, 2].astype(float)

        med_h = float(np.median(h_ch))
        med_s = float(np.median(s_ch))
        med_v = float(np.median(v_ch))
        std_v = float(np.std(v_ch))
        std_s = float(np.std(s_ch))

        # Untuk warna kromatik, hitung median Hue hanya dari piksel bersaturasi agar lebih akurat
        sat_mask = s_ch >= 42
        if int(sat_mask.sum()) >= (small.shape[0] * small.shape[1] * 0.32):
            med_h = float(np.median(h_ch[sat_mask]))
            med_s = float(np.median(s_ch[sat_mask]))
            med_v = float(np.median(v_ch[sat_mask]))

        color_name = classify_hsv_color(med_h, med_s, med_v)
        is_patterned = (std_v > 52.0 and std_s > 45.0)
        is_dark = med_v < 78.0
        return color_name, is_patterned, is_dark
    except Exception:
        return "Tidak Jelas", False, False


def analyze_clothing_and_traits(
    person_crop,
    box_wh_norm: tuple[float, float] = (0.15, 0.45),
    nearby_items: list[str] | None = None,
    person_count: int = 1,
) -> dict[str, Any]:
    """Analisis pakaian (atasan, bawahan, kepala), postur, perkiraan jarak, dan ciri fisik dari crop orang."""
    w_n, h_n = max(0.01, float(box_wh_norm[0])), max(0.01, float(box_wh_norm[1]))
    aspect = round(h_n / w_n, 2)

    # Postur dari rasio tinggi/lebar kotak
    if aspect >= 1.85:
        posture = "Berdiri tegak / berjalan"
        posture_code = "standing"
    elif aspect >= 1.15:
        posture = "Membungkuk / jongkok / duduk"
        posture_code = "crouching"
    else:
        posture = "Merangkak / tiarap / terjatuh"
        posture_code = "low_body"

    # Perkiraan jarak dari ukuran tinggi relatif terhadap frame
    if h_n >= 0.55:
        distance = "Sangat dekat kamera"
    elif h_n >= 0.28:
        distance = "Jarak menengah"
    else:
        distance = "Jarak agak jauh"

    head_color, upper_color, lower_color = "Tidak Jelas", "Tidak Jelas", "Tidak Jelas"
    upper_pat, lower_pat = False, False
    dark_outfit = False
    head_gear_hint = ""

    try:
        if person_crop is not None and getattr(person_crop, "size", 0) > 100:
            ch, cw = person_crop.shape[:2]
            if ch >= 20 and cw >= 10:
                head_z = person_crop[0:max(4, int(ch * 0.22)), :]
                upper_z = person_crop[int(ch * 0.20):max(int(ch * 0.22) + 4, int(ch * 0.56)), :]
                lower_z = person_crop[int(ch * 0.55):max(int(ch * 0.57) + 4, int(ch * 0.96)), :]

                head_color, _, head_dark = _analyze_zone_color(head_z)
                upper_color, upper_pat, upper_dark = _analyze_zone_color(upper_z)
                lower_color, lower_pat, lower_dark = _analyze_zone_color(lower_z)
                dark_outfit = bool(upper_dark and lower_dark)
                if head_color not in ("Tidak Jelas", "Hitam", "Cokelat", "Gelap/Cokelat Tua"):
                    head_gear_hint = f"kemungkinan topi/helm/kerudung {head_color.lower()}"
                elif head_dark and h_n >= 0.22:
                    head_gear_hint = "rambut/penutup kepala gelap"
    except Exception:
        pass

    upper_desc = f"Atasan {upper_color}" + (" (bermotif)" if upper_pat else " (polos)" if upper_color != "Tidak Jelas" else "")
    lower_desc = f"Bawahan {lower_color}" + (" (bermotif)" if lower_pat else "" if lower_color == "Tidak Jelas" else "")
    clothing_parts = [upper_desc, lower_desc]
    if head_gear_hint:
        clothing_parts.append(f"Kepala: {head_gear_hint}")
    clothing_summary = ", ".join(clothing_parts)

    items = list(dict.fromkeys(nearby_items or []))
    trait_parts = [f"Postur: {posture}", f"Posisi: {distance}"]
    if person_count > 1:
        trait_parts.append(f"Terlihat {person_count} orang bersamaan")
    if dark_outfit:
        trait_parts.append("Berpakaian serba gelap")
    if items:
        trait_parts.append("Bawaan/sekitar: " + ", ".join(items[:4]))
    traits_summary = "; ".join(trait_parts)

    return {
        "upper_color": upper_color,
        "lower_color": lower_color,
        "head_color": head_color,
        "dark_outfit": dark_outfit,
        "clothing": clothing_summary,
        "posture": posture,
        "posture_code": posture_code,
        "aspect_ratio": aspect,
        "distance": distance,
        "items": items,
        "person_count": max(1, int(person_count)),
        "traits": traits_summary,
    }


class BehaviorTracker:
    """Melacak lintasan gerakan orang lintas frame untuk mendeteksi kecepatan, mondar-mandir,
    membungkuk/mengendap, mendekati kamera, dan potensi bahaya."""

    def __init__(self, maxlen: int = 24):
        self._lock = threading.Lock()
        self._samples: collections.deque[dict[str, float]] = collections.deque(maxlen=maxlen)

    def reset(self):
        with self._lock:
            self._samples.clear()

    def observe(
        self,
        cx_norm: float,
        cy_norm: float,
        w_norm: float,
        h_norm: float,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        area = max(0.0001, w_norm * h_norm)
        aspect = round(h_norm / max(0.01, w_norm), 2)

        with self._lock:
            if self._samples and (ts - self._samples[-1]["ts"]) > 12.0:
                self._samples.clear()
            self._samples.append({"ts": ts, "x": cx_norm, "y": cy_norm, "area": area, "aspect": aspect})
            pts = list(self._samples)

        duration = round(pts[-1]["ts"] - pts[0]["ts"], 1) if len(pts) >= 2 else 0.0
        total_dist = 0.0
        reversals = 0
        prev_dx = 0.0
        for i in range(1, len(pts)):
            dx = pts[i]["x"] - pts[i - 1]["x"]
            dy = pts[i]["y"] - pts[i - 1]["y"]
            total_dist += math.hypot(dx, dy)
            if abs(dx) > 0.025:
                if prev_dx != 0.0 and (dx * prev_dx) < 0:
                    reversals += 1
                prev_dx = dx

        net_disp = math.hypot(pts[-1]["x"] - pts[0]["x"], pts[-1]["y"] - pts[0]["y"]) if len(pts) >= 2 else 0.0
        speed = round(total_dist / max(0.5, duration), 3) if duration >= 0.4 else 0.0
        approaching = (len(pts) >= 3) and (pts[-1]["area"] > pts[0]["area"] * 1.35)
        pacing = (reversals >= 2) or (duration >= 10.0 and total_dist > 0.25 and net_disp < total_dist * 0.45)

        if speed >= 0.22:
            motion_label = "Berlari / bergerak sangat cepat"
            motion_code = "running"
        elif pacing:
            motion_label = "Mondar-mandir / mengamati lokasi"
            motion_code = "pacing"
        elif approaching:
            motion_label = "Mendekati kamera / pintu"
            motion_code = "approaching"
        elif duration >= 8.0 and net_disp < 0.08:
            motion_label = "Berdiam cukup lama di satu titik"
            motion_code = "loitering"
        elif speed >= 0.06:
            motion_label = "Berjalan melintas"
            motion_code = "walking"
        else:
            motion_label = "Berdiri / berhenti sejenak"
            motion_code = "stationary"

        return {
            "duration_sec": duration,
            "speed": speed,
            "reversals": reversals,
            "approaching": approaching,
            "pacing": pacing,
            "motion_label": motion_label,
            "motion_code": motion_code,
        }


def build_person_profile(
    person_crop,
    box_wh_norm: tuple[float, float],
    motion: dict[str, Any],
    *,
    nearby_items: list[str] | None = None,
    person_count: int = 1,
    is_night: bool = False,
    in_danger_zone: bool = False,
    loiter_triggered: bool = False,
    instant_alarm: bool = False,
    face_match: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Gabungkan analisis pakaian, ciri fisik, wajah keluarga/asing, benda bawaan, gerak-gerik & skor ancaman 0-100."""
    vis = analyze_clothing_and_traits(
        person_crop,
        box_wh_norm=box_wh_norm,
        nearby_items=nearby_items,
        person_count=person_count,
    )
    if face_match is None and person_crop is not None:
        try:
            from . import face_registry
            face_match = face_registry.match_face(person_crop)
        except Exception:
            face_match = {"status": "no_face", "matched": False, "name": "", "role": "", "similarity": 0.0}
    fm = face_match or {"status": "unconfigured", "matched": False, "name": "", "role": "", "similarity": 0.0}
    identity_status = str(fm.get("status") or "unconfigured")
    identity_name = str(fm.get("name") or "")
    identity_label = (
        f"KELUARGA ({identity_name})" if identity_status == "known" and identity_name
        else ("ORANG ASING" if identity_status == "stranger" else "Belum teridentifikasi")
    )
    items = vis["items"]
    has_weapon = any(it in DANGER_ITEM_NAMES for it in items)
    has_vehicle = any(it in ("Motor", "Mobil", "Sepeda") for it in items)
    has_bag = any("Tas" in it or "Koper" in it for it in items)

    # Tentukan "Sedang Apa" secara natural berdasarkan kombinasi postur + gerak + benda
    mcode = motion.get("motion_code", "stationary")
    pcode = vis["posture_code"]
    if has_weapon:
        activity = f"Membawa benda berbahaya ({', '.join(i for i in items if i in DANGER_ITEM_NAMES)}) sambil {motion.get('motion_label', 'bergerak').lower()}"
    elif pcode == "low_body":
        activity = "Merangkak / tiarap / jatuh di area pantauan"
    elif pcode == "crouching" and has_vehicle:
        activity = "Membungkuk / jongkok di dekat kendaraan (diduga memeriksa/mengutak-atik kendaraan)"
    elif pcode == "crouching":
        activity = "Membungkuk / jongkok di lokasi (diduga mengintip, mengambil barang, atau memeriksa kunci)"
    elif mcode == "running":
        activity = "Berlari tergesa-gesa melintasi area CCTV"
    elif mcode == "pacing" or loiter_triggered:
        activity = f"Mondar-mandir / mengamati situasi sekitar ({int(motion.get('duration_sec', 0))} dtk)"
    elif mcode == "approaching":
        activity = "Berjalan mendekati pintu / arah kamera" + (" sambil membawa tas" if has_bag else "")
    elif mcode == "loitering":
        activity = f"Berdiam / menunggu cukup lama di lokasi ({int(motion.get('duration_sec', 0))} dtk)"
    elif has_vehicle:
        activity = "Beraktivitas di dekat kendaraan (parkir / naik-turun)"
    elif mcode == "walking":
        activity = "Berjalan melintas biasa" + (" sambil membawa tas" if has_bag else "")
    else:
        activity = "Berdiri / berhenti sejenak di area terpantau"

    # Hitung skor ancaman 0..100 & alasan faktual
    score = 8
    flags: list[str] = []
    if has_weapon:
        score += 65
        flags.append("Terdeteksi benda tajam/pentungan")
    if is_night:
        score += 22
        flags.append("Aktivitas malam hari")
    if in_danger_zone:
        score += 25
        flags.append("Masuk Zona Terlarang")
    if pcode == "low_body":
        score += 30
        flags.append("Postur merangkak/tiarap/terjatuh")
    elif pcode == "crouching" and (is_night or in_danger_zone or has_vehicle):
        score += 22
        flags.append("Membungkuk/jongkok di titik rawan")
    if mcode == "pacing" or loiter_triggered:
        score += 22
        flags.append("Gerak-gerik mondar-mandir/mengamati")
    elif mcode == "running":
        score += 18
        flags.append("Berlari tergesa-gesa")
    elif mcode == "approaching" and (is_night or in_danger_zone):
        score += 14
        flags.append("Mendekati area rumah saat rawan")
    if person_count >= 2 and (is_night or in_danger_zone):
        score += 15
        flags.append(f"Berkerumun ({person_count} orang) saat jam rawan")
    if vis["dark_outfit"] and is_night:
        score += 10
        flags.append("Pakaian serba gelap di malam hari")
    if instant_alarm:
        score = max(score, 60)
        flags.append("Mode Siaga Aktif")
    if identity_status == "stranger":
        score += 15
        flags.append("Wajah tidak dikenal (Orang Asing)")
    elif identity_status == "known" and not has_weapon:
        score = min(score, 15)
        flags = [f"Anggota keluarga dikenal: {identity_name}"]

    score = max(0, min(100, int(score)))
    if score >= 75:
        verdict = "KRITIS"
        risk_level = "mencurigakan"
        behavior_note = "Gerak-gerik SANGAT BERBAHAYA — segera cek live & aktifkan sirine!"
    elif score >= 52:
        verdict = "BERBAHAYA"
        risk_level = "mencurigakan"
        behavior_note = "Gerak-gerik mencurigakan/berbahaya — pantau ketat & siapkan tindakan."
    elif score >= 28:
        verdict = "WASPADA"
        risk_level = "waspada"
        behavior_note = "Perlu kewaspadaan — periksa apakah penghuni/tamu dikenal."
    else:
        verdict = "AMAN"
        risk_level = "normal"
        behavior_note = "Gerak-gerik terlihat normal / melintas biasa."

    danger_reason = ", ".join(flags) if flags else "Tidak ada indikator bahaya khusus."
    return {
        "activity": activity,
        "clothing": vis["clothing"],
        "upper_color": vis["upper_color"],
        "lower_color": vis["lower_color"],
        "head_color": vis["head_color"],
        "dark_outfit": vis["dark_outfit"],
        "traits": vis["traits"],
        "posture": vis["posture"],
        "distance": vis["distance"],
        "items": items,
        "person_count": vis["person_count"],
        "identity_status": identity_status,
        "identity_name": identity_name,
        "identity_label": identity_label,
        "motion": motion.get("motion_label", "Berdiri"),
        "duration_sec": motion.get("duration_sec", 0.0),
        "behavior": f"{motion.get('motion_label', 'Berdiri')}. {behavior_note}",
        "danger_verdict": verdict,
        "danger_reason": danger_reason,
        "threat_score": score,
        "risk_level": risk_level,
        "flags": flags,
        "ai_refined": False,
    }


def format_profile_lines(profile: dict[str, Any] | None) -> str:
    """Format profil orang menjadi teks rapi untuk Telegram, Discord & WhatsApp."""
    if not isinstance(profile, dict) or not profile.get("activity"):
        return ""
    verdict = str(profile.get("danger_verdict") or "AMAN").upper()
    score = int(profile.get("threat_score") or 0)
    badge = {"KRITIS": "🔴 KRITIS", "BERBAHAYA": "🟠 BERBAHAYA", "WASPADA": "🟡 WASPADA"}.get(verdict, "🟢 AMAN")
    lines = [
        f"• Status Bahaya: {badge} (Skor {score}/100)",
        f"• Identitas: {profile.get('identity_label', 'Belum teridentifikasi')}",
        f"• Sedang Apa: {profile.get('activity', '-')}",
        f"• Pakaian: {profile.get('clothing', '-')}",
        f"• Ciri-Ciri: {profile.get('traits', '-')}",
        f"• Gerak-Gerik: {profile.get('behavior', '-')}",
    ]
    if profile.get("danger_reason") and verdict != "AMAN":
        lines.append(f"• Indikator: {profile['danger_reason']}")
    return "\n".join(lines)


behavior_tracker = BehaviorTracker()
