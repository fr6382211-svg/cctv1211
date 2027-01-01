"""Penjaga Performa Server 24/7 & Auto-Bersih Disk (CCTV Satpam v18.2).
Dirancang khusus agar laptop server lama tetap dingin, ringan RAM/CPU, dan anti-hang:
- Pembersihan memori berkala (gc.collect)
- Auto-hapus file sementara (tmp_talk, klip lama, sweep180 lama, foto kadaluwarsa)
- SQLite WAL checkpoint (mencegah file .db-wal membengkak)
- Telemetri RAM & CPU ringan tanpa dependensi tambahan"""
from __future__ import annotations

import datetime
import gc
import os
import pathlib
import shutil
import sqlite3
import tempfile
import threading
import time
from .. import db
from ..settings import IS_VERCEL, cfg


def _get_memory_info() -> dict:
    """Ambil pemakaian RAM proses & sistem (Windows ctypes stdlib, tanpa psutil)."""
    info = {"process_mb": 0.0, "system_used_pct": 0.0, "system_free_mb": 0.0}
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wintypes.DWORD),
                    ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                info["system_used_pct"] = float(ms.dwMemoryLoad)
                info["system_free_mb"] = round(ms.ullAvailPhys / (1024 * 1024), 1)
        except Exception:
            pass
    return info


class PerfGuardService:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = {
            "last_run": "",
            "gc_runs": 0,
            "files_cleaned": 0,
            "bytes_freed_mb": 0.0,
            "last_freed_mb": 0.0,
            "wal_ok": True,
        }

    def run_maintenance(self, max_age_days: int | None = None) -> dict:
        if IS_VERCEL:
            return {"ok": False, "message": "Mode Vercel"}
        days = max(1, int(cfg.PERF_MAX_AGE_DAYS if max_age_days is None else max_age_days))
        cutoff = time.time() - (days * 86400)
        sweep_cutoff = time.time() - (2 * 86400)
        tmp_cutoff = time.time() - 3600

        removed = 0
        freed_bytes = 0

        def _prune(folder: pathlib.Path, pattern: str, before_ts: float, keep_min: int = 0):
            nonlocal removed, freed_bytes
            if not folder.is_dir():
                return
            files = sorted([p for p in folder.glob(pattern) if p.is_file()], key=lambda x: x.stat().st_mtime)
            targets = files[:-keep_min] if keep_min > 0 and len(files) > keep_min else (files if keep_min == 0 else [])
            for fp in targets:
                try:
                    st = fp.stat()
                    if st.st_mtime < before_ts:
                        sz = st.st_size
                        fp.unlink()
                        removed += 1
                        freed_bytes += sz
                except OSError:
                    pass

        # 1) Bersihkan file media & temp lama
        _prune(cfg.DATA_DIR / "tmp_talk", "*", tmp_cutoff, keep_min=0)
        _prune(cfg.DATA_DIR / "audio_clean", "*.mp4", time.time() - 86400, keep_min=2)
        _prune(cfg.DATA_DIR / "sweep180", "*.mp4", sweep_cutoff, keep_min=3)
        _prune(cfg.DATA_DIR / "foto", "*.jpg", cutoff, keep_min=20)
        _prune(cfg.DATA_DIR / "klip", "*.mp4", cutoff, keep_min=10)
        _prune(cfg.DATA_DIR / "klip", "*_raw.mp4", tmp_cutoff, keep_min=0)
        # Foto mentah timelapse (1.440/hari) dibuang setelah videonya jadi, atau paling lama sesuai batas umur
        tl_dir = cfg.DATA_DIR / "timelapse"
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        for day_dir in (d for d in (tl_dir.iterdir() if tl_dir.is_dir() else ()) if d.is_dir() and d.name < today):
            video = tl_dir / f"timelapse_{day_dir.name}.mp4"
            done = video.is_file() and video.stat().st_mtime < tmp_cutoff
            _prune(day_dir, "*", time.time() - (2 * 86400) if done else cutoff, keep_min=0)
            try:
                day_dir.rmdir()  # hanya berhasil bila sudah kosong
            except OSError:
                pass
        _prune(pathlib.Path(tempfile.gettempdir()), "cctv_live_*.mp4", tmp_cutoff, keep_min=0)

        # 2) Ringkas riwayat database & checkpoint WAL
        wal_ok = True
        try:
            db.prune_history()
            if cfg.DB_PATH.is_file():
                con = sqlite3.connect(str(cfg.DB_PATH), timeout=5.0)
                con.execute("PRAGMA wal_checkpoint(PASSIVE)")
                con.close()
        except Exception:
            wal_ok = False

        # 3) Garbage collect memori Python
        collected = gc.collect()
        freed_mb = round(freed_bytes / (1024 * 1024), 2)
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self.state["last_run"] = now_s
            self.state["gc_runs"] += 1
            self.state["files_cleaned"] += removed
            self.state["bytes_freed_mb"] = round(self.state["bytes_freed_mb"] + freed_mb, 2)
            self.state["last_freed_mb"] = freed_mb
            self.state["wal_ok"] = wal_ok

        return {
            "ok": True,
            "removed": removed,
            "freed_mb": freed_mb,
            "gc_collected": collected,
            "wal_ok": wal_ok,
            "memory": _get_memory_info(),
            "last_run": now_s,
        }

    def status(self) -> dict:
        with self._lock:
            d = dict(self.state)
        try:
            du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else pathlib.Path(".")))
            d["disk_free_gb"] = round(du.free / (1024 ** 3), 1)
            d["disk_total_gb"] = round(du.total / (1024 ** 3), 1)
        except Exception:
            d["disk_free_gb"] = 0.0
            d["disk_total_gb"] = 0.0
        d["memory"] = _get_memory_info()
        d["max_age_days"] = int(cfg.PERF_MAX_AGE_DAYS)
        d["gc_interval_min"] = int(cfg.PERF_GC_INTERVAL_MIN)
        return d

    def start(self):
        if IS_VERCEL:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v18-perf-guard")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        self._stop.wait(45.0)
        while not self._stop.is_set():
            try:
                self.run_maintenance()
            except Exception:
                pass
            self._stop.wait(float(max(600, cfg.PERF_GC_INTERVAL_MIN * 60)))


perf_guard = PerfGuardService()
