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

    def move(self, direction: str, duration: float = 0.8) -> dict:
        d = (direction or "right").strip().lower()
        if d not in ("left", "right", "up", "down", "zoom_in", "zoom_out"):
            return {"ok": False, "message": f"Arah PTZ tidak dikenal: {direction}"}
        try:
            import ptz_onvif as legacy_ptz
            ok, msg = legacy_ptz.move(d, duration=max(0.2, min(5.0, float(duration))))
            return {"ok": bool(ok), "message": str(msg or f"PTZ {d}")}
        except Exception as e:
            return {"ok": False, "message": f"PTZ belum siap: {e}"}

    def stop(self) -> dict:
        try:
            import ptz_onvif as legacy_ptz
            ok, msg = legacy_ptz.stop()
            return {"ok": bool(ok), "message": str(msg or "PTZ berhenti")}
        except Exception as e:
            return {"ok": False, "message": f"PTZ belum siap: {e}"}

    def update_patrol(self, enabled: bool, time_start: str, time_end: str, interval_min: int, mode: str, step_sec: float) -> dict:
        m = mode if mode in ("sweep", "presets", "step") else "sweep"
        cfg.update_env({
            "PTZ_PATROL_ENABLED": "1" if enabled else "0",
            "PTZ_PATROL_START": (time_start or "21:00")[:5],
            "PTZ_PATROL_END": (time_end or "05:00")[:5],
            "PTZ_PATROL_INTERVAL_MIN": str(max(5, min(180, int(interval_min or 25)))),
            "PTZ_PATROL_MODE": m,
            "PTZ_PATROL_STEP_SEC": str(max(0.3, min(5.0, float(step_sec or 1.2)))),
        })
        return self.status()

    def run_cycle_once(self) -> dict:
        res = self.move("right", duration=cfg.PTZ_PATROL_STEP_SEC)
        self.state["last_time"] = datetime.datetime.now().strftime("%H:%M:%S")
        self.state["last_msg"] = res["message"] if res["ok"] else f"PTZ: {res['message']}"
        if res["ok"]:
            self.state["cycles"] += 1
        return {"ok": res["ok"], "message": self.state["last_msg"]}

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
