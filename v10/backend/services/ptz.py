"""Layanan PTZ ONVIF & Patroli Terjadwal 21:00-05:00 v10."""
from __future__ import annotations

import datetime
import threading
import time
from ..settings import cfg


class PTZPatrolService:
    def __init__(self, is_person_active_fn=None):
        self._is_person_active_fn = is_person_active_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = {
            "enabled": cfg.PTZ_PATROL_ENABLED,
            "time_start": cfg.PTZ_PATROL_START,
            "time_end": cfg.PTZ_PATROL_END,
            "interval_min": cfg.PTZ_PATROL_INTERVAL_MIN,
            "mode": cfg.PTZ_PATROL_MODE,
            "step_sec": cfg.PTZ_PATROL_STEP_SEC,
            "in_active_hours": False,
            "last_time": "",
            "last_msg": "Menunggu jadwal patroli",
            "cycles": 0,
        }

    def in_window(self, now_hhmm: str | None = None) -> bool:
        cur = now_hhmm or datetime.datetime.now().strftime("%H:%M")
        s, e = cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END
        return (cur >= s or cur <= e) if s > e else (s <= cur <= e)

    def status(self) -> dict:
        d = dict(self.state)
        d.update({
            "enabled": cfg.PTZ_PATROL_ENABLED,
            "time_start": cfg.PTZ_PATROL_START,
            "time_end": cfg.PTZ_PATROL_END,
            "interval_min": cfg.PTZ_PATROL_INTERVAL_MIN,
            "mode": cfg.PTZ_PATROL_MODE,
            "in_active_hours": self.in_window(),
        })
        return d

    def run_cycle_once(self) -> dict:
        # Gunakan modul ptz_onvif root bila tersedia agar kompatibel penuh dengan EZVIZ ONVIF
        try:
            import ptz_onvif as legacy_ptz
            ok, msg = legacy_ptz.move("right", duration=cfg.PTZ_PATROL_STEP_SEC)
            self.state["last_time"] = datetime.datetime.now().strftime("%H:%M:%S")
            self.state["last_msg"] = msg if ok else f"PTZ: {msg}"
            if ok:
                self.state["cycles"] += 1
            return {"ok": ok, "message": self.state["last_msg"]}
        except Exception as e:
            self.state["last_msg"] = f"PTZ belum siap: {e}"
            return {"ok": False, "message": self.state["last_msg"]}

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-ptz-patrol")
        self._thread.start()

    def _loop(self):
        last_run = 0.0
        while not self._stop.is_set():
            try:
                if cfg.PTZ_PATROL_ENABLED and self.in_window():
                    now = time.time()
                    if now - last_run >= cfg.PTZ_PATROL_INTERVAL_MIN * 60:
                        if callable(self._is_person_active_fn) and self._is_person_active_fn():
                            self.state["last_msg"] = "Ditunda sementara (ada orang terdeteksi)"
                        else:
                            self.run_cycle_once()
                            last_run = now
            except Exception:
                pass
            self._stop.wait(20.0)


ptz_patrol = PTZPatrolService()
