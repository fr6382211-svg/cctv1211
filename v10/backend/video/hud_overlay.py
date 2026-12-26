"""Renderer HUD Kotak Deteksi Warna-Warni & Caption Padat Informatif (CCTV Satpam v18.1).
Super ringan (<3ms per frame di CPU laptop lama) — berjalan untuk:
1) Foto Live (/live.jpg, /api/live.jpg, /foto Telegram)
2) Foto Notifikasi (Telegram, Discord, WhatsApp)
3) Stream Live MJPEG (/api/live.mjpeg)"""
from __future__ import annotations

import datetime
from typing import Any
from ..settings import parse_roi

# Warna BGR OpenCV
_COLOR_SAFE = (129, 185, 16)       # Hijau Emerald
_COLOR_WARN = (36, 191, 251)       # Kuning Amber
_COLOR_DANGER = (22, 115, 249)     # Oranye
_COLOR_CRITICAL = (68, 68, 239)    # Merah Crimson
_COLOR_VEHICLE = (248, 189, 56)    # Biru Langit
_COLOR_ITEM = (212, 182, 6)        # Toska


def _ascii_safe(text: str) -> str:
    """OpenCV putText hanya mendukung ASCII; rapikan simbol/emoji agar tidak jadi '???'."""
    out = (text or "").replace("·", "|").replace("—", "-").replace("–", "-")
    return out.encode("ascii", "ignore").decode("ascii").strip()


def _box_color(det: dict[str, Any]) -> tuple[int, int, int]:
    cat = str(det.get("category") or "")
    if det.get("is_weapon"):
        return _COLOR_CRITICAL
    verdict = str(det.get("verdict") or "").upper()
    if verdict == "KRITIS":
        return _COLOR_CRITICAL
    if verdict == "BERBAHAYA":
        return _COLOR_DANGER
    if verdict == "WASPADA":
        return _COLOR_WARN
    if cat == "person":
        if det.get("identity_status") == "known":
            return _COLOR_SAFE
        if det.get("suspicious"):
            return _COLOR_DANGER
        return _COLOR_SAFE
    if cat == "vehicle":
        return _COLOR_VEHICLE
    return _COLOR_ITEM


