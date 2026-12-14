"""Pengenalan Wajah Keluarga & Whitelist lokal (Fase 3) murni OpenCV + NumPy.
Tanpa dlib/cmake agar instalasi di laptop Windows 100% bebas error."""
import datetime
import json
import pathlib
import threading
import uuid
import cv2
import numpy as np
import config as C

_lock = threading.Lock()
_cascade = None
_cache = {"mtime": -1.0, "members": []}


def _faces_dir() -> pathlib.Path:
    d = C.DATA / "faces"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _meta_path() -> pathlib.Path:
    return _faces_dir() / "members.json"


def _get_cascade():
    global _cascade
    if _cascade is None:
        xml_path = getattr(cv2.data, "haarcascades", "") + "haarcascade_frontalface_default.xml"
        _cascade = cv2.CascadeClassifier(xml_path)
    return _cascade


def _load_raw_members() -> list[dict]:
    p = _meta_path()
    try:
        mt = p.stat().st_mtime if p.is_file() else 0.0
    except OSError:
        mt = 0.0
    with _lock:
        if mt == _cache["mtime"]:
            return _cache["members"]
        members = []
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    members = raw
            except Exception:
                members = []
        _cache["mtime"] = mt
        _cache["members"] = members
        return members


def _save_raw_members(members: list[dict]):
    p = _meta_path()
    C.atomic_write(p, json.dumps(members, ensure_ascii=False).encode("utf-8"))
    with _lock:
        _cache["mtime"] = -1.0


def has_members() -> bool:
    return len(_load_raw_members()) > 0


def list_members() -> list[dict]:
    out = []
    for m in _load_raw_members():
        mid = str(m.get("id") or "")
        out.append({
            "id": mid,
            "name": str(m.get("name") or "Anggota"),
            "role": str(m.get("role") or "Keluarga"),
            "whitelist": bool(m.get("whitelist", True)),
            "face_detected": bool(m.get("face_detected", True)),
            "created_at": str(m.get("created_at") or ""),
            "has_photo": (_faces_dir() / f"{mid}.jpg").is_file(),
        })
    return out


def get_member_photo(member_id: str) -> pathlib.Path | None:
    clean = "".join(ch for ch in (member_id or "") if ch.isalnum() or ch in ("_", "-"))
    if not clean:
        return None
    p = (_faces_dir() / f"{clean}.jpg").resolve()
    if p.parent != _faces_dir().resolve() or not p.is_file():
        return None
    return p


def _detect_largest_face(bgr: np.ndarray, min_size: int = 36):
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray_eq = cv2.equalizeHist(gray)
    cas = _get_cascade()
    if cas.empty():
        return None
    faces = cas.detectMultiScale(gray_eq, scaleFactor=1.12, minNeighbors=4, minSize=(min_size, min_size))
    if len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda b: int(b[2]) * int(b[3]))
    return int(x), int(y), int(w), int(h)


