"""Pengelola sidecar go2rtc untuk video live WebRTC 30 FPS ultra-rendah latensi (Fase 2)."""
import hashlib
import json
import os
import pathlib
import shutil
import socket
import subprocess
import time
import cameras_cfg
import config as C


def find_go2rtc() -> str:
    found = shutil.which("go2rtc")
    if found:
        return found
    for name in ("go2rtc.exe", "go2rtc"):
        cand = C.BASE_DIR / name
        if cand.is_file():
            return str(cand)
    return ""


def is_running(port: int | None = None) -> bool:
    p = int(port or C.GO2RTC_PORT)
    try:
        with socket.create_connection(("127.0.0.1", p), timeout=0.4):
            return True
    except OSError:
        return False


def _yaml_quote(s: str) -> str:
    return json.dumps(str(s), ensure_ascii=False)


def write_go2rtc_config() -> tuple[pathlib.Path, str]:
    cams = cameras_cfg.list_cameras(include_secrets=True)
    lines = [
        "api:",
        f'  listen: "127.0.0.1:{C.GO2RTC_PORT}"',
        '  origin: "*"',
        "rtsp:",
        '  listen: "127.0.0.1:8554"',
        "webrtc:",
        "  candidates:",
        "    - stun:8555",
        "streams:",
    ]
    stream_count = 0
    for cam in cams:
        if not cam.get("enabled", True):
            continue
        url = str(cam.get("rtsp_url") or "").strip()
        if not url:
            continue
        lines.append(f"  {cam['id']}:")
        lines.append(f"    - {_yaml_quote(url)}")
        stream_count += 1
    if stream_count == 0:
        lines.append("  placeholder: []")
    content = "\n".join(lines) + "\n"
    cfg_path = C.DATA / "go2rtc.yaml"
    C.atomic_write(cfg_path, content.encode("utf-8"))
    sig = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return cfg_path, sig


def _stop_proc(p):
    if p is None or p.poll() is not None:
        return
    try:
        p.terminate()
        p.wait(timeout=3)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass


def run_forever():
    warned = False
    while True:
        exe = find_go2rtc()
        if not exe:
            if not warned:
                print("[webrtc] go2rtc.exe belum terpasang (WebRTC nonaktif, pakai MJPEG/Snapshot). Jalankan install.bat untuk pasang otomatis.", flush=True)
                warned = True
            time.sleep(60)
            continue

        warned = False
        cfg_path, sig = write_go2rtc_config()
        print(f"[webrtc] Menyalakan go2rtc di 127.0.0.1:{C.GO2RTC_PORT}...", flush=True)
        proc = subprocess.Popen(
            [exe, "-c", str(cfg_path)],
            cwd=str(C.BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            while proc.poll() is None:
                time.sleep(5)
                C.reload_settings()
                _, new_sig = write_go2rtc_config()
                if new_sig != sig:
                    print("[webrtc] Daftar kamera berubah, memuat ulang go2rtc...", flush=True)
                    _stop_proc(proc)
                    break
        except KeyboardInterrupt:
            _stop_proc(proc)
            return
        _stop_proc(proc)
        time.sleep(3)


if __name__ == "__main__":
    run_forever()
