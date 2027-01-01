"""Direct Cloudflare Tunnel v11 (Tanpa Vercel).
Membuat URL HTTPS publik langsung ke laptop server rumah (http://127.0.0.1:8000)
memakai cloudflared.exe (diunduh otomatis oleh Python jika belum terpasang)."""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from ..settings import BASE_DIR, IS_VERCEL, atomic_write, cfg

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


class TunnelService:
    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.public_url: str = cfg.PUBLIC_TUNNEL_URL or ""
        self.running: bool = False
        self.last_error: str = ""

    def find_binary(self) -> str:
        found = shutil.which("cloudflared")
        if found:
            return found
        for p in (BASE_DIR / "cloudflared.exe", BASE_DIR / "cloudflared", cfg.DATA_DIR / "cloudflared.exe"):
            if p.is_file():
                return str(p)
        return ""

    def ensure_binary(self) -> str:
        exe = self.find_binary()
        if exe or IS_VERCEL:
            return exe
        try:
            url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
            req = urllib.request.Request(url, headers={"User-Agent": "CCTVSatpam-v11"})
            dst = BASE_DIR / "cloudflared.exe"
            with urllib.request.urlopen(req, timeout=45.0) as r:
                atomic_write(dst, r.read())
            print("[v11] cloudflared.exe berhasil diunduh otomatis!", flush=True)
            return str(dst)
        except Exception as e:
            self.last_error = f"cloudflared download gagal: {e}"
            return ""

    def get_url(self) -> str:
        if self.public_url:
            return self.public_url
        p = cfg.DATA_DIR / "v10_tunnel_url.txt"
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8").strip()
            except OSError:
                pass
        return cfg.PUBLIC_TUNNEL_URL or ""

    def status(self) -> dict:
        return {
            "enabled": bool(cfg.ENABLE_TUNNEL),
            "running": self.running,
            "url": self.get_url(),
            "binary_ready": bool(self.find_binary()),
            "last_error": self.last_error,
        }

    def start(self):
        if IS_VERCEL or not cfg.ENABLE_TUNNEL:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v11-tunnel")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self.running = False

    def _forget_url(self):
        """Link trycloudflare berubah setiap kali tunnel menyala; link lama jangan ditawarkan lagi."""
        self.public_url = ""
        try:
            (cfg.DATA_DIR / "v10_tunnel_url.txt").unlink(missing_ok=True)
        except OSError:
            pass

    def _loop(self):
        while not self._stop.is_set():
            if not cfg.ENABLE_TUNNEL:
                self.running = False
                self._stop.wait(10.0)
                continue
            exe = self.ensure_binary()
            if not exe:
                self.running = False
                self._stop.wait(30.0)
                continue
            if cfg.CLOUDFLARE_TUNNEL_TOKEN:
                cmd = [exe, "tunnel", "--no-autoupdate", "run", "--token", cfg.CLOUDFLARE_TUNNEL_TOKEN]
            else:
                cmd = [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{cfg.V10_PORT}"]
            try:
                self._forget_url()
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                )
                self.running = True
                self.last_error = ""
                if self._proc.stdout:
                    for line in self._proc.stdout:
                        if self._stop.is_set():
                            break
                        m = _URL_RE.search(line)
                        if m:
                            url = m.group(0).strip()
                            if url != self.public_url:
                                self.public_url = url
                                try:
                                    atomic_write(cfg.DATA_DIR / "v10_tunnel_url.txt", url.encode("utf-8"))
                                except Exception:
                                    pass
                                print(f"[v11-tunnel] Direct URL aktif (tanpa Vercel): {url}", flush=True)
                                try:
                                    from . import notifier
                                    notifier.send_telegram_text(
                                        f"🌐 Link Luar Rumah (4G/5G) CCTV Satpam Aktif:\n{url}\n\n"
                                        "Tempel link ini ke kolom 'Server Luar Rumah' di APK jika Anda berada di luar Wi-Fi rumah."
                                    )
                                except Exception:
                                    pass
                self._proc.wait()
            except Exception as e:
                self.last_error = str(e)
            self.running = False
            self._forget_url()
            self._stop.wait(8.0)


tunnel = TunnelService()
