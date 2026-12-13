"""Kecerdasan penglihatan: multi-objek (orang/hewan/kendaraan), deteksi warna HSV & IR malam,
aturan mencurigakan, estimasi tinggi terkalibrasi, dan analisis Gemini Vision API."""
import base64
import json
from datetime import datetime
import cv2
import numpy as np
import config as C

CLASS_GROUPS = {
    "person": {0: "Orang"},
    "animal": {14: "Burung", 15: "Kucing", 16: "Anjing", 17: "Kuda", 18: "Domba", 19: "Sapi"},
    "vehicle": {1: "Sepeda", 2: "Mobil", 3: "Motor", 5: "Bus", 7: "Truk"},
}

COLOR_PALETTE_BGR = {
    "Hitam": (25, 25, 25),
    "Putih": (235, 235, 235),
    "Abu-abu": (128, 128, 128),
    "Merah": (30, 30, 200),
    "Oranye": (30, 130, 230),
    "Kuning": (40, 210, 225),
    "Hijau": (40, 165, 55),
    "Biru": (200, 95, 35),
    "Ungu": (160, 50, 145),
    "Cokelat": (45, 80, 135),
}

_genai_client = {"key": "", "client": None}

VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "Ringkasan singkat 1-2 kalimat dalam bahasa Indonesia tentang kejadian di gambar."},
        "clothing_desc": {"type": "string", "description": "Warna/jenis pakaian orang jika terlihat, atau '-' jika tidak ada orang."},
        "vehicle_desc": {"type": "string", "description": "Jenis dan warna kendaraan jika terlihat, atau '-'."},
        "age_range": {"type": "string", "description": "Perkiraan kasar kelompok umur (mis. Anak-anak / Remaja / Dewasa 25-40 th / Lansia) atau 'Tidak jelas'."},
        "risk_level": {"type": "string", "enum": ["normal", "waspada", "mencurigakan"]},
    },
    "required": ["summary", "clothing_desc", "vehicle_desc", "age_range", "risk_level"],
}


def active_classes(categories: tuple[str, ...]) -> tuple[list[int], dict[int, tuple[str, str]]]:
    ids, lookup = [], {}
    for cat in categories:
        for cid, label in CLASS_GROUPS.get(cat, {}).items():
            ids.append(cid)
            lookup[cid] = (cat, label)
    if not ids:
        ids = [0]
        lookup = {0: ("person", "Orang")}
    return ids, lookup


def is_night_ir(img_bgr) -> bool:
    if img_bgr is None or img_bgr.size == 0:
        return False
    small = cv2.resize(img_bgr, (64, 64))
    b, g, r = cv2.split(small.astype(np.int16))
    chroma = (np.mean(np.abs(b - g)) + np.mean(np.abs(g - r))) / 2.0
    return bool(chroma < 5.5)


def _classify_hsv_pixels(hsv_crop) -> list[str]:
    h = hsv_crop[:, :, 0].ravel()
    s = hsv_crop[:, :, 1].ravel()
    v = hsv_crop[:, :, 2].ravel()
    total = len(h)
    if total == 0:
        return []
    counts = {
        "Hitam": int(np.sum(v < 52)),
        "Putih": int(np.sum((v > 185) & (s < 42))),
        "Abu-abu": int(np.sum((v >= 52) & (v <= 185) & (s < 42))),
    }
    sat = (v >= 52) & (s >= 42)
    if np.any(sat):
        hs, vs = h[sat], v[sat]
        counts["Merah"] = int(np.sum((hs <= 8) | (hs >= 168)))
        counts["Oranye"] = int(np.sum((hs > 8) & (hs <= 18) & (vs >= 120)))
        counts["Cokelat"] = int(np.sum((hs > 8) & (hs <= 22) & (vs < 120)))
        counts["Kuning"] = int(np.sum((hs > 18) & (hs <= 33) & (vs >= 120)))
        counts["Hijau"] = int(np.sum((hs > 33) & (hs <= 84)))
        counts["Biru"] = int(np.sum((hs > 84) & (hs <= 130)))
        counts["Ungu"] = int(np.sum((hs > 130) & (hs < 168)))
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    return [name for name, cnt in ranked[:2] if cnt / total >= 0.18]


