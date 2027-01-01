"""Model tambahan. Diunduh sekali dari alamat resminya, dicocokkan dengan sidik SHA-256, lalu berjalan di laptop."""
from __future__ import annotations

import hashlib
import pathlib
import sys
import threading
import time
import urllib.request

from .core import DATA, WINDOWS, atomic_write, log

ULTRA = "https://github.com/ultralytics/assets/releases/download/v8.4.0/"
FILES = {
    # Pemeriksa kedua yang lebih teliti daripada yolo26n.
    "yolo26s.pt": (ULTRA + "yolo26s.pt", "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"),
    # Mengenali ribuan benda berdasarkan nama.
    "yoloe-26s-seg-pf.pt": (ULTRA + "yoloe-26s-seg-pf.pt", "01605da3f2e0e5325df45d5f5eef8e40b5b5c7d085399be3c33ac638258b150a"),
    # FairFace (CC BY 4.0), hanya perkiraan umurnya yang dipakai.
    "fairface.onnx": ("https://github.com/yakhyo/fairface-onnx/releases/download/weights/fairface.onnx", "9c8c47d437cd310538d233f2465f9ed0524cb7fb51882a37f74e8bc22437fdbf"),
    # YAMNet: 521 jenis suara.
    "yamnet.tflite": ("https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite", "4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf"),
}
# OpenVINO dan Ultralytics mengirim statistik pemakaian. Tanpa modul ini OpenVINO memakai pengganti kosong bawaannya.
sys.modules.setdefault("openvino_telemetry", None)

errors: dict[str, str] = {}


def ultralytics_yolo():
    """Kelas YOLO dengan pengiriman statistik pemakaian dimatikan, termasuk pada pemakaian pertama."""
    import ultralytics
    ultralytics.settings.update({"sync": False})
    try:
        from ultralytics.utils.events import events
        events.enabled = False
    except ImportError:
        pass
    return ultralytics.YOLO


def free_ram() -> float:
    """Memori kosong dalam GB. 99 bila tidak bisa diketahui."""
    try:
        if WINDOWS:
            import ctypes

            class S(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "avail", "ptotal", "pavail", "vtotal", "vavail", "ext")]
            s = S(size=ctypes.sizeof(S))
            return s.avail / 1e9 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else 99.0
        with open("/proc/meminfo") as fh:
            return next(int(x.split()[1]) for x in fh if x.startswith("MemAvailable")) / 1e6
    except (OSError, StopIteration, ValueError, AttributeError):
        return 99.0
_rest: dict[str, float] = {}
_busy = threading.Lock()


def have(name: str) -> pathlib.Path | None:
    """File yang sudah ada di laptop. Ditulis utuh sekaligus, jadi keberadaannya berarti isinya lengkap."""
    p = DATA / "models" / name
    return p if p.is_file() and p.stat().st_size > 100_000 else None


def get(name: str) -> pathlib.Path | None:
    """File model, diunduh bila belum ada. None bila belum bisa; dicoba lagi 15 menit kemudian."""
    if have(name):
        return have(name)
    if time.time() < _rest.get(name, 0):
        return None
    with _busy:
        if have(name):
            return have(name)
        url, sha = FILES[name]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "satpam"}), timeout=180) as r:
                raw = r.read()
            if hashlib.sha256(raw).hexdigest() != sha:
                raise OSError("isi unduhan tidak cocok")
            atomic_write(DATA / "models" / name, raw)
            errors.pop(name, None)
            log.info("Model %s siap", name)
        except Exception as e:
            _rest[name] = time.time() + 900
            errors[name] = f"Model {name} belum bisa diunduh: {e}"[:160]
            log.warning(errors[name])
    return have(name)
