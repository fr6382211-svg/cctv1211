"""Mengatur laptop server sendiri, tanpa klik atau ketikan di laptop itu.

Yang bisa dilakukan tanpa izin administrator dikerjakan setiap kali server menyala.
Menyala sebelum login Windows butuh izin administrator satu kali. Windows tidak mengizinkan program memberi izin itu
kepada dirinya sendiri, jadi langkah itu hanya dikerjakan otomatis bila server memang sudah berjalan sebagai administrator.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import threading

from .core import DATA, HOME, NO_WINDOW, WINDOWS, log
from .siren import session_zero
from .store import db

PS1 = pathlib.Path(__file__).resolve().parents[1] / "satpam" / "windows"
state = {"login": False, "error": ""}


def is_admin() -> bool:
    if not WINDOWS:
        return False
    import ctypes
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def ready() -> bool:
    """Server sudah terdaftar menyala sebelum login."""
    return (DATA / "autostart.ok").is_file()


def setup_command(admin: bool, quiet: bool = False) -> list[str]:
    who = os.getenv("USERDOMAIN", ".") + "\\" + os.getenv("USERNAME", "")
    inner = f'-NoProfile -ExecutionPolicy Bypass -File "{PS1 / "pasang.ps1"}" "{who}"' + (" diam" if quiet else "")
    # Start-Process membuat proses terpisah, supaya pemasang tidak ikut mati saat server lama dihentikan.
    verb = ("" if admin else " -Verb RunAs") + (" -WindowStyle Hidden" if quiet else "")
    return ["powershell", "-NoProfile", "-Command", f"Start-Process powershell{verb} -ArgumentList '{inner.replace(chr(39), chr(39) * 2)}'"]


def run_setup(quiet: bool = False) -> str:
    if not WINDOWS:
        return "Hanya untuk laptop Windows"
    if session_zero():
        return "Sudah aktif: server ini menyala sebelum login"
    subprocess.Popen(setup_command(is_admin(), quiet), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return "Sedang dipasang" if is_admin() else "Klik Ya pada jendela Windows yang muncul di laptop server"


def login_start():
    """Menyala saat login Windows. Pintasan dari versi lama diarahkan ke sistem yang sekarang."""
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1 / "saat-login.ps1"), str(HOME)],
                       capture_output=True, text=True, errors="ignore", timeout=90, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    state.update(login=r.returncode == 0, error="" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["gagal"])[0][:160])
    if state["error"]:
        log.warning("Pintasan saat login belum terpasang: %s", state["error"])


def loop(stop: threading.Event):
    if WINDOWS and not session_zero() and not ready():
        login_start()
        # Ditunggu sampai server terbukti sehat; hanya dicoba sekali supaya tidak memulai ulang CCTV berkali-kali.
        if not stop.wait(600) and is_admin() and not db.meta("autostart_dicoba"):
            db.set_meta("autostart_dicoba", "1")
            log.info("Mendaftarkan server agar menyala sebelum login")
            run_setup(quiet=True)
    stop.wait()
