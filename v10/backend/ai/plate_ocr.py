"""Pembaca Plat Nomor Lokal (Gratis, Tanpa Internet) + Perapian Teks via DeepSeek.
Sesuai keputusan user: DeepSeek tidak mendukung gambar, sehingga pembacaan plat dilakukan
secara lokal (RapidOCR bila terpasang) lalu dinormalisasi menjadi format plat Indonesia."""
from __future__ import annotations

import re
from . import deepseek_pool

_PLATE_RE = re.compile(r"\b([A-Z]{1,2})\s?(\d{1,4})\s?([A-Z]{1,3})\b")
_ocr_engine = {"loaded": False, "fn": None}


def normalize_plate(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", str(raw or "")).upper().strip()
    s = re.sub(r"\s+", " ", s)
    m = _PLATE_RE.search(s) or _PLATE_RE.search(s.replace(" ", ""))
    if not m:
        return ""
    return f"{m.group(1)} {m.group(2)} {m.group(3)}".strip()


def _init_local_ocr():
    if _ocr_engine["loaded"]:
        return _ocr_engine["fn"]
    _ocr_engine["loaded"] = True
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        eng = RapidOCR()

        def _run(img_or_bytes) -> list[str]:
            res, _ = eng(img_or_bytes)
            return [str(item[1]) for item in (res or []) if len(item) >= 2]

        _ocr_engine["fn"] = _run
    except Exception:
        _ocr_engine["fn"] = None
    return _ocr_engine["fn"]


def extract_plate_from_image(img_or_bytes, refine_with_deepseek: bool = False) -> str:
    """Baca teks plat nomor dari crop kendaraan via OCR lokal; opsional rapikan teks via DeepSeek."""
    fn = _init_local_ocr()
    if fn is None:
        return ""
    try:
        texts = fn(img_or_bytes)
    except Exception:
        return ""
    joined = " | ".join(texts)
    direct = normalize_plate(joined)
    if direct or not refine_with_deepseek or not joined.strip():
        return direct
    ok, reply, _ = deepseek_pool.chat(
        [{
            "role": "user",
            "content": (
                f"Dari hasil OCR lokal ini: '{joined[:160]}', ekstrak HANYA plat nomor Indonesia "
                "(contoh: B 1234 ABC) atau balas kosong '' jika tidak ada plat valid."
            ),
        }],
        max_tokens=24,
        timeout=6.0,
    )
    return normalize_plate(reply) if ok else ""