def _extract_embedding(face_bgr: np.ndarray) -> np.ndarray:
    """Buat vektor ciri wajah 800-dimensi (HOG grid + CLAHE hist grid + normalized patch)."""
    gray = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    norm = clahe.apply(gray)
    smooth = cv2.GaussianBlur(norm, (3, 3), 0)

    # 1) 6x6 grid histogram orientasi gradien (288 dim)
    gx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3)
    mag, ang = cv2.cartToPolar(gx, gy, angleInDegrees=True)
    ang = np.mod(ang, 180.0)
    hog_parts = []
    step = 16  # 96 / 6
    for r in range(0, 96, step):
        for c in range(0, 96, step):
            hist, _ = np.histogram(
                ang[r:r + step, c:c + step],
                bins=8,
                range=(0.0, 180.0),
                weights=mag[r:r + step, c:c + step],
            )
            hog_parts.append(hist.astype(np.float32))
    hog_vec = np.concatenate(hog_parts)
    hog_vec /= (np.linalg.norm(hog_vec) + 1e-6)

    # 2) 4x4 grid histogram intensitas CLAHE (256 dim)
    h_parts = []
    step4 = 24  # 96 / 4
    for r in range(0, 96, step4):
        for c in range(0, 96, step4):
            hist, _ = np.histogram(norm[r:r + step4, c:c + step4], bins=16, range=(0, 256))
            h_parts.append(hist.astype(np.float32))
    hist_vec = np.concatenate(h_parts)
    hist_vec /= (np.linalg.norm(hist_vec) + 1e-6)

    # 3) Normalized appearance 16x16 (256 dim)
    tiny = cv2.resize(smooth, (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32).flatten()
    tiny -= float(np.mean(tiny))
    tiny /= (np.linalg.norm(tiny) + 1e-6)

    vec = np.concatenate([hog_vec * 1.15, hist_vec * 0.85, tiny * 0.70]).astype(np.float32)
    vec /= (np.linalg.norm(vec) + 1e-6)
    return vec


def enroll_member(name: str, jpg_bytes: bytes, role: str = "Keluarga", whitelist: bool = True) -> dict:
    clean_name = (name or "").strip()[:40]
    if not clean_name:
        raise ValueError("Nama anggota keluarga wajib diisi.")
    if not jpg_bytes:
        raise ValueError("Foto wajah kosong.")

    arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValueError("Format gambar tidak dapat dibaca (gunakan JPG/PNG).")

    H, W = img.shape[:2]
    box = _detect_largest_face(img, min_size=max(28, min(W, H) // 14))
    face_detected = box is not None
    if box is not None:
        x, y, w, h = box
        pad = int(max(w, h) * 0.12)
        x1, y1 = max(0, x - pad), max(0, y - pad)
        x2, y2 = min(W, x + w + pad), min(H, y + h + pad)
        face_crop = img[y1:y2, x1:x2]
    else:
        # Fallback: ambil area tengah-atas jika foto selfie terlalu dekat/miring
        x1, x2 = int(W * 0.2), int(W * 0.8)
        y1, y2 = int(H * 0.08), int(H * 0.75)
        face_crop = img[y1:y2, x1:x2] if (x2 > x1 and y2 > y1) else img

    vec = _extract_embedding(face_crop)
    mid = uuid.uuid4().hex[:10]

    # Simpan foto profil wajah (240x240)
    thumb = cv2.resize(face_crop, (240, 240), interpolation=cv2.INTER_AREA)
    ok_enc, enc_buf = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, 86])
    if ok_enc:
        C.atomic_write(_faces_dir() / f"{mid}.jpg", enc_buf.tobytes())

    members = list(_load_raw_members())
    entry = {
        "id": mid,
        "name": clean_name,
        "role": (role or "Keluarga").strip()[:30],
        "whitelist": bool(whitelist),
        "face_detected": face_detected,
        "created_at": datetime.datetime.now().strftime("%d-%m-%Y %H:%M"),
        "vec": [round(float(v), 5) for v in vec.tolist()],
    }
    members.append(entry)
    _save_raw_members(members)
    return {
        "id": mid,
        "name": entry["name"],
        "role": entry["role"],
        "whitelist": entry["whitelist"],
        "face_detected": face_detected,
        "created_at": entry["created_at"],
        "has_photo": True,
    }


def delete_member(member_id: str) -> bool:
    clean = "".join(ch for ch in (member_id or "") if ch.isalnum() or ch in ("_", "-"))
    if not clean:
        return False
    members = list(_load_raw_members())
    kept = [m for m in members if str(m.get("id") or "") != clean]
    if len(kept) == len(members):
        return False
    _save_raw_members(kept)
    (_faces_dir() / f"{clean}.jpg").unlink(missing_ok=True)
    return True


def recognize_in_person_crop(person_bgr: np.ndarray, threshold: float = 0.78) -> dict:
    """Cocokkan wajah pada potongan gambar orang terhadap daftar wajah terdaftar."""
    members = _load_raw_members()
    if not members or person_bgr is None or person_bgr.size == 0:
        return {"matched": False, "face_found": False, "name": "", "whitelist": False, "score": 0.0}

    ph, pw = person_bgr.shape[:2]
    if ph < 40 or pw < 28:
        return {"matched": False, "face_found": False, "name": "", "whitelist": False, "score": 0.0}

    # Fokus ke 55% bagian atas badan (area kepala & wajah)
    head = person_bgr[:max(32, int(ph * 0.58)), :]
    box = _detect_largest_face(head, min_size=max(24, min(head.shape[:2]) // 6))
    if box is None:
        return {"matched": False, "face_found": False, "name": "", "whitelist": False, "score": 0.0}

    x, y, w, h = box
    crop = head[y:y + h, x:x + w]
    vec = _extract_embedding(crop)

    best_score = -1.0
    best_m = None
    for m in members:
        raw_v = m.get("vec")
        if not raw_v or len(raw_v) != len(vec):
            continue
        mv = np.asarray(raw_v, dtype=np.float32)
        score = float(np.dot(vec, mv))
        if score > best_score:
            best_score = score
            best_m = m

    if best_m is not None and best_score >= threshold:
        return {
            "matched": True,
            "face_found": True,
            "member_id": str(best_m.get("id") or ""),
            "name": str(best_m.get("name") or "Keluarga"),
            "role": str(best_m.get("role") or "Keluarga"),
            "whitelist": bool(best_m.get("whitelist", True)),
            "score": round(best_score, 3),
        }
    return {
        "matched": False,
        "face_found": True,
        "name": "Orang Tidak Dikenal",
        "whitelist": False,
        "score": round(max(0.0, best_score), 3),
    }
