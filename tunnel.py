"""Jembatan otomatis Cloudflare Tunnel: membuka akses HTTPS aman dari Vercel/luar rumah ke server lokal,
lalu mendaftarkan URL tunnel aktif ke Supabase secara berkala."""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import config as C
import supa

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.I)


def find_cloudflared() -> str:
    exe = shutil.which("cloudflared")
    if exe:
        return exe
    for cand in (
        C.BASE_DIR / "cloudflared.exe",
        C.BASE_DIR / "cloudflared",
        pathlib.Path("C:/Program Files (x86)/cloudflared/cloudflared.exe"),
        pathlib.Path("C:/Program Files/cloudflared/cloudflared.exe"),
    ):
        if cand.is_file():
            return str(cand)
    return ""


def _publish_loop(state: dict):
    while True:
        time.sleep(45)
        url = state.get("url", "")
        if url:
            try:
                C.atomic_write(C.DATA / "tunnel_url.txt", url.encode())
            except OSError:
                pass
            supa.publish_tunnel_url(url)


def run_tunnel(local_port: int):
    if not C.ENABLE_TUNNEL:
        print("[tunnel] Dinonaktifkan lewat ENABLE_TUNNEL=0.", flush=True)
        while True:
            time.sleep(3600)

    exe = find_cloudflared()
    if not exe:
        print("[tunnel] cloudflared belum ditemukan (jalankan install.bat untuk mengunduh otomatis).", flush=True)
        while True:
            time.sleep(120)
            exe = find_cloudflared()
            if exe:
                break

    state = {"url": C.PUBLIC_TUNNEL_URL}
    threading.Thread(target=_publish_loop, args=(state,), daemon=True).start()

    while True:
        if C.CLOUDFLARE_TUNNEL_TOKEN:
            cmd = [exe, "tunnel", "--no-autoupdate", "run", "--token", C.CLOUDFLARE_TUNNEL_TOKEN]
            if C.PUBLIC_TUNNEL_URL:
                state["url"] = C.PUBLIC_TUNNEL_URL
                C.atomic_write(C.DATA / "tunnel_url.txt", C.PUBLIC_TUNNEL_URL.encode())
                supa.publish_tunnel_url(C.PUBLIC_TUNNEL_URL)
        else:
            cmd = [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{local_port}"]

        print(f"[tunnel] Menjalankan Cloudflare Tunnel ke port {local_port}...", flush=True)
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="ignore")
        try:
            assert p.stdout is not None
            for line in p.stdout:
                m = URL_RE.search(line)
                if m:
                    url = m.group(0).rstrip("/")
                    state["url"] = url
                    C.atomic_write(C.DATA / "tunnel_url.txt", url.encode())
                    supa.publish_tunnel_url(url)
                    print(f"[tunnel] Aktif & tersambung ke Vercel: {url}", flush=True)
        except Exception as e:
            print("[tunnel] error:", e, flush=True)
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
        print("[tunnel] Terputus, menyambung ulang dalam 10 detik...", flush=True)
        time.sleep(10)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else C.WEB_PORT
    run_tunnel(port)
