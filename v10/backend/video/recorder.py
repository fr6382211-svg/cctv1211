"""Perekam 24 Jam v10 (FFmpeg -c copy langsung dari go2rtc lokal).
Tidak pernah membuka koneksi RTSP langsung ke kamera fisik jika go2rtc aktif,
sehingga kamera EZVIZ hanya melayani 1 sesi saja dan tidak putus-sambung."""
from __future__ import annotations

import functools
import pathlib
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
from ..settings import cfg, find_ffmpeg
from .hub import hub


STALL_SEC = 45.0  # ffmpeg hidup tetapi tidak menulis apa pun selama ini -> mulai ulang


@functools.lru_cache(maxsize=4)
def _supports_hybrid_mp4(ffmpeg_exe: str) -> bool:
    """FFmpeg >= 7.1: segmen tetap bisa diputar walau laptop mati mendadak, lalu dirapikan saat segmen ditutup."""
    try:
        r = subprocess.run([ffmpeg_exe, "-hide_banner", "-h", "muxer=mp4"], capture_output=True, text=True, errors="ignore", timeout=10)
        return "hybrid_fragmented" in r.stdout
    except Exception:
        return False


class Recorder24h:
    def __init__(self, source_fn=None):
        self._source_fn = source_fn or (lambda: hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self.running = False
        self.last_error = ""
        self._audio_copy_fallback_until = 0.0
        self._drop_audio_until = 0.0
        self.audio_denoised = False
        self._last_stderr = ""

    def _out_dir(self) -> pathlib.Path:
        d = cfg.DATA_DIR / "rekaman"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _enforce_min_free(self):
        try:
            out_dir = self._out_dir()
            du = shutil.disk_usage(str(out_dir))
            free_gb = du.free / (1024 ** 3)
            if free_gb >= cfg.MIN_FREE_GB and not cfg.RECORDING_RETENTION_ENABLED:
                return
            files = sorted(out_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
            if free_gb >= cfg.MIN_FREE_GB:
                cutoff = time.time() - cfg.RETENTION_DAYS * 86400
                for fp in files[:-2]:
                    try:
                        if fp.stat().st_mtime < cutoff:
                            fp.unlink()
                    except OSError:  # sedang diputar/diunggah: lewati, coba lagi nanti
                        pass
                return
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
            # Audio kamera (G.711) tidak bisa disalin mentah ke MP4: ubah ke AAC, atau buang bila itu pun gagal.
            cmd.extend(["-an"] if time.time() < self._drop_audio_until else ["-c:a", "aac", "-b:a", "64k", "-ac", "1"])
        if _supports_hybrid_mp4(cmd[0]):
            cmd.extend(["-segment_format_options", "movflags=+hybrid_fragmented"])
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
        self._end_proc()
        self.running = False

    def _end_proc(self):
        """Tutup ffmpeg lewat 'q' agar segmen MP4 terakhir ditutup rapi (terminate di Windows = kill, file rusak)."""
        proc = self._proc
        if not proc or proc.poll() is not None:
            return
        try:
            if proc.stdin:
                proc.stdin.write("q")
                proc.stdin.flush()
            proc.wait(timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            proc.kill()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    def _drain_stderr(self, proc: subprocess.Popen):
        # Wajib dibaca terus: bila pipa penuh, ffmpeg berhenti merekam tanpa mati.
        for line in proc.stderr or ():
            if line.strip():
                self._last_stderr = line.strip()[:200]

    def _written_bytes(self) -> tuple[str, int]:
        newest = max(self._out_dir().glob("*.mp4"), key=lambda p: p.name, default=None)
        try:
            return (newest.name, newest.stat().st_size) if newest else ("", 0)
        except OSError:
            return "", 0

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
                self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="ignore")
                self._last_stderr = ""
                threading.Thread(target=self._drain_stderr, args=(self._proc,), daemon=True, name="v10-recorder-log").start()
                self.running = True
                self.last_error = ""
                t_start = last_growth = time.time()
                last_size = self._written_bytes()
                wrote = stalled = False
                while not self._stop.is_set():
                    if self._proc.poll() is not None:
                        break
                    self._enforce_min_free()
                    cur = self._written_bytes()
                    if cur != last_size:
                        last_size, last_growth, wrote = cur, time.time(), True
                    elif time.time() - last_growth > STALL_SEC:
                        stalled = True
                        self._end_proc()
                        break
                    self._stop.wait(5.0)
                self.running = False
                ran = time.time() - t_start
                if stalled:
                    self.last_error = "Rekaman macet (tidak ada data baru), perekam dimulai ulang"
                elif not self._stop.is_set():
                    self.last_error = self._last_stderr or "FFmpeg berhenti"
                if not wrote and ran < 15.0 and not self._stop.is_set():
                    # Langsung gagal: kemungkinan besar audionya. Turunkan bertahap: filter -> AAC polos -> tanpa audio.
                    if self.audio_denoised:
                        self._audio_copy_fallback_until = time.time() + 600.0
                    else:
                        self._drop_audio_until = time.time() + 600.0
                backoff = 3.0 if ran > 30.0 else min(30.0, backoff * 1.8)
            except Exception as e:
                self.running = False
                self.last_error = str(e)
                backoff = min(30.0, backoff * 1.8)
            self._stop.wait(backoff)


recorder = Recorder24h()
