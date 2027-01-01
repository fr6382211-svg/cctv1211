"""Paket tambahan dipasang di belakang layar, supaya tidak ada yang perlu diketik di laptop."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
import time

from .core import NO_WINDOW, cfg, log

# nama modul -> paket. Semuanya opsional: tanpa paket ini kamera, rekaman, dan notifikasi tetap jalan.
NEEDED = {"PIL": "pillow>=10", "rapidocr_onnxruntime": "rapidocr-onnxruntime>=1.2,<2", "pyezvizapi": "pyezvizapi"}
state: dict[str, str] = {}


def loop(stop: threading.Event):
    stop.wait(60)
    while not stop.is_set():
        missing = [m for m in NEEDED if importlib.util.find_spec(m) is None and not (m == "pyezvizapi" and not cfg.ezviz_account) and not (m == "rapidocr_onnxruntime" and not cfg.read_plates)]
        if not missing:
            state.clear()
        if not missing or not cfg.auto_install or sys.prefix == sys.base_prefix or os.getenv("SATPAM_TANPA_PAKET"):
            stop.wait(3600)
            continue
        for m in missing:
            state[m] = "dipasang"
            try:
                r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", NEEDED[m]], stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, errors="ignore", timeout=1200, creationflags=NO_WINDOW)
                importlib.invalidate_caches()
                state[m] = "siap" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["gagal"])[-1][:120]
            except (OSError, subprocess.SubprocessError) as e:
                state[m] = str(e)[:120]
            log.info("Paket %s: %s", m, state[m])
        stop.wait(6 * 3600)
