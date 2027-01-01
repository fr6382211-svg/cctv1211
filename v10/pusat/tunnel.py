"""Link dari luar rumah lewat Cloudflare Tunnel. Hanya port aplikasi yang dibuka, bukan layar laptop."""
from __future__ import annotations

import re
import subprocess
import threading
import time

from . import alerts
from .camera import download_release
from .core import NO_WINDOW, WINDOWS, cfg, find_tool, log
from .store import db

url = ""
error = ""
proc: subprocess.Popen | None = None


def link() -> str:
    return (cfg.public_url or url).rstrip("/")


def loop(stop: threading.Event):
    global url, error, proc
    pause = 5.0
    while not stop.is_set():
        if not cfg.tunnel:
            stop.wait(10)
            continue
        exe = find_tool("cloudflared")
        if not exe and WINDOWS:
            try:
                exe = download_release("cloudflare/cloudflared", "cloudflared-windows-amd64.exe", "cloudflared.exe")
            except Exception as e:
                error = f"cloudflared belum bisa diunduh: {e}"[:160]
        if not exe:
            error = error or "cloudflared belum terpasang"
            stop.wait(300)
            continue
        args = ["tunnel", "--no-autoupdate"]
        env = None
        if cfg.tunnel_token:
            import os
            args += ["run"]
            env = {**os.environ, "TUNNEL_TOKEN": cfg.tunnel_token}  # tidak lewat baris perintah yang bisa dilihat program lain
        else:
            args += ["--url", f"http://127.0.0.1:{cfg.web_port}"]
        began = time.time()
        proc = subprocess.Popen([exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, creationflags=NO_WINDOW)
        for raw in proc.stdout:
            line = raw.decode(errors="ignore")
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and m[0] != url and "api.trycloudflare" not in m[0]:
                url, error = m[0], ""
                log.info("Link luar rumah siap")
                if db.meta("tunnel") != url:
                    db.set_meta("tunnel", url)
                    alerts.send(f"🌐 Link CCTV dari luar rumah:\n{url}", only="telegram")
            elif " ERR " in line:
                error = line.split(" ERR ", 1)[1].strip()[:160]
            if stop.is_set():
                break
        proc.wait()
        url = ""
        pause = 5.0 if time.time() - began > 600 else min(600, pause * 2)
        stop.wait(pause)
