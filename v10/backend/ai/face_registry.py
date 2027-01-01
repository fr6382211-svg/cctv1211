"""Pengenalan Wajah Keluarga vs Orang Asing (OpenCV YuNet + SFace, berjalan lokal tanpa GPU).
- Dua model ONNX resmi OpenCV (~37 MB) diunduh sekali ke data/models/ saat fitur pertama kali dipakai
- Ciri wajah 128 angka disimpan di SQLite (known_faces) + foto referensi di data/faces/
- Selama model belum siap, status wajah "unconfigured": tidak pernah menebak keluarga atau orang asing."""
from __future__ import annotations

import math
import pathlib
import threading
import time
import urllib.request
from typing import Any
from .. import db
from ..settings import IS_VERCEL, atomic_write, cfg

_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
_MODELS = {
    # nama file: (alamat, ukuran minimum agar halaman error / unduhan terpotong tidak ikut tersimpan)
    "face_detection_yunet_2023mar.onnx": (f"{_ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx", 200_000),
    "face_recognition_sface_2021dec.onnx": (f"{_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx", 30_000_000),
}
MATCH_THRESHOLD = 0.40  # anjuran OpenCV 0.363; sedikit lebih ketat agar orang asing tidak dianggap keluarga
EMBEDDING_SIZE = 128
_MAX_SIDE = 640

_engine: dict = {"det": None, "rec": None, "retry_at": 0.0, "error": "", "thread": None}
_engine_lock = threading.Lock()


def models_dir() -> pathlib.Path:
    return cfg.DATA_DIR / "models"


def _download_models():
    try:
        for name, (url, min_size) in _MODELS.items():
            dst = models_dir() / name
            if dst.is_file() and dst.stat().st_size >= min_size:
                continue
            req = urllib.request.Request(url, headers={"User-Agent": "CCTVSatpam-v20"})
            with urllib.request.urlopen(req, timeout=120.0) as r:
                raw = r.read()
            if len(raw) < min_size:
                raise OSError(f"unduhan {name} tidak lengkap ({len(raw)} byte)")
            dst.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(dst, raw)
        _engine["error"] = ""
        _engine["retry_at"] = 0.0
    except Exception as e:
        _engine["error"] = f"Model wajah gagal diunduh: {str(e)[:140]}"


def _get_engine() -> tuple[Any, Any] | None:
    """Kembalikan (detektor, pengenal) bila siap; kalau belum, unduh di background dan coba lagi nanti."""
    if _engine["rec"] is not None:
        return _engine["det"], _engine["rec"]
    now = time.time()
    th = _engine["thread"]
    if IS_VERCEL or now < _engine["retry_at"] or (th and th.is_alive()):
        return None
    _engine["retry_at"] = now + 600.0
    files = [models_dir() / n for n in _MODELS]
    if all(p.is_file() and p.stat().st_size >= _MODELS[p.name][1] for p in files):
        try:
            import cv2
            _engine["det"] = cv2.FaceDetectorYN.create(str(files[0]), "", (320, 320), 0.8)
            _engine["rec"] = cv2.FaceRecognizerSF.create(str(files[1]), "")
            _engine["error"] = ""
            return _engine["det"], _engine["rec"]
        except Exception as e:
            _engine["error"] = f"Model wajah gagal dimuat: {str(e)[:140]}"
            return None
    _engine["thread"] = threading.Thread(target=_download_models, daemon=True, name="v20-face-models")
    _engine["thread"].start()
    return None


def extract_face_signature(bgr_img) -> tuple[list[float] | None, Any]:
    """Ekstrak 128 ciri wajah ter-normalisasi dari gambar BGR. (None, None) bila wajah/model belum tersedia."""
    if bgr_img is None or getattr(bgr_img, "size", 0) < 200:
        return None, None
    try:
        import cv2
        with _engine_lock:
            eng = _get_engine()
            if eng is None:
                return None, None
            det, rec = eng
            h, w = bgr_img.shape[:2]
            scale = min(1.0, _MAX_SIDE / max(h, w))
            img = cv2.resize(bgr_img, (max(1, int(w * scale)), max(1, int(h * scale)))) if scale < 1.0 else bgr_img
            det.setInputSize((img.shape[1], img.shape[0]))
            _, faces = det.detect(img)
            if faces is None or len(faces) == 0:
                return None, None
            face = max(faces, key=lambda f: float(f[2]) * float(f[3])).copy()
            face[:14] /= scale  # kotak & titik wajah kembali ke ukuran gambar asli
            if min(face[2], face[3]) < 24:
                return None, None  # terlalu kecil untuk dikenali dengan benar
            vec = rec.feature(rec.alignCrop(bgr_img, face)).flatten().astype(float)
        norm = math.sqrt(float((vec * vec).sum())) or 1.0
        x, y, fw, fh = (int(v) for v in face[:4])
        mx, my = fw // 3, fh // 3
        crop = bgr_img[max(0, y - my):y + fh + my, max(0, x - mx):x + fw + mx]
        return [round(float(v / norm), 5) for v in vec], crop
    except Exception as e:
        _engine["error"] = str(e)[:160]
        return None, None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return float(dot / (na * nb))


def match_face(bgr_img, threshold: float = MATCH_THRESHOLD, db_path: pathlib.Path | None = None) -> dict[str, Any]:
    """Cocokkan wajah pada gambar dengan daftar keluarga di SQLite."""
    # Wajah yang didaftarkan sebelum v20 memakai ciri lama yang tidak bisa dibandingkan; perlu didaftarkan ulang
    known = [k for k in db.list_known_faces(db_path=db_path) if len(k.get("embedding") or []) == EMBEDDING_SIZE]
    if not known or _get_engine() is None:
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
    if _get_engine() is None:
        why = f" ({_engine['error']})" if _engine["error"] else ""
        return {"ok": False, "error": f"Model pengenal wajah sedang disiapkan{why}. Coba lagi sekitar 1 menit lagi."}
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