def _draw_corner_box(img, x1: int, y1: int, x2: int, y2: int, color: tuple[int, int, int], thickness: int = 2):
    import cv2
    cv2.rectangle(img, (x1, y1), (x2, y2), color, 1)
    cw = max(8, min(26, (x2 - x1) // 4))
    ch = max(8, min(26, (y2 - y1) // 4))
    for (ax, ay, bx, by, cx, cy) in (
        (x1, y1, x1 + cw, y1, x1, y1 + ch),
        (x2, y1, x2 - cw, y1, x2, y1 + ch),
        (x1, y2, x1 + cw, y2, x1, y2 - ch),
        (x2, y2, x2 - cw, y2, x2, y2 - ch),
    ):
        cv2.line(img, (ax, ay), (bx, by), color, thickness + 1)
        cv2.line(img, (ax, ay), (cx, cy), color, thickness + 1)


def _draw_label_pill(img, x: int, y: int, text: str, color: tuple[int, int, int], subtext: str = ""):
    import cv2
    fh, fw = img.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    t1 = _ascii_safe(text)[:44]
    t2 = _ascii_safe(subtext)[:48]
    (w1, h1), _ = cv2.getTextSize(t1, font, 0.5, 1)
    (w2, h2), _ = cv2.getTextSize(t2, font, 0.42, 1) if t2 else ((0, 0), 0)
    bw = max(w1, w2) + 12
    bh = h1 + (h2 + 6 if t2 else 0) + 10
    bx1 = max(2, min(fw - bw - 2, x))
    by1 = y - bh - 3
    if by1 < 30:
        by1 = min(fh - bh - 4, y + 6)
    cv2.rectangle(img, (bx1, by1), (bx1 + bw, by1 + bh), color, -1)
    # Pilih teks hitam/putih agar kontras tinggi
    lum = 0.114 * color[0] + 0.587 * color[1] + 0.299 * color[2]
    fg = (12, 18, 28) if lum > 150 else (255, 255, 255)
    cv2.putText(img, t1, (bx1 + 6, by1 + h1 + 4), font, 0.5, fg, 1, cv2.LINE_AA)
    if t2:
        cv2.putText(img, t2, (bx1 + 6, by1 + h1 + h2 + 9), font, 0.42, fg, 1, cv2.LINE_AA)


def draw_detection_hud(
    frame,
    detections: list[dict[str, Any]] | None = None,
    *,
    fps: float = 0.0,
    danger_roi_str: str = "",
    siaga_on: bool = False,
    night_on: bool = False,
    enabled: bool = True,
):
    """Gambar kotak deteksi warna-warni, label identitas/pakaian/skor bahaya, Zona Terlarang & HUD jam/FPS."""
    if not enabled or frame is None:
        return frame
    try:
        import cv2
        img = frame.copy()
        fh, fw = img.shape[:2]

        # 1) Garis Zona Terlarang (Danger ROI) bila disetel
        roi = parse_roi(danger_roi_str)
        if roi:
            rx1, ry1, rx2, ry2 = int(roi[0] * fw), int(roi[1] * fh), int(roi[2] * fw), int(roi[3] * fh)
            cv2.rectangle(img, (rx1, ry1), (rx2, ry2), (68, 68, 239), 2)
            cv2.putText(img, "ZONA TERLARANG", (rx1 + 6, max(18, ry1 + 18)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (110, 110, 255), 1, cv2.LINE_AA)

        # 2) Kotak deteksi setiap objek
        dets = list(detections or [])
        for d in dets[:12]:
            box = d.get("box")
            if not box or len(box) != 4:
                continue
            x1, y1, x2, y2 = max(0, int(box[0])), max(0, int(box[1])), min(fw - 1, int(box[2])), min(fh - 1, int(box[3]))
            if x2 <= x1 + 4 or y2 <= y1 + 4:
                continue
            col = _box_color(d)
            _draw_corner_box(img, x1, y1, x2, y2, col, thickness=2)
            lbl = str(d.get("title") or d.get("label") or "Objek")
            sub = str(d.get("subtitle") or "")
            _draw_label_pill(img, x1, y1, lbl, col, subtext=sub)

        # 3) Bar status tipis di pojok kiri atas (Jam, FPS, Status Siaga, Jumlah Objek)
        now_s = datetime.datetime.now().strftime("%H:%M:%S")
        mode_tag = "SIAGA ON" if siaga_on else ("NIGHT" if night_on else "NORMAL")
        obj_tag = f"{len(dets)} OBJ" if dets else "CLEAR"
        hud_txt = f"LIVE {now_s} | {fps:.1f} FPS | {mode_tag} | {obj_tag}"
        font = cv2.FONT_HERSHEY_SIMPLEX
        (tw, th), _ = cv2.getTextSize(hud_txt, font, 0.48, 1)
        cv2.rectangle(img, (8, 8), (8 + tw + 16, 8 + th + 12), (10, 15, 28), -1)
        bar_col = _COLOR_CRITICAL if siaga_on else _COLOR_SAFE
        cv2.rectangle(img, (8, 8), (12, 8 + th + 12), bar_col, -1)
        cv2.putText(img, hud_txt, (18, 8 + th + 5), font, 0.48, (240, 248, 255), 1, cv2.LINE_AA)
        return img
    except Exception:
        return frame


def build_concise_caption(
    *,
    title_prefix: str = "📸 Live CCTV",
    ts: str = "",
    detections: list[dict[str, Any]] | None = None,
    profile: dict[str, Any] | None = None,
    reasons: list[str] | None = None,
    plate: str = "",
    fps: float = 0.0,
    siaga_on: bool = False,
    recorder_running: bool = False,
) -> str:
    """Bangun caption ringkas, padat & informatif (4-5 baris) untuk Foto Live & Notifikasi."""
    now_s = ts or datetime.datetime.now().strftime("%d-%m %H:%M:%S")
    dets = list(detections or [])
    prof = profile if isinstance(profile, dict) else {}

    verdict = str(prof.get("danger_verdict") or ("AMAN" if not reasons else "WASPADA")).upper()
    score = int(prof.get("threat_score") or 0)
    badge = {
        "KRITIS": "🔴 KRITIS",
        "BERBAHAYA": "🟠 BERBAHAYA",
        "WASPADA": "🟡 WASPADA",
    }.get(verdict, "🟢 AMAN")

    if prof.get("activity"):
        ident = str(prof.get("identity_label") or "Belum teridentifikasi")
        upper = str(prof.get("upper_color") or "").strip()
        lower = str(prof.get("lower_color") or "").strip()
        cloth_short = prof.get("clothing") or "-"
        if upper and lower and upper != "Tidak Jelas" and lower != "Tidak Jelas":
            cloth_short = f"Atasan {upper}, Bawahan {lower}"
        items = [str(i) for i in (prof.get("items") or []) if i]
        obj_txt = f"{prof.get('person_count', 1)} Orang · {ident}" + (f" · {', '.join(items[:2])}" if items else "")
        lines = [
            f"{badge} ({score}/100) · {now_s}",
            f"👤 {obj_txt}",
            f"👕 {prof.get('activity')} ({cloth_short})",
            f"🧭 {prof.get('motion', 'Terpantau')}" + (f" · {', '.join(reasons[:2])}" if reasons else ""),
        ]
        if title_prefix.startswith("📸"):
            lines.append(f"📷 {fps:.1f} FPS · {'Siaga ON' if siaga_on else 'Normal'} · Rekam {'ON' if recorder_running else 'OFF'}")
        return "\n".join(lines[:5])

    # Tanpa profil orang (area kosong / kendaraan / hewan)
    if dets:
        names: list[str] = []
        for d in dets[:4]:
            n = str(d.get("label") or "Objek")
            if n not in names:
                names.append(n)
        obj_summary = ", ".join(names) + (f" [{plate}]" if plate else "")
        lines = [
            f"{badge} · {title_prefix} ({now_s})",
            f"🎯 Objek: {obj_summary} ({len(dets)} terdeteksi)",
            f"📌 Status: {', '.join(reasons[:2]) if reasons else 'Aktivitas normal terpantau'}",
            f"📷 {fps:.1f} FPS · {'Siaga ON' if siaga_on else 'Normal'} · Rekam {'ON' if recorder_running else 'OFF'}",
        ]
        return "\n".join(lines[:5])

    return "\n".join([
        f"🟢 AMAN · {title_prefix} ({now_s})",
        "🎯 Objek: Tidak ada orang/kendaraan (area kosong)",
        "🧭 Status: Situasi tenang, tidak ada ancaman",
        f"📷 {fps:.1f} FPS · {'Siaga ON' if siaga_on else 'Normal'} · Rekam {'ON' if recorder_running else 'OFF'}",
    ])
