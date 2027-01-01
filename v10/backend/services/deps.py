"""Pemasang paket Python tambahan di laptop server.
Auto-update hanya mengganti folder v10, jadi paket baru yang dibutuhkan fitur (baca plat, EZVIZ Cloud)
dipasang dari sini di background, paling sering sekali sehari. Matikan dengan AUTO_INSTALL_DEPS=0."""
from __future__ import annotations

import importlib
import importlib.util
import os
import subprocess
import sys
import threading
import time
from ..settings import IS_VERCEL, cfg

# modul Python -> nama paket di PyPI
OPTIONAL_PACKAGES = {
    "rapidocr_onnxruntime": "rapidocr-onnxruntime",
    "pyezvizapi": "pyezvizapi",
}
_RETRY_SEC = 86400.0
state: dict = {"missing": [], "last_error": ""}


def missing_packages() -> dict[str, str]:
    return {m: p for m, p in OPTIONAL_PACKAGES.items() if importlib.util.find_spec(m) is None}


def install_missing(run_fn=subprocess.run) -> list[str]:
    """Pasang satu per satu supaya kegagalan satu paket tidak menggagalkan yang lain."""
    done = []
    for mod, pkg in missing_packages().items():
        try:
            r = run_fn(
                [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", pkg],
                capture_output=True, timeout=1800,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0:
                done.append(mod)
            else:
                state["last_error"] = f"{pkg}: {(r.stderr or b'').decode('utf-8', 'ignore').strip()[-200:]}"
        except (OSError, subprocess.SubprocessError) as e:
            state["last_error"] = f"{pkg}: {str(e)[:160]}"
    importlib.invalidate_caches()
    if "rapidocr_onnxruntime" in done:
        from ..ai import plate_ocr
        plate_ocr.reset_engine()
    state["missing"] = list(missing_packages().values())
    return done


def start():
    state["missing"] = list(missing_packages().values())
    if IS_VERCEL or os.name != "nt" or not cfg.AUTO_INSTALL_DEPS or not state["missing"]:
        return
    stamp = cfg.DATA_DIR / "deps_last_try.txt"
    try:
        if time.time() - stamp.stat().st_mtime < _RETRY_SEC:
            return
    except OSError:
        pass

    def _run():
        time.sleep(90)  # biarkan kamera & server menyala lebih dulu
        try:
            stamp.write_text(str(int(time.time())), encoding="utf-8")
        except OSError:
            pass
        install_missing()
    threading.Thread(target=_run, daemon=True, name="v20-deps").start()
