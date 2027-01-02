"""Pengawas: proses kecil yang menjaga server tetap hidup tanpa bantuan siapa pun.

- server mati atau macet -> dinyalakan lagi
- versi baru gagal menyala -> kembali ke versi sebelumnya
- sistem baru sama sekali tidak bisa menyala -> sistem lama (v10.backend) dijalankan sebagai cadangan
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from .core import DATA, HOME, NO_WINDOW, WINDOWS, atomic_write, cfg, log, make_room, setup_logging

RESTART, UPDATE = 10, 11          # kode keluar server yang berarti "nyalakan lagi" dan "ada versi baru"
GRACE = float(os.getenv("SATPAM_GRACE") or 120)
LEGACY_HOURS = 12
SEBELUMNYA = "df9cb2d6026785b2d5eaa8caeda24190375b77cc153ac88f2c6973b6cec8f70a"   # versi 23, dipakai bila versi ini sama sekali tidak bisa menyala
STATE = DATA / "release.json"
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def load_state() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(**kw):
    atomic_write(STATE, json.dumps({**load_state(), **kw}).encode())


def note_state(**kw) -> bool:
    """Catat keadaan. Disk penuh atau file yang sedang ditahan tidak boleh mematikan pengawas."""
    try:
        save_state(**kw)
        return True
    except OSError as e:
        log.error("Keadaan versi belum bisa dicatat: %s", e)
        return False


def valid_sha(sha: str) -> bool:
    """Nomor versi GitHub: 40 huruf, atau 64 huruf pada repo yang memakai SHA-256 seperti repo ini."""
    return bool(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha or ""))


def release_dir(sha: str) -> pathlib.Path:
    return DATA / "releases" / sha[:16]   # pendek, karena Windows membatasi panjang alamat file


def release_root(sha: str) -> pathlib.Path | None:
    """Folder versi yang diunduh; None berarti versi bawaan di folder v10."""
    if not valid_sha(sha):
        return None
    p = release_dir(sha)
    return p if (p / "v10" / "satpam" / "app.py").is_file() else None


def choose() -> tuple[str, pathlib.Path]:
    st = load_state()
    for key in ("current", "good"):
        sha = st.get(key, "")
        root = release_root(sha)
        if root and sha not in st.get("bad", []):
            return sha, root
    return "", HOME


def healthy(port: int) -> bool:
    try:
        with _direct.open(f"http://127.0.0.1:{port}/healthz", timeout=8) as r:
            return bool(json.load(r).get("ok"))
    except Exception:
        return False


def kill_tree(p: subprocess.Popen):
    if p.poll() is None:
        try:
            if WINDOWS:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=NO_WINDOW, timeout=20)
            else:
                os.killpg(p.pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            p.kill()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        pass


def kill_orphans():
    """ffmpeg/go2rtc yang tertinggal dari server yang mati mendadak masih memegang kamera dan port."""
    f = DATA / "pids.json"
    try:
        pids = json.loads(f.read_text())
    except (OSError, ValueError):
        return
    for pid in pids:
        try:
            if WINDOWS:
                out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=NO_WINDOW, timeout=15).stdout
                if re.search(r"ffmpeg|go2rtc|cloudflared", out, re.I):
                    subprocess.run(["taskkill", "/F", "/PID", str(int(pid))], capture_output=True, creationflags=NO_WINDOW, timeout=15)
            elif re.search(r"ffmpeg|go2rtc|cloudflared", pathlib.Path(f"/proc/{int(pid)}/comm").read_text()):
                os.kill(int(pid), signal.SIGKILL)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    try:
        f.unlink(missing_ok=True)
    except OSError:
        pass


class Supervisor:
    def __init__(self):
        self.stop = threading.Event()
        self.child: subprocess.Popen | None = None
        self.port = cfg.web_port + 10
        self.never, self.crashed, self.pause = 0, 0, 2.0
        self.rest = 15.0

    def spawn(self, args: list[str], cwd: pathlib.Path) -> subprocess.Popen:
        env = {**os.environ, "SATPAM_HOME": str(HOME), "PYTHONPATH": str(cwd), "PYTHONUTF8": "1", "SATPAM_SUPERVISED": "1", "SATPAM_PIPA": "1"}
        try:
            out = open(DATA / "server-keluaran.log", "ab")
        except OSError:
            out = open(os.devnull, "ab")
        try:
            if out.tell() > 3_000_000:
                out.truncate(0)
            return subprocess.Popen([sys.executable, "-m", *args], cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out, stderr=out,
                                    creationflags=NO_WINDOW, start_new_session=not WINDOWS)
        finally:
            out.close()

    def run_once(self, sha: str, root: pathlib.Path) -> str:
        """Jalankan server sampai berhenti. Hasil: restart | update | crash | never | stop."""
        kill_orphans()
        make_room(DATA)
        cfg.load()  # port bisa saja baru diganti dari aplikasi
        self.port = cfg.web_port + 10
        p = self.child = self.spawn(["v10.satpam.app"], root)
        began, good, misses = time.time(), 0.0, 0
        try:
            while True:
                if self.stop.wait(2 if not good else 10):
                    return "stop"
                code = p.poll()
                if code is not None:
                    return {RESTART: "restart", UPDATE: "update"}.get(code, "crash" if good else "never")
                if healthy(self.port):
                    misses = 0
                    if not good:
                        good = time.time()
                        log.info("Server sehat (%s, %.0f detik)", sha[:7] or "bawaan", good - began)
                        self.greet()
                    if sha and time.time() - good > 45 and load_state().get("good") != sha:
                        if note_state(good=sha):
                            self.cleanup()
                elif not good and time.time() - began > GRACE:
                    return "never"
                elif good:
                    misses += 1
                    if misses >= 4:
                        log.error("Server macet, dimulai ulang")
                        return "crash"
        finally:
            kill_tree(p)

    def greet(self):
        """Pertama kali menyala, tampilkan layar laptop supaya HP bisa dipasangkan tanpa mengetik."""
        mark = DATA / "layar-dibuka"
        from .siren import session_zero
        if not mark.exists() and WINDOWS and not session_zero():
            try:
                mark.touch()
                webbrowser.open(f"http://127.0.0.1:{self.port}/")
            except OSError:
                pass

    @staticmethod
    def cleanup():
        """Sisakan dua versi terakhir."""
        import shutil
        st = load_state()
        def age(p: pathlib.Path) -> float:
            try:
                return p.stat().st_mtime
            except OSError:
                return 0.0
        rels = sorted((DATA / "releases").glob("*"), key=age, reverse=True)
        for p in rels[2:]:
            if p.is_dir() and p.name not in [str(st.get(k) or "")[:16] for k in ("good", "current", "previous")]:
                shutil.rmtree(p, ignore_errors=True)

    def legacy(self):
        log.error("Sistem baru tidak bisa menyala. Sistem lama dijalankan sebagai cadangan.")
        try:
            from .alerts import tg
            if cfg.telegram_token and cfg.telegram_chat:
                tg("sendMessage", chat_id=cfg.telegram_chat.split(",")[0], text="⚠️ Sistem CCTV baru gagal menyala. Sistem lama dijalankan sebagai cadangan dan CCTV tetap bekerja.")
        except Exception:
            pass
        until = time.time() + LEGACY_HOURS * 3600
        while not self.stop.is_set() and time.time() < until:
            p = self.child = self.spawn(["v10.backend.main", "--lama"], HOME)
            try:
                while p.poll() is None and time.time() < until and not self.stop.wait(5):
                    pass
            finally:
                kill_tree(p)
            self.stop.wait(5)

    @staticmethod
    def step_back() -> bool:
        """Folder v10 berisi versi yang gagal menyala, misalnya sesudah klik .bat: ambil versi 23 dari GitHub."""
        st = load_state()
        if SEBELUMNYA in st.get("bad", []):
            return False
        try:
            if not release_root(SEBELUMNYA):
                from .updater import install
                install(SEBELUMNYA)
            save_state(current=SEBELUMNYA, good="", announce="", failed=st.get("baseline", ""), bad=[*st.get("bad", []), *filter(None, [st.get("baseline")])][-20:])
            log.error("Versi ini tidak bisa menyala, kembali ke versi 23")
            return True
        except Exception as e:
            log.error("Versi 23 tidak bisa disiapkan: %s", e)
            return False

    def loop(self):
        """Apa pun yang terjadi pengawas tidak boleh ikut berhenti, karena tidak ada lagi yang menyalakan CCTV sesudahnya."""
        while not self.stop.is_set():
            try:
                return self._loop()
            except Exception:
                log.exception("Pengawas bermasalah, dicoba lagi")
                if self.child:
                    kill_tree(self.child)
                self.stop.wait(self.rest)

    def _loop(self):
        while not self.stop.is_set():
            sha, root = choose()
            began = time.time()
            why = self.run_once(sha, root)
            log.info("Server berhenti: %s", why)
            if why == "stop":
                return
            if why in ("restart", "update"):
                self.never, self.crashed, self.pause = 0, 0, 2.0
                continue
            self.never = self.never + 1 if why == "never" else 0
            self.crashed = self.crashed + 1 if why == "crash" else self.crashed
            if sha and load_state().get("good") != sha and (self.never >= 2 or self.crashed >= 2):      # satu kali jatuh bisa kebetulan, dua kali tidak
                st = load_state()
                save_state(current=st.get("good", ""), bad=[*st.get("bad", []), sha][-20:], failed=sha)
                log.error("Versi %s gagal, kembali ke versi sebelumnya", sha[:7])
                self.never, self.crashed, self.pause = 0, 0, 2.0
                continue
            if self.never >= 3:
                if sha != SEBELUMNYA and self.step_back():
                    self.never, self.pause = 0, 2.0
                    continue
                self.legacy()
                self.never = 0
            self.pause = 2.0 if time.time() - began > 300 else min(60, self.pause * 2)
            self.stop.wait(self.pause)


def single_instance():
    """Kunci berkas: lepas sendiri saat proses mati dan tidak terpengaruh bila port aplikasi diganti."""
    f = open(DATA / "pengawas.lock", "a+b")
    try:
        if WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def main():
    lock = single_instance()
    if not lock:
        # Sudah menyala sejak laptop hidup: cukup buka layar laptop.
        from .siren import session_zero
        if WINDOWS and not session_zero():
            webbrowser.open(f"http://127.0.0.1:{cfg.web_port + 10}/")
        print("Server CCTV sudah menyala.")
        return
    setup_logging("pengawas")
    if WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # jangan tidur
    sup = Supervisor()
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: sup.stop.set())
    log.info("Pengawas menyala")
    try:
        sup.loop()
    finally:
        kill_orphans()
        lock.close()


if __name__ == "__main__":
    main()
