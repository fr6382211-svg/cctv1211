"""Perekam 24 Jam v10 (FFmpeg -c copy langsung dari go2rtc lokal).
Tidak pernah membuka koneksi RTSP langsung ke kamera fisik jika go2rtc aktif,
sehingga kamera EZVIZ hanya melayani 1 sesi saja dan tidak putus-sambung."""
from __future__ import annotations

import pathlib
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
from ..settings import cfg, find_ffmpeg
from .hub import hub


class Recorder24h:
    def __init__(self, source_fn=None):
        self._source_fn = source_fn or (lambda: hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self.running = False
        self.last_error = ""
        self._audio_copy_fallback_until = 0.0
        self.audio_denoised = False

    def _out_dir(self) -> pathlib.Path:
        d = cfg.DATA_DIR / "rekaman"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _enforce_min_free(self):
        try:
            out_dir = self._out_dir()
            du = shutil.disk_usage(str(out_dir))
            free_gb = du.free / (1024 ** 3)
            if free_gb >= cfg.MIN_FREE_GB:
                return
            files = sorted(out_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
            # Sisakan minimal 2 file terbaru
            for fp in files[:-2]:
                try:
                    fp.unlink()
                except OSError:
                    pass
                if shutil.disk_usage(str(out_dir)).free / (1024 ** 3) >= cfg.MIN_FREE_GB + 0.5:
                    break
        except Exception:
            pass

    def build_cmd(self, src_url: str, ffmpeg_exe: str = "ffmpeg", use_audio_denoise: bool | None = None) -> list[str]:
        from ..services import audio as audio_svc

        out_pat = str(self._out_dir() / "%Y-%m-%d_%H-%M-%S.mp4")
        want_denoise = (
            cfg.AUDIO_DENOISE_RECORD and cfg.AUDIO_DENOISE_LEVEL != "off" and time.time() >= self._audio_copy_fallback_until
            if use_audio_denoise is None
            else bool(use_audio_denoise)
        )
        af = audio_svc.build_denoise_filter(cfg.AUDIO_DENOISE_LEVEL, cfg.AUDIO_GAIN) if want_denoise else ""
        cmd = [
            ffmpeg_exe or "ffmpeg", "-hide_banner", "-loglevel", "warning",
            "-rtsp_transport", "tcp",
            "-i", src_url,
        ]
        if want_denoise and af:
            self.audio_denoised = True
            cmd.extend([
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "64k", "-ar", "24000", "-ac", "1",
                "-af", af,
            ])
        else:
            self.audio_denoised = False
            cmd.extend(["-c", "copy"])
        cmd.extend([
            "-f", "segment",
            "-segment_time", str(cfg.SEGMENT_SECONDS),
            "-strftime", "1",
            "-reset_timestamps", "1",
            out_pat,
        ])
        return cmd

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-recorder")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self.running = False

    def _loop(self):
        backoff = 3.0
        while not self._stop.is_set():
            self._enforce_min_free()
            src = self._source_fn()
            ffmpeg_exe = find_ffmpeg()
            if not src or not ffmpeg_exe:
                self.running = False
                self.last_error = "FFmpeg atau sumber RTSP belum tersedia"
                self._stop.wait(5.0)
                continue
            u = urllib.parse.urlsplit(src)
            if u.hostname:
                try:
                    with socket.create_connection((u.hostname, u.port or 554), timeout=1.8):
                        pass
                except OSError as e:
                    self.running = False
                    self.last_error = f"Menunggu kamera/hub RTSP ({e})"
                    self._stop.wait(5.0)
                    continue
                if u.hostname == "127.0.0.1":
                    stats = hub.stream_stats()
                    if (stats.get("producers") or 0) < 1 and not hub.upstream_reachable(timeout=1.5):
                        self.running = False
                        self.last_error = "Menunggu port RTSP kamera fisik terbuka"
                        self._stop.wait(5.0)
                        continue
            try:
                cmd = self.build_cmd(src, ffmpeg_exe)
                self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="ignore")
                self.running = True
                self.last_error = ""
                t_start = time.time()
                while not self._stop.is_set():
                    if self._proc.poll() is not None:
                        break
                    self._enforce_min_free()
                    self._stop.wait(5.0)
                self.running = False
                ran = time.time() - t_start
                if self.audio_denoised and ran < 8.0:
                    # Kamera mungkin tanpa track audio / gagal filter -> fallback aman ke -c copy 10 menit
                    self._audio_copy_fallback_until = time.time() + 600.0
                    self.last_error = "Beralih sementara ke mode rekaman asli (-c copy)"
                backoff = 3.0 if ran > 30.0 else min(30.0, backoff * 1.8)
            except Exception as e:
                self.running = False
                self.last_error = str(e)
                backoff = min(30.0, backoff * 1.8)
            self._stop.wait(backoff)


recorder = Recorder24h()
