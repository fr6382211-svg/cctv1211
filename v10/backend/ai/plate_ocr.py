"""Pembaca Plat Nomor Lokal (Gratis, Tanpa Internet) + Perapian Teks via DeepSeek.
Sesuai keputusan user: DeepSeek tidak mendukung gambar, sehingga pembacaan plat dilakukan
secara lokal (RapidOCR bila terpasang) lalu dinormalisasi menjadi format plat Indonesia."""
from __future__ import annotations

import re
import time
from . import deepseek_pool

_PLATE_RE = re.compile(r"\b([A-Z]{1,2})\s?(\d{1,4})\s?([A-Z]{1,3})\b")
_ocr_engine = {"loaded": False, "fn": None, "error": "", "retry_at": 0.0}


# Kode wilayah plat Indonesia; menolak bacaan salah seperti "QX 12 Z"
_REGIONS = frozenset(
    "A B D E F G H K L M N P R S T W Z AA AB AD AE AG BA BB BD BE BG BH BK BL BM BN BP "
    "DA DB DC DD DE DG DH DK DL DM DN DP DR DT DW EA EB ED KB KH KT KU PA PB PG PS PT RI".split()
)
_TO_DIGIT = str.maketrans("OQDILZSGB", "000112568")
_TO_ALPHA = str.maketrans("01258", "OIZSB")


def normalize_plate(raw: str) -> str:
    """Cari plat Indonesia (wilayah + 1-4 angka + 1-3 huruf) dalam teks OCR, termasuk salah baca umum (O/0, I/1, B/8)."""
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", str(raw or "")).upper().strip()
    s = re.sub(r"\s+", " ", s)
    for text in (s, s.replace(" ", "")):
        for m in _PLATE_RE.finditer(text):
            if m.group(1) in _REGIONS:
                return f"{m.group(1)} {m.group(2)} {m.group(3)}"
    toks = s.split(" ")
    for i in range(len(toks) - 2):
        region, num, tail = toks[i].translate(_TO_ALPHA), toks[i + 1].translate(_TO_DIGIT), toks[i + 2].translate(_TO_ALPHA)
        # Bagian tengah harus memuat angka asli, supaya kata biasa tidak berubah menjadi plat
        if region in _REGIONS and re.search(r"\d", toks[i + 1]) and re.fullmatch(r"\d{1,4}", num) and re.fullmatch(r"[A-Z]{1,3}", tail):
            return f"{region} {num} {tail}"
    return ""


def reset_engine():
    """Dipanggil setelah paket OCR selesai dipasang agar langsung dipakai tanpa restart."""
    _ocr_engine.update(loaded=False, fn=None, error="", retry_at=0.0)


def ocr_status() -> dict:
    return {"ready": _ocr_engine["fn"] is not None, "error": _ocr_engine["error"]}


def _init_local_ocr():
    if _ocr_engine["loaded"] and (_ocr_engine["fn"] is not None or time.time() < _ocr_engine["retry_at"]):
        return _ocr_engine["fn"]
    _ocr_engine["loaded"] = True
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        eng = RapidOCR()

        def _run(img_or_bytes) -> list[str]:
            res, _ = eng(img_or_bytes)
            return [str(item[1]) for item in (res or []) if len(item) >= 2]

        _ocr_engine["fn"] = _run
    except Exception as e:
        _ocr_engine["fn"] = None
        _ocr_engine["error"] = str(e)[:160]
        _ocr_engine["retry_at"] = time.time() + 600.0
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
    direct = next((p for p in map(normalize_plate, texts) if p), "") or normalize_plate(joined)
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
