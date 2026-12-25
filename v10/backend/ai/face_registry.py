"""Pengenalan Wajah Keluarga vs Orang Asing Ringan (OpenCV Haar + Cosine Signature, Tanpa GPU/dlib) v17.0.
- Berjalan super cepat (<10ms di CPU laptop lama)
- Menyimpan signature wajah keluarga ke SQLite (known_faces) + foto referensi di data/faces/
- Membedakan: 'Keluarga/Dikenal' (menurunkan skor bahaya, anti alarm palsu) vs 'Orang Asing'."""
from __future__ import annotations

import math
import pathlib
import time
from typing import Any
from .. import db
from ..settings import cfg

_CASCADE = None


def _get_cascade():
    global _CASCADE
    if _CASCADE is not None:
        return _CASCADE
    try:
        import cv2
        path = pathlib.Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if path.is_file():
            _CASCADE = cv2.CascadeClassifier(str(path))
            return _CASCADE
    except Exception:
        pass
    return None


def extract_face_signature(bgr_img) -> tuple[list[float] | None, Any]:
    """Ekstrak vektor ciri wajah 64-dimensi ter-normalisasi dari potongan gambar orang/frame BGR.
    Mengembalikan (embedding_list, face_crop_bgr) atau (None, None) jika wajah tidak terlihat."""
    if bgr_img is None or getattr(bgr_img, "size", 0) < 200:
        return None, None
    try:
        import cv2
        import numpy as np

        gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        cas = _get_cascade()
        face_roi = None
        face_bgr = None
        if cas is not None:
            faces = cas.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=4, minSize=(28, 28))
            if len(faces) > 0:
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                face_roi = gray[y:y + h, x:x + w]
                face_bgr = bgr_img[y:y + h, x:x + w]
        if face_roi is None or face_roi.size < 100:
            return None, None
        small = cv2.resize(face_roi, (8, 8), interpolation=cv2.INTER_AREA).astype(float).flatten()
        mean = float(small.mean())
        vec = small - mean
        norm = math.sqrt(float((vec * vec).sum())) or 1.0
        emb = [round(float(v / norm), 5) for v in vec]
        return emb, face_bgr
    except Exception:
        return None, None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return float(dot / (na * nb))


def match_face(bgr_img, threshold: float = 0.72, db_path: pathlib.Path | None = None) -> dict[str, Any]:
    """Cocokkan wajah pada gambar dengan daftar keluarga di SQLite."""
    known = db.list_known_faces(db_path=db_path)
    if not known:
        return {"status": "unconfigured", "matched": False, "name": "", "role": "", "similarity": 0.0}
    emb, _ = extract_face_signature(bgr_img)
    if not emb:
        return {"status": "no_face", "matched": False, "name": "", "role": "", "similarity": 0.0}
    best_sim = -1.0
    best_row = None
    for row in known:
        sim = cosine_similarity(emb, row.get("embedding") or [])
        if sim > best_sim:
            best_sim = sim
            best_row = row
    if best_row and best_sim >= threshold:
        return {
            "status": "known",
            "matched": True,
            "name": best_row["name"],
            "role": best_row.get("role", "Keluarga"),
            "similarity": round(best_sim, 3),
        }
    return {
        "status": "stranger",
        "matched": False,
        "name": "",
        "role": "Orang Asing",
        "similarity": round(max(0.0, best_sim), 3),
    }


def register_face_from_image(
    name: str,
    bgr_img=None,
    jpg_bytes: bytes | None = None,
    role: str = "Keluarga",
    db_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Daftarkan wajah keluarga dari frame live BGR atau bytes JPEG."""
    clean_name = (name or "").strip()[:48]
    if not clean_name:
        return {"ok": False, "error": "Nama anggota keluarga tidak boleh kosong."}
    img = bgr_img
    if img is None and jpg_bytes:
        try:
            import cv2
            import numpy as np
            arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except Exception:
            img = None
    if img is None:
        return {"ok": False, "error": "Gambar wajah belum tersedia. Pastikan orang menghadap kamera lalu coba lagi."}
    emb, face_bgr = extract_face_signature(img)
    if not emb:
        return {"ok": False, "error": "Wajah belum terdeteksi jelas di gambar. Minta anggota keluarga menghadap kamera di tempat terang."}
    photo_rel = ""
    try:
        import cv2
        fdir = cfg.DATA_DIR / "faces"
        fdir.mkdir(parents=True, exist_ok=True)
        fname = f"face_{int(time.time())}.jpg"
        ok_j, enc = cv2.imencode(".jpg", face_bgr if face_bgr is not None else img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok_j:
            (fdir / fname).write_bytes(enc.tobytes())
            photo_rel = f"faces/{fname}"
    except Exception:
        pass
    row = db.add_known_face(clean_name, emb, role=role, photo_path=photo_rel, db_path=db_path)
    return {"ok": True, "face": row, "message": f"Wajah '{clean_name}' ({role}) berhasil didaftarkan!"}
