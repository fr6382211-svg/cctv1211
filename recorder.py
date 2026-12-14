"""Rekam 24 jam + hapus otomatis + pengawas (watchdog) & pemulihan IP kamera otomatis."""
import json
import re
import shutil
import subprocess
import threading
import time
import cam_net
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
                    print("[perekam] hapus (lewat retensi):", f.name, flush=True)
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
                print("[perekam] hapus (disk hampir penuh):", p.name, flush=True)
            except OSError:
                continue


def cleanup_loop():
    while True:
        try:
            cleanup_once()
        except Exception as e:
            print("[perekam] cleanup error:", e, flush=True)
        time.sleep(300)


def newest_rekaman_state():
    newest_m, newest_s = 0.0, 0
    for f in (C.DATA / "rekaman").glob("*.mp4"):
        st = _safe_stat(f)
        if st is not None and st.st_mtime >= newest_m:
            newest_m, newest_s = st.st_mtime, st.st_size
    return newest_m, newest_s


def write_rec_status(active: bool, error: str = ""):
    try:
        C.atomic_write(
            C.DATA / "rec_status.json",
            json.dumps({"ts": time.time(), "recording": active, "error": cam_net.mask_rtsp(error)}).encode("utf-8"),
        )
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
                return [opt, "10000000"]
    except Exception:
        pass
    return []


def _drain_stderr(pipe, box: dict):
    try:
        for line in pipe:
            s = line.strip()
            if s:
                box["last"] = cam_net.mask_rtsp(s)
    except Exception:
        pass


def record_forever():
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg tidak ditemukan. Jalankan install.bat terlebih dahulu.")
    timeout_opt = _rtsp_timeout_opt()
    out = (C.DATA / "rekaman" / "%Y-%m-%d_%H-%M-%S.mp4").as_posix()
    fail_streak = 0
    last_log_msg = ""
    last_log_ts = 0.0

    while True:
        C.reload_settings()
        rtsp_url = C.RTSP
        info = cam_net.parse_rtsp(rtsp_url)
        if not info["valid"]:
            write_rec_status(False, "RTSP_URL belum diatur atau format salah")
            time.sleep(10)
            continue

        # Cek TCP cepat sebelum memanggil FFmpeg (hindari spam error -138 setiap 10 detik)
        if not cam_net.tcp_reachable(info["host"], info["port"], timeout=2.5):
            fail_streak += 1
            msg = f"Kamera {info['host']}:{info['port']} tidak merespons (cek listrik/Wi-Fi/IP kamera)"
            write_rec_status(False, msg)
            cam_net.write_diag("recorder", False, msg, rtsp_url)
            now = time.time()
            if msg != last_log_msg or now - last_log_ts >= 30:
                print(f"[perekam] {msg}", flush=True)
                last_log_msg, last_log_ts = msg, now
            if fail_streak >= 2:
                healed = cam_net.auto_heal_camera_ip(rtsp_url)
                if healed:
                    fail_streak = 0
                    continue
            time.sleep(min(20, 5 + fail_streak * 3))
            continue

        # Pilih transport: default TCP, fallback ke UDP bila mode auto & TCP gagal berulang
        if C.RTSP_TRANSPORT in ("tcp", "udp"):
            transport = C.RTSP_TRANSPORT
        else:
            transport = "udp" if (fail_streak >= 2 and fail_streak % 2 == 0) else "tcp"

        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", transport, *timeout_opt, "-i", rtsp_url,
            "-map", "0:v:0", "-c:v", "copy", "-an",
            "-f", "segment", "-segment_time", str(C.SEGMENT_SECONDS),
            "-strftime", "1", "-reset_timestamps", "1", "-segment_format", "mp4",
            # fragmented MP4: kalau listrik padam, rekaman terakhir tetap bisa diputar
            "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof",
            out,
        ]
        print(f"[perekam] Mulai merekam 24 jam ({info['host']}:{info['port']}{info['path']} via {transport.upper()})...", flush=True)
        err_box = {"last": ""}
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="ignore")
        threading.Thread(target=_drain_stderr, args=(p.stderr, err_box), daemon=True).start()

        started = time.time()
        last_m, last_s = newest_rekaman_state()
        last_progress = started
        had_progress = False
        url_changed = False

        while p.poll() is None:
            time.sleep(5)
            now = time.time()
            cur_m, cur_s = newest_rekaman_state()
            if cur_m > last_m or cur_s != last_s:
                last_m, last_s = cur_m, cur_s
                last_progress = now
                if not had_progress:
                    had_progress = True
                    fail_streak = 0
                    cam_net.write_diag("recorder", True, f"Merekam 24 jam aktif ({info['host']})", rtsp_url)
            stalled = (now - started > 90) and (now - last_progress > 90)
            write_rec_status(not stalled and (had_progress or now - started < 25))
            if stalled:
                print("[perekam] Aliran rekaman macet >90 detik, menyambung ulang...", flush=True)
                p.kill()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                break
            # Muat ulang jika RTSP_URL diganti lewat aplikasi/auto-heal
            C.reload_settings()
            if C.RTSP and C.RTSP != rtsp_url:
                print("[perekam] Alamat kamera diperbarui, beralih ke kamera baru...", flush=True)
                url_changed = True
                p.terminate()
                try:
                    p.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    p.kill()
                break

        if url_changed:
            fail_streak = 0
            continue

        if had_progress:
            fail_streak = 0
            wait_s = 5
            reason = err_box["last"] or "Aliran kamera terputus sementara"
        else:
            fail_streak += 1
            wait_s = min(20, 5 + fail_streak * 3)
            reason = err_box["last"] or "Gagal membuka aliran RTSP kamera"
            cam_net.write_diag("recorder", False, reason, rtsp_url)

        write_rec_status(False, reason)
        print(f"[perekam] Berhenti ({reason}). Coba lagi dalam {wait_s} detik...", flush=True)
        time.sleep(wait_s)