def detect_color_label(img_bgr, xyxy, category: str, label: str, night_mode: bool) -> str:
    if category == "animal":
        return ""
    if night_mode:
        return "Mode Malam (IR)"
    H, W = img_bgr.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in xyxy]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W, x2), min(H, y2)
    bw, bh = x2 - x1, y2 - y1
    if bw < 12 or bh < 12:
        return ""
    if category == "person":
        cy1, cy2 = y1 + int(0.22 * bh), y1 + int(0.58 * bh)
        cx1, cx2 = x1 + int(0.25 * bw), x1 + int(0.75 * bw)
        prefix = "Baju"
    else:
        cy1, cy2 = y1 + int(0.32 * bh), y1 + int(0.76 * bh)
        cx1, cx2 = x1 + int(0.20 * bw), x1 + int(0.80 * bw)
        prefix = label
    crop = img_bgr[cy1:cy2, cx1:cx2]
    if crop.size == 0:
        return ""
    hsv = cv2.cvtColor(cv2.resize(crop, (32, 32)), cv2.COLOR_BGR2HSV)
    cols = _classify_hsv_pixels(hsv)
    if not cols:
        return ""
    return f"{prefix} {'/'.join(cols)}"


def _parse_hhmm(val: str) -> int:
    try:
        hh, mm = val.strip().split(":")
        return int(hh) * 60 + int(mm)
    except Exception:
        return 0


def in_night_window(now_dt: datetime, start_hhmm: str, end_hhmm: str) -> bool:
    cur = now_dt.hour * 60 + now_dt.minute
    s = _parse_hhmm(start_hhmm)
    e = _parse_hhmm(end_hhmm)
    if s == e:
        return False
    if s < e:
        return s <= cur <= e
    return cur >= s or cur <= e


def in_danger_roi(bbox_norm: tuple[float, float, float, float], danger_roi: tuple[float, float, float, float] | None) -> bool:
    if not danger_roi:
        return False
    x1, y1, x2, y2 = bbox_norm
    dx1, dy1, dx2, dy2 = danger_roi
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    foot_in = (dx1 <= cx <= dx2) and (dy1 <= y2 <= dy2)
    center_in = (dx1 <= cx <= dx2) and (dy1 <= cy <= dy2)
    return foot_in or center_in


def estimate_height_cm(bbox_norm: tuple[float, float, float, float], height_ref: tuple[float, float, float, float, float] | None) -> int | None:
    if not height_ref:
        return None
    x1, y1, x2, y2 = bbox_norm
    bw, bh = x2 - x1, y2 - y1
    if y1 <= 0.02 or y2 >= 0.98 or bh < 0.05 or bw <= 0 or (bh / bw) < 1.2:
        return None
    ref_h = abs(height_ref[3] - height_ref[1])
    if ref_h <= 0.02:
        return None
    cm = int(round(height_ref[4] * (bh / ref_h)))
    return cm if 80 <= cm <= 220 else None


def analyze_with_gemini(jpg_bytes: bytes, context_note: str) -> dict | None:
    """Analisis foto kejadian penting menggunakan Gemini Interactions API (google-genai)."""
    if not (C.GEMINI_API_KEY and jpg_bytes):
        return None
    try:
        from google import genai
        if _genai_client["key"] != C.GEMINI_API_KEY or _genai_client["client"] is None:
            _genai_client["key"] = C.GEMINI_API_KEY
            _genai_client["client"] = genai.Client(api_key=C.GEMINI_API_KEY)
        client = _genai_client["client"]
        prompt = (
            "Anda adalah asisten keamanan CCTV rumah. Analisis gambar CCTV ini secara singkat dan objektif dalam bahasa Indonesia. "
            f"Konteks detektor lokal: {context_note}. "
            "Jika wajah tidak jelas atau terlalu kecil/buram atau mode malam hitam-putih, tulis 'Tidak jelas' pada age_range dan jangan mengarang."
        )
        interaction = client.interactions.create(
            model=C.GEMINI_MODEL,
            input=[
                {"type": "text", "text": prompt},
                {"type": "image", "data": base64.b64encode(jpg_bytes).decode("utf-8"), "mime_type": "image/jpeg"},
            ],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": VISION_SCHEMA,
            },
            store=False,
        )
        raw = (interaction.output_text or "").strip()
        if not raw:
            return None
        if raw.startswith("```"):
            lines = raw.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            raw = "\n".join(lines).strip()
        return json.loads(raw)
    except Exception as e:
        print("gemini vision gagal:", e, flush=True)
        return None
