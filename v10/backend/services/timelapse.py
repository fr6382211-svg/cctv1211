"""Generator Timelapse Harian Otomatis (24 Jam dalam ~30-60 detik, CCTV Satpam v12).
Mengambil 1 snapshot setiap 60 detik dan merangkainya menjadi MP4 dengan FFmpeg."""
from __future__ import annotations

import datetime
import pathlib
import subprocess
import threading
import time
from ..settings import IS_VERCEL, cfg, find_ffmpeg
from ..video.detector import detector
from . import storage


class TimelapseService:
    def __init__(self):
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_built = ""
        self._build_lock = threading.Lock()

    def _base_dir(self) -> pathlib.Path:
        d = cfg.DATA_DIR / "timelapse"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _day_dir(self, day: str) -> pathlib.Path:
        d = self._base_dir() / day
        d.mkdir(parents=True, exist_ok=True)
        return d

    def capture_frame_if_ready(self) -> bool:
        if cfg.PRIVACY_MODE or not detector.latest_jpg or (time.time() - detector.latest_jpg_ts) > 15.0:
            return False
        now = datetime.datetime.now()
        day = now.strftime("%Y-%m-%d")
        fp = self._day_dir(day) / f"{now.strftime('%H-%M-%S')}.jpg"
        fp.write_bytes(detector.latest_jpg)
        return True

    def frames_today_count(self, day: str = "") -> int:
        d = day or datetime.datetime.now().strftime("%Y-%m-%d")
        p = self._base_dir() / d
        if not p.is_dir():
            return 0
        return sum(1 for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".jpg")

    def list_timelapses(self) -> dict:
        base = self._base_dir()
        videos = []
        if base.is_dir():
            for p in sorted(base.glob("timelapse_*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True):
                st = p.stat()
                videos.append({
                    "name": p.name,
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                })
        return {"videos": videos, "frames_today": self.frames_today_count(), "last_built": self.last_built}

    def build_timelapse(self, day: str = "") -> dict:
        if IS_VERCEL:
            return {"ok": False, "message": "Timelapse hanya dibuat di PC server rumah."}
        if not self._build_lock.acquire(blocking=False):
            return {"ok": True, "message": "Timelapse sedang dibuat, tunggu beberapa menit."}
        try:
            return self._build(day or datetime.datetime.now().strftime("%Y-%m-%d"))
        finally:
            self._build_lock.release()

    def build_async(self, on_done=None) -> dict:
        """Mulai di background: merangkai 1.440 foto bisa beberapa menit di laptop lama."""
        if self._build_lock.locked():
            return {"ok": True, "message": "Timelapse sedang dibuat, tunggu beberapa menit."}
        frames = self.frames_today_count()
        if frames < 2:
            return {"ok": False, "frames": frames, "message": f"Belum cukup frame untuk timelapse hari ini (baru {frames})."}

        def _run():
            res = self.build_timelapse()
            if callable(on_done):
                on_done(res)
        threading.Thread(target=_run, daemon=True, name="v12-timelapse-build").start()
        return {"ok": True, "frames": frames, "message": f"Timelapse sedang dibuat dari {frames} foto."}

    def _build(self, target_day: str) -> dict:
        day_dir = self._base_dir() / target_day
        frames = sorted(day_dir.glob("*.jpg")) if day_dir.is_dir() else []
        if len(frames) < 2:
            return {
                "ok": False,
                "frames": len(frames),
                "message": f"Belum cukup frame untuk timelapse {target_day} (baru {len(frames)} frame; butuh minimal 2).",
            }
        ff = find_ffmpeg()
        if not ff:
            return {"ok": False, "frames": len(frames), "message": "FFmpeg tidak ditemukan di server."}

        concat_file = day_dir / "_frames.txt"
        lines = [f"file '{str(f).replace(chr(39), '')}'\nduration 0.08\n" for f in frames]
        lines.append(f"file '{str(frames[-1]).replace(chr(39), '')}'\n")
        concat_file.write_text("".join(lines), encoding="utf-8")

        out_mp4 = self._base_dir() / f"timelapse_{target_day}.mp4"
        tmp_mp4 = day_dir / "_build.mp4"
        cmd = [
            ff, "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(tmp_mp4),
        ]
        try:
            r = subprocess.run(cmd, timeout=900, capture_output=True, text=True)
            if r.returncode != 0 or not tmp_mp4.is_file() or tmp_mp4.stat().st_size <= 0:
                return {"ok": False, "frames": len(frames), "message": f"FFmpeg gagal: {r.stderr[:160]}"}
            tmp_mp4.replace(out_mp4)
            self.last_built = out_mp4.name
            if storage.gdrive_configured():
                storage.upload_file_to_drive(out_mp4, "timelapse", "video/mp4")
            return {
                "ok": True,
                "name": out_mp4.name,
                "path": str(out_mp4),
                "frames": len(frames),
                "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
                "message": f"Timelapse {out_mp4.name} berhasil dibuat dari {len(frames)} frame!",
            }
        except Exception as e:
            return {"ok": False, "frames": len(frames), "message": str(e)[:200]}
        finally:
            concat_file.unlink(missing_ok=True)
            tmp_mp4.unlink(missing_ok=True)

    def _build_final(self, day: str):
        # Penanda membedakan video final dari video "hari ini" yang dibuat manual sebelum hari berakhir.
        if self.build_timelapse(day).get("name"):
            (self._base_dir() / f"timelapse_{day}_final.txt").write_text("ok", encoding="utf-8")

    def start(self):
        if IS_VERCEL:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v12-timelapse")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        last_build_day = ""
        self._stop.wait(25.0)
        while not self._stop.is_set():
            try:
                self.capture_frame_if_ready()
                now = datetime.datetime.now()
                # Rangkai timelapse kemarin sekali sehari mulai 00:05, juga bila laptop baru menyala siangnya
                today = now.strftime("%Y-%m-%d")
                if last_build_day != today and now.strftime("%H:%M") >= "00:05":
                    last_build_day = today
                    yest = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
                    if not (self._base_dir() / f"timelapse_{yest}_final.txt").exists() and self.frames_today_count(yest) >= 2:
                        threading.Thread(target=self._build_final, args=(yest,), daemon=True, name="v12-timelapse-daily").start()
            except Exception:
                pass
            self._stop.wait(60.0)


timelapse = TimelapseService()
