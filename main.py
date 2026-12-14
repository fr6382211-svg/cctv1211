"""Pengawas: menjalankan setup awal (jika perlu), lalu menjalankan recorder, detector, dan website."""
import ctypes
import ctypes.wintypes as wintypes
import importlib
import os
import shutil
import socket
import subprocess
import sys
import time
import config as C

SERVICES = {
    "recorder": [sys.executable, "recorder.py"],
    "detector": [sys.executable, "detector.py"],
    "website": [
        sys.executable, "-m", "uvicorn", "server:app",
        "--host", "0.0.0.0", "--port", str(C.WEB_PORT),
        "--no-use-colors", "--log-level", "warning",
    ],
}


def _enable_windows_ansi():
    """Aktifkan dukungan warna ANSI di terminal Windows 10/11 agar tidak muncul kode mentah."""
    if os.name != "nt":
        return
    try:
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = wintypes.DWORD()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def _create_windows_job():
    """Buat Windows Job Object agar seluruh anak proses (termasuk ffmpeg) ikut mati saat main.py berhenti."""
    if os.name != "nt":
        return None
    try:
        k32 = ctypes.windll.kernel32

        class BASIC(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
                ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO(ctypes.Structure):
            _fields_ = [("ReadOperationCount", ctypes.c_uint64), ("WriteOperationCount", ctypes.c_uint64),
                        ("OtherOperationCount", ctypes.c_uint64), ("ReadTransferCount", ctypes.c_uint64),
                        ("WriteTransferCount", ctypes.c_uint64), ("OtherTransferCount", ctypes.c_uint64)]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            k32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _assign_job(job, proc):
    if job and os.name == "nt":
        try:
            ctypes.windll.kernel32.AssignProcessToJobObject(job, int(proc._handle))
        except Exception:
            pass


def _kill_tree(proc):
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            proc.kill()


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def _stop_old_instance():
    pid_file = C.DATA / "main.pid"
    if not pid_file.is_file():
        return
    try:
        old_pid = int(pid_file.read_text().strip())
    except Exception:
        return
    if old_pid == os.getpid() or old_pid <= 0:
        return
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {old_pid}", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True)
        if "python" in (r.stdout or "").lower():
            print(f"[pengawas] Menutup instance CCTV sebelumnya (PID {old_pid})...", flush=True)
            subprocess.run(["taskkill", "/PID", str(old_pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.2)


def _pick_port(preferred: int) -> int:
    if _port_free(preferred):
        return preferred
    _stop_old_instance()
    if _port_free(preferred):
        return preferred
    for cand in range(preferred + 1, min(65535, preferred + 20)):
        if _port_free(cand):
            print(f"[pengawas] Port {preferred} sedang dipakai aplikasi lain, website dipindah ke port {cand}.", flush=True)
            return cand
    return preferred


def _print_urls(port: int):
    print("\n[pengawas] Dashboard CCTV aktif di:", flush=True)
    for ip in C.lan_ips():
        print(f"  -> http://{ip}:{port}  (Wi-Fi Lokal)", flush=True)
    ts_ip = C.tailscale_ip()
    if ts_ip:
        print(f"  -> http://{ts_ip}:{port}  (Tailscale / Luar Rumah)", flush=True)
    print(f"  -> http://127.0.0.1:{port}\n", flush=True)


if __name__ == "__main__":
    _enable_windows_ansi()
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg tidak ditemukan! Klik dua kali install.bat (saat ada internet) untuk memasang FFmpeg otomatis.")

    active_port = _pick_port(C.WEB_PORT)

    if not C.is_configured():
        import setup_web
        setup_web.run_setup(port=active_port)
        importlib.reload(C)
        if not C.is_configured():
            raise SystemExit("Konfigurasi belum selesai. Jalankan ulang untuk melanjutkan setup.")
        for _ in range(25):
            if _port_free(active_port):
                break
            time.sleep(0.15)
        active_port = _pick_port(C.WEB_PORT if C.WEB_PORT != active_port and _port_free(C.WEB_PORT) else active_port)

    pid_file = C.DATA / "main.pid"
    pid_file.write_text(str(os.getpid()))

    wcmd = SERVICES["website"]
    wcmd[wcmd.index("--port") + 1] = str(active_port)
    if C.ENABLE_TUNNEL:
        SERVICES["tunnel"] = [sys.executable, "tunnel.py", str(active_port)]
    if C.ENABLE_WEBRTC and (shutil.which("go2rtc") or (C.BASE_DIR / "go2rtc.exe").is_file() or (C.BASE_DIR / "go2rtc").is_file()):
        SERVICES["rtc"] = [sys.executable, "rtc_stream.py"]
    _print_urls(active_port)
    job = _create_windows_job()
    procs, started_at, backoff, next_try = {}, {}, {}, {}

    try:
        while True:
            now = time.time()
            for name, cmd in SERVICES.items():
                p = procs.get(name)
                if p is None or p.poll() is not None:
                    if p is not None and name not in next_try:
                        uptime = now - started_at.get(name, now)
                        wait_s = 5 if uptime >= 30 else min(60, max(5, backoff.get(name, 2) * 2))
                        backoff[name] = 0 if uptime >= 30 else wait_s
                        next_try[name] = now + wait_s
                        print(f"[pengawas] {name} berhenti (kode {p.returncode}), menyalakan ulang dalam {wait_s}d...", flush=True)
                        continue
                    if now < next_try.get(name, 0):
                        continue
                    next_try.pop(name, None)
                    p_new = subprocess.Popen(cmd, cwd=str(C.BASE_DIR))
                    _assign_job(job, p_new)
                    procs[name] = p_new
                    started_at[name] = now
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs.values():
            _kill_tree(p)
        pid_file.unlink(missing_ok=True)
        if job and os.name == "nt":
            ctypes.windll.kernel32.CloseHandle(job)
