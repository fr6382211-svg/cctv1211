"""Rekam 24 jam + hapus otomatis + pengawas (watchdog) kalau rekaman macet."""
import json
import re
import shutil
import subprocess
import threading
import time
import config as C

C.need_rtsp()


def _safe_stat(path):
    try:
        return path.stat()
    except OSError:
        return None


def _unlink_with_thumb(sub, path):
    path.unlink()
    if sub in ("foto", "klip"):
        (C.DATA / "thumb" / f"{sub[0]}_{path.stem}.jpg").unlink(missing_ok=True)


def cleanup_once():
    cutoff = time.time() - C.RETENTION_DAYS * 86400
    for sub in C.SUBDIRS:
        for f in (C.DATA / sub).glob("*"):
            st = _safe_stat(f)
            if st is not None and f.is_file() and st.st_mtime < cutoff:
                try:
                    f.unlink()
                    print("hapus (lewat retensi):", f.name, flush=True)
                except OSError:
                    pass  # sedang dipakai, coba lagi nanti

    # pengaman: disk hampir penuh -> hapus file terlama (rekaman kecuali yg aktif, lalu klip/foto)
    if shutil.disk_usage(C.DATA).free / 1e9 >= C.MIN_FREE_GB:
        return
    for sub, pat, keep_newest in (("rekaman", "*.mp4", True), ("klip", "*.mp4", False), ("foto", "*.jpg", False)):
        candidates = []
        for p in (C.DATA / sub).glob(pat):
            st = _safe_stat(p)
            if st is not None:
                candidates.append((st.st_mtime, p))
        candidates.sort(key=lambda item: item[0])
        if keep_newest and len(candidates) <= 1:
            continue
        limit = len(candidates) - 1 if keep_newest else len(candidates)
        for _, p in candidates[:limit]:
            if shutil.disk_usage(C.DATA).free / 1e9 >= C.MIN_FREE_GB:
                return
            try:
                _unlink_with_thumb(sub, p)
                print("hapus (disk hampir penuh):", p.name, flush=True)
            except OSError:
                continue


def cleanup_loop():
    while True:
        try:
            cleanup_once()
        except Exception as e:
            print("cleanup error:", e, flush=True)
        time.sleep(1800)


def newest_rekaman_state():
    newest_m, newest_s = 0.0, 0
    for f in (C.DATA / "rekaman").glob("*.mp4"):
        st = _safe_stat(f)
        if st is not None and st.st_mtime >= newest_m:
            newest_m, newest_s = st.st_mtime, st.st_size
    return newest_m, newest_s


def write_rec_status(active: bool):
    try:
        C.atomic_write(C.DATA / "rec_status.json", json.dumps({"ts": time.time(), "recording": active}).encode())
    except OSError:
        pass


def _rtsp_timeout_opt() -> list[str]:
    """Pilih opsi timeout RTSP sesuai versi FFmpeg (-timeout di 5+, -stimeout di 4.x)."""
    try:
        out = subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-h", "demuxer=rtsp"],
            stderr=subprocess.STDOUT, text=True, timeout=5,
        )
        for opt in ("-stimeout", "-timeout"):
            if re.search(rf"^\s*{re.escape(opt)}\b", out, re.M):
                return [opt, "15000000"]
    except Exception:
        pass
    return []


def record_forever():
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg tidak ditemukan. Jalankan install.bat terlebih dahulu.")
    out = (C.DATA / "rekaman" / "%Y-%m-%d_%H-%M-%S.mp4").as_posix()
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "warning",
        "-rtsp_transport", "tcp", *_rtsp_timeout_opt(), "-i", C.RTSP,
        "-map", "0:v:0", "-c:v", "copy", "-an",
        "-f", "segment", "-segment_time", str(C.SEGMENT_SECONDS),
        "-strftime", "1", "-reset_timestamps", "1", "-segment_format", "mp4",
        # fragmented MP4: kalau listrik padam, rekaman terakhir tetap bisa diputar
        "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof",
        out,
    ]
    while True:
        print("mulai merekam...", flush=True)
        p = subprocess.Popen(cmd)
        started = time.time()
        last_m, last_s = newest_rekaman_state()
        last_progress = started
        while p.poll() is None:
            time.sleep(5)
            now = time.time()
            cur_m, cur_s = newest_rekaman_state()
            if cur_m > last_m or cur_s != last_s:
                last_m, last_s = cur_m, cur_s
                last_progress = now
            stalled = (now - started > 120) and (now - last_progress > 120)
            write_rec_status(not stalled and (cur_s > 0 or now - started < 30))
            if stalled:
                print("rekaman macet, memulai ulang ffmpeg...", flush=True)
                p.kill()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                break
        write_rec_status(False)
        print("ffmpeg berhenti, coba lagi 10 detik...", flush=True)
        time.sleep(10)


if __name__ == "__main__":
    threading.Thread(target=cleanup_loop, daemon=True).start()
    record_forever()
