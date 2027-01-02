"""Sirine: speaker kamera, speaker laptop, lampu, dan HP yang membuka aplikasi.
Berbunyi sampai dimatikan admin, atau sampai batas waktu bila pilihan itu dimatikan."""
from __future__ import annotations

import threading
import time

from . import alerts, camera
from .core import DATA, WINDOWS, atomic_write, cfg, log
from .store import db

SNOOZE = 120  # setelah dimatikan orang, sirine otomatis diam dulu


def session_zero() -> bool:
    """True bila server menyala sebelum ada yang login Windows (layar dan speaker biasa tidak terjangkau)."""
    if not WINDOWS:
        return False
    import ctypes
    import os
    sid = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))) and sid.value == 0


class Siren:
    def __init__(self):
        self.active = False
        self.until = 0.0
        self.hold = False
        self.reason = ""
        self.results: dict[str, str] = {}
        self._off = threading.Event()
        self._lock = threading.Lock()
        self._snooze = 0.0
        self._wav: tuple = (0, b"")

    def wav(self) -> bytes:
        if self._wav[0] != cfg.siren_seconds:
            self._wav = (cfg.siren_seconds, camera.siren_wav(cfg.siren_seconds))
        return self._wav[1]

    def status(self) -> dict:
        return {"active": self.active, "hold": self.active and self.hold, "left": max(0, round(self.until - time.time())) if self.active and not self.hold else 0, "reason": self.reason,
                "results": self.results, "snoozed": time.time() < self._snooze}

    def start(self, reason: str, who: str = "sistem", auto: bool = False) -> bool:
        with self._lock:
            if auto and time.time() < self._snooze:
                return False
            self.hold = cfg.siren_hold
            self.until = float("inf") if self.hold else time.time() + cfg.siren_seconds
            self.reason = reason
            if self.active:
                return True
            self.active = True
            self.results = {}
            self._off = off = threading.Event()
        threading.Thread(target=self._run, args=(off,), daemon=True, name="sirine").start()
        db.audit(who, "sirine nyala", reason)
        alerts.send(f"🚨 SIRINE MENYALA\n{reason}", level="bahaya", buttons=[[("🔕 Matikan sirine", "siren:off")]])
        return True

    def stop(self, who: str = "sistem"):
        with self._lock:
            self._snooze = time.time() + SNOOZE
            was, self.active = self.active, False
            self._off.set()
        threading.Thread(target=self._silence, daemon=True).start()
        if was:
            db.audit(who, "sirine mati")
        return was

    def _silence(self):
        self._laptop(False)
        camera.hub.hush()
        if cfg.siren_light:
            camera.light(False)

    def _laptop(self, on: bool) -> str:
        if not WINDOWS:
            return "hanya di Windows"
        try:
            import winsound
            if not on:
                winsound.PlaySound(None, 0)
                return "mati"
            p = DATA / "sirine.wav"
            atomic_write(p, self.wav())
            winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
            return "menyala" + (" (sebelum login)" if session_zero() else "")
        except Exception as e:
            return f"gagal: {e}"[:80]

    @staticmethod
    def _remind(off: threading.Event):
        began, wait = time.time(), 180
        while not off.wait(wait):
            alerts.send(f"🚨 Sirine masih menyala, sudah {round((time.time() - began) / 60)} menit.", level="bahaya", buttons=[[("🔕 Matikan sirine", "siren:off"), ("📷 Foto", "photo")]])
            wait = min(1800, wait * 2)

    def _run(self, off: threading.Event):
        try:
            if cfg.siren_light:
                def lamp():
                    self.results["lampu"] = camera.light(True)[1]
                    if off.is_set():
                        camera.light(False)
                threading.Thread(target=lamp, daemon=True).start()
            if cfg.siren_laptop:
                self.results["laptop"] = self._laptop(True)
            if self.hold:
                threading.Thread(target=self._remind, args=(off,), daemon=True).start()
            while cfg.siren_camera and not off.is_set() and time.time() < self.until:
                try:
                    ok, msg = camera.hub.play(camera.publish_sound(self.wav()))
                except Exception as e:      # speaker kamera yang gagal tidak boleh menghentikan sirine lainnya
                    log.warning("Speaker kamera gagal: %s", e)
                    ok, msg = False, f"gagal: {e}"[:80]
                self.results["kamera"] = msg
                if off.wait(max(3, cfg.siren_seconds - 1) if ok else 10):
                    break
            while not off.is_set() and time.time() < self.until:
                off.wait(0.5)
        except Exception:
            log.exception("Sirine bermasalah")
        finally:
            with self._lock:
                mine = self._off is off
                natural = mine and not off.is_set()
                if natural:
                    self.active = False
            if natural:
                self._silence()


siren = Siren()