def _record_extra_camera(cam_id: str, rtsp_url: str, stop_ev: threading.Event, timeout_opt: list[str]):
    """Rekam 24 jam kamera tambahan ke data/rekaman/{cam_id}_YYYY-MM-DD_HH-MM-SS.mp4."""
    out = (C.DATA / "rekaman" / f"{cam_id}_%Y-%m-%d_%H-%M-%S.mp4").as_posix()
    info = cam_net.parse_rtsp(rtsp_url)
    fail_streak = 0
    while not stop_ev.is_set():
        if not info["valid"] or not cam_net.tcp_reachable(info["host"], info["port"], timeout=2.5):
            fail_streak += 1
            stop_ev.wait(min(20, 6 + fail_streak * 2))
            continue
        transport = "tcp" if C.RTSP_TRANSPORT != "udp" else "udp"
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-rtsp_transport", transport, *timeout_opt, "-i", rtsp_url,
            "-map", "0:v:0", "-c:v", "copy", "-an",
            "-f", "segment", "-segment_time", str(C.SEGMENT_SECONDS),
            "-strftime", "1", "-reset_timestamps", "1", "-segment_format", "mp4",
            "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof",
            out,
        ]
        print(f"[perekam:{cam_id}] Mulai merekam 24 jam ({info['host']}:{info['port']})...", flush=True)
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while p.poll() is None and not stop_ev.is_set():
            stop_ev.wait(4)
        if stop_ev.is_set() and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
            break
        fail_streak = min(fail_streak + 1, 6)
        stop_ev.wait(8)


def extra_recorders_manager():
    """Pantau data/cameras.json dan jalankan perekam 24 jam untuk kamera tambahan (maks 3)."""
    import cameras_cfg
    timeout_opt = _rtsp_timeout_opt()
    workers: dict[str, tuple[str, threading.Event]] = {}
    while True:
        try:
            cams = cameras_cfg.list_cameras(include_secrets=True)
            desired = {
                c["id"]: c.get("rtsp_url", "")
                for c in cams
                if not c.get("primary") and c.get("enabled", True) and c.get("rtsp_url")
            }
            for cid in list(workers.keys()):
                old_url, ev = workers[cid]
                if cid not in desired or desired[cid] != old_url:
                    ev.set()
                    workers.pop(cid, None)
            for cid, url in desired.items():
                if cid not in workers:
                    ev = threading.Event()
                    t = threading.Thread(target=_record_extra_camera, args=(cid, url, ev, timeout_opt), daemon=True)
                    t.start()
                    workers[cid] = (url, ev)
        except Exception as e:
            print("[perekam] extra manager error:", e, flush=True)
        time.sleep(10)


def gdrive_rekaman_worker():
    """Unggah otomatis segmen rekaman 24 jam yang sudah selesai ke Google One (mode all_with_24h)."""
    import gdrive_backup
    state_p = C.DATA / "gdrive_rekaman_uploaded.json"

    def load_done() -> set[str]:
        try:
            return set(json.loads(state_p.read_text(encoding="utf-8"))[-2000:])
        except Exception:
            return set()

    def save_done(done: set[str]):
        try:
            C.atomic_write(state_p, json.dumps(sorted(done)[-2000:]).encode("utf-8"))
        except OSError:
            pass

    while True:
        try:
            C.reload_settings()
            if C.GDRIVE_BACKUP_MODE == "all_with_24h" and gdrive_backup.is_configured() and gdrive_backup.active_method() == "oauth":
                done = load_done()
                now = time.time()
                files = sorted(
                    (p for p in (C.DATA / "rekaman").glob("*.mp4") if p.name not in done),
                    key=lambda x: x.stat().st_mtime if x.exists() else 0,
                )
                for p in files:
                    st = _safe_stat(p)
                    # Hanya unggah file yang sudah selesai ditulis (tidak diubah >= 25 detik & > 50 KB)
                    if not st or (now - st.st_mtime) < 25 or st.st_size < 50_000:
                        continue
                    ok, msg = gdrive_backup.backup_file(p, subfolder="rekaman", content_type="video/mp4")
                    if ok:
                        done.add(p.name)
                        save_done(done)
                        print(f"[perekam] Backup 24 jam -> Google One OK: {p.name}", flush=True)
                    else:
                        print(f"[perekam] Backup 24 jam -> Google One gagal ({p.name}): {msg}", flush=True)
                        break
        except Exception as e:
            print("[perekam] gdrive 24h worker error:", e, flush=True)
        time.sleep(30)


if __name__ == "__main__":
    threading.Thread(target=cleanup_loop, daemon=True).start()
    threading.Thread(target=extra_recorders_manager, daemon=True).start()
    threading.Thread(target=gdrive_rekaman_worker, daemon=True).start()
    record_forever()
