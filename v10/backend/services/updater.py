"""Layanan Auto-Update 100% Otomatis dari GitHub (CCTV Satpam v18.0).
- Cek commit terbaru GitHub tiap 5 menit (ringan, ~1KB JSON)
- Jika ada update baru: unduh ZIP, verifikasi isi, cadangkan v10 lama, ganti kode tanpa sentuh .env/data/venv,
  restart server secara aman, verifikasi /api/app-version, AUTO-ROLLBACK jika gagal, dan lapor ke Telegram!"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from .. import db
from ..settings import BASE_DIR, IS_VERCEL, cfg


class AutoUpdaterService:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._applying = False
        self.state = {
            "enabled": cfg.AUTO_UPDATE_ENABLED,
            "interval_sec": cfg.AUTO_UPDATE_INTERVAL_SEC,
            "repo": cfg.AUTO_UPDATE_REPO,
            "branch": cfg.AUTO_UPDATE_BRANCH,
            "installed_sha": "",
            "remote_sha": "",
            "remote_msg": "",
            "last_check": "",
            "last_update": "",
            "status": "idle",  # idle | checking | updating | up_to_date | error
            "last_error": "",
            "updates_applied": 0,
        }
        self._load_state()

    def _state_path(self) -> pathlib.Path:
        return cfg.DATA_DIR / "updater_state.json"

    def _load_state(self):
        try:
            p = self._state_path()
            if p.is_file():
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    for k in ("installed_sha", "last_update", "updates_applied"):
                        if k in d:
                            self.state[k] = d[k]
        except Exception:
            pass

    def _save_state(self):
        try:
            cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
            payload = {
                "installed_sha": self.state["installed_sha"],
                "last_update": self.state["last_update"],
                "updates_applied": self.state["updates_applied"],
            }
            self._state_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    def status(self) -> dict:
        with self._lock:
            d = dict(self.state)
        d["enabled"] = bool(cfg.AUTO_UPDATE_ENABLED)
        d["interval_sec"] = int(cfg.AUTO_UPDATE_INTERVAL_SEC)
        d["repo"] = cfg.AUTO_UPDATE_REPO
        d["branch"] = cfg.AUTO_UPDATE_BRANCH
        return d

    def fetch_remote_head(self, http_get_fn=None) -> tuple[bool, str, str]:
        """Ambil SHA & pesan commit terbaru dari GitHub API."""
        url = f"https://api.github.com/repos/{cfg.AUTO_UPDATE_REPO}/commits/{cfg.AUTO_UPDATE_BRANCH}"
        try:
            if http_get_fn is not None:
                data = http_get_fn(url)
            else:
                req = urllib.request.Request(
                    url,
                    headers={
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "CCTVSatpam-AutoUpdater/18.0",
                    },
                )
                with urllib.request.urlopen(req, timeout=12.0) as r:
                    data = json.loads(r.read().decode("utf-8", "ignore"))
            sha = str(data.get("sha") or "").strip()
            msg = str(((data.get("commit") or {}).get("message") or "")).splitlines()[0][:140]
            if not sha:
                return False, "", "SHA commit kosong dari GitHub"
            return True, sha, msg
        except Exception as e:
            return False, "", str(e)[:180]

    def _build_swapper_script(self, extracted_v10: pathlib.Path, new_sha: str, commit_msg: str) -> pathlib.Path:
        """Tulis skrip PowerShell terpisah untuk mengganti folder v10 secara aman dengan auto-rollback."""
        tmp = pathlib.Path(tempfile.gettempdir())
        script_p = tmp / "cctv_v18_apply_update.ps1"
        proj = str(BASE_DIR).replace("'", "''")
        src_v10 = str(extracted_v10).replace("'", "''")
        backup_v10 = str(tmp / "cctv_v10_rollback_bak").replace("'", "''")
        tg_tok = (cfg.TELEGRAM_TOKEN or "").replace("'", "''")
        tg_cid = (cfg.TELEGRAM_CHAT_ID or "").replace("'", "''")
        short_sha = new_sha[:7]
        # Pesan commit berasal dari luar: sisakan karakter biasa saja, lalu dipakai di string PowerShell berkutip tunggal.
        safe_msg = re.sub(r"[^A-Za-z0-9 .,:;()/+_-]+", " ", commit_msg or "Update terbaru").strip()[:110]

        ps = f"""$ErrorActionPreference = 'Stop'
$proj = '{proj}'
$srcV10 = '{src_v10}'
$dstV10 = Join-Path $proj 'v10'
$bakV10 = '{backup_v10}'

function Send-Tg($txt) {{
  if ('{tg_tok}' -and '{tg_cid}') {{
    try {{
      $body = @{{ chat_id = '{tg_cid}'; text = $txt }} | ConvertTo-Json -Compress
      Invoke-RestMethod -Uri 'https://api.telegram.org/bot{tg_tok}/sendMessage' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 10 | Out-Null
    }} catch {{}}
  }}
}}

Start-Sleep -Seconds 2
# 1. Cadangkan v10 lama untuk auto-rollback
if (Test-Path $bakV10) {{ Remove-Item $bakV10 -Recurse -Force -ErrorAction SilentlyContinue }}
if (Test-Path $dstV10) {{ Copy-Item -Path $dstV10 -Destination $bakV10 -Recurse -Force }}

# 2. Hentikan proses v10, go2rtc & pemilik port {cfg.V10_PORT} secara bersih
Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match 'v10\\.backend|go2rtc' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}
try {{
  Get-NetTCPConnection -LocalPort {cfg.V10_PORT} -State Listen -ErrorAction SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }}
}} catch {{}}
for ($w = 0; $w -lt 10; $w++) {{
  Start-Sleep -Seconds 1
  $busy = $false
  try {{ $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', {cfg.V10_PORT}); $c.Close(); $busy = $true }} catch {{}}
  if (-not $busy) {{ break }}
}}

# 3. Salin isi folder v10 baru langsung ke $dstV10 (.env, data, dan venv TIDAK disentuh) & bersihkan __pycache__
try {{
  if (-not (Test-Path $dstV10)) {{ New-Item -ItemType Directory -Path $dstV10 -Force | Out-Null }}
  Copy-Item -Path (Join-Path $srcV10 '*') -Destination $dstV10 -Recurse -Force
  $nested = Join-Path $dstV10 'v10'
  if (Test-Path $nested) {{ Remove-Item $nested -Recurse -Force -ErrorAction SilentlyContinue }}
  Get-ChildItem -Path (Join-Path $dstV10 'backend') -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}} catch {{
  if (Test-Path $bakV10) {{ Copy-Item -Path (Join-Path $bakV10 '*') -Destination $dstV10 -Recurse -Force }}
  Send-Tg '⚠️ Auto-Update gagal saat menyalin file — sistem kembali ke versi sebelumnya.'
  Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', (Join-Path $proj 'v10\\scripts\\run_v10.bat') -WorkingDirectory $proj -WindowStyle Minimized
  exit 1
}}

# 4. Nyalakan server v10 baru
Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', (Join-Path $proj 'v10\\scripts\\run_v10.bat') -WorkingDirectory $proj -WindowStyle Minimized

# 5. Verifikasi kesehatan server selama 90 detik
$ok = $false
$newVer = ''
for ($i = 0; $i -lt 30; $i++) {{
  Start-Sleep -Seconds 3
  try {{
    $r = Invoke-RestMethod -Uri 'http://127.0.0.1:{cfg.V10_PORT}/api/app-version' -TimeoutSec 2
    if ($r -and $r.version) {{ $ok = $true; $newVer = [string]$r.version; break }}
  }} catch {{}}
}}

if ($ok) {{
  Send-Tg ("✅ Auto-Update Otomatis BERHASIL!`n• Versi: v" + $newVer + " (commit {short_sha})`n• Perubahan: " + '{safe_msg}' + "`nServer aktif dan sehat kembali tanpa perlu klik apa pun.")
  exit 0
}}

# 6. AUTO-ROLLBACK jika gagal start!
Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match 'v10\\.backend|go2rtc' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}
Start-Sleep -Seconds 2
if (Test-Path $bakV10) {{
  Remove-Item $dstV10 -Recurse -Force -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Path $dstV10 -Force | Out-Null
  Copy-Item -Path (Join-Path $bakV10 '*') -Destination $dstV10 -Recurse -Force
}}
Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', (Join-Path $proj 'v10\\scripts\\run_v10.bat') -WorkingDirectory $proj -WindowStyle Minimized
Send-Tg '⚠️ Auto-Update gagal verifikasi 90 detik -> AUTO-ROLLBACK ke versi sebelumnya berhasil dijalankan!'
"""
        # Windows PowerShell 5.1 hanya membaca UTF-8 dengan benar bila file diawali BOM.
        script_p.write_text(ps, encoding="utf-8-sig")
        return script_p

    def download_and_stage(self, new_sha: str, commit_msg: str) -> tuple[bool, pathlib.Path | None, str]:
        """Unduh ZIP branch terbaru dari GitHub dan verifikasi struktur folder v10."""
        zip_url = f"https://github.com/{cfg.AUTO_UPDATE_REPO}/archive/{new_sha}.zip"
        tmp = pathlib.Path(tempfile.gettempdir())
        zip_p = tmp / "cctv_v18_auto.zip"
        ext_p = tmp / "cctv_v18_auto_ext"
        try:
            req = urllib.request.Request(zip_url, headers={"User-Agent": "CCTVSatpam-AutoUpdater/18.0"})
            with urllib.request.urlopen(req, timeout=45.0) as r:
                zip_p.write_bytes(r.read())
            if ext_p.exists():
                import shutil
                shutil.rmtree(ext_p, ignore_errors=True)
            with zipfile.ZipFile(zip_p, "r") as zf:
                zf.extractall(ext_p)
            roots = [p for p in ext_p.iterdir() if p.is_dir()]
            if not roots:
                return False, None, "Arsip ZIP kosong."
            v10_src = roots[0] / "v10"
            if not (v10_src / "backend" / "main.py").is_file():
                return False, None, "Folder v10/backend/main.py tidak ditemukan di ZIP."
            bad = self._first_broken_file(v10_src / "backend")
            if bad:
                return False, None, f"Update dibatalkan, kode rusak: {bad}"
            return True, v10_src, "OK"
        except Exception as e:
            return False, None, str(e)[:180]
        finally:
            zip_p.unlink(missing_ok=True)

    @staticmethod
    def _first_broken_file(folder: pathlib.Path) -> str:
        """Pastikan semua file Python bisa dibaca oleh versi Python laptop ini sebelum server dimatikan."""
        for p in sorted(folder.rglob("*.py")):
            try:
                compile(p.read_bytes(), p.name, "exec")
            except (SyntaxError, ValueError) as e:
                return f"{p.name}: {str(e)[:100]}"
        return ""

    @staticmethod
    def _stop_children():
        """Tutup ffmpeg/go2rtc/cloudflared milik server ini; os._exit() tidak ikut mematikannya."""
        from ..video.hub import hub
        from ..video.recorder import recorder
        from .tunnel import tunnel
        for svc in (recorder, tunnel, hub):
            try:
                svc.stop()
            except Exception:
                pass

    def _exit_for_update(self):
        threading.Timer(12.0, lambda: os._exit(0)).start()  # batas aman bila ada proses anak yang macet
        self._stop_children()
        os._exit(0)

    def check_and_apply(self, *, force: bool = False, dry_run: bool = False, http_get_fn=None) -> dict:
        if IS_VERCEL:
            return {"ok": False, "updated": False, "message": "Auto-Update hanya berjalan di laptop server lokal."}
        with self._lock:
            if self._applying:
                return {"ok": True, "updated": False, "message": "Proses auto-update sedang berjalan..."}
            self.state["status"] = "checking"
            self.state["last_check"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        ok, sha, msg = self.fetch_remote_head(http_get_fn=http_get_fn)
        if not ok:
            with self._lock:
                self.state["status"] = "error"
                self.state["last_error"] = msg
            return {"ok": False, "updated": False, "message": f"Gagal cek GitHub: {msg}"}

        with self._lock:
            self.state["remote_sha"] = sha
            self.state["remote_msg"] = msg
            self.state["last_error"] = ""
            installed = self.state["installed_sha"]
            # Saat pertama kali hidup di v18.0 tanpa state lama -> catat SHA saat ini sebagai baseline
            if not installed and not force:
                self.state["installed_sha"] = sha
                self.state["status"] = "up_to_date"
                self._save_state()
                return {"ok": True, "updated": False, "sha": sha[:7], "message": f"Baseline versi tercatat ({sha[:7]}). Siap auto-update otomatis!"}
            if installed == sha and not force:
                self.state["status"] = "up_to_date"
                return {"ok": True, "updated": False, "sha": sha[:7], "message": f"Sudah versi terbaru ({sha[:7]})."}

        # Jangan restart kalau sirine darurat sedang berbunyi!
        try:
            from . import siren as siren_svc
            if siren_svc.siren.status().get("active") and not force:
                return {"ok": True, "updated": False, "message": "Update ditunda sementara karena sirine darurat sedang berbunyi."}
        except Exception:
            pass

        if dry_run:
            return {"ok": True, "updated": True, "dry_run": True, "sha": sha[:7], "commit_msg": msg, "message": f"Update tersedia: {sha[:7]} ({msg})"}

        with self._lock:
            self._applying = True
            self.state["status"] = "updating"
        try:
            ok_dl, v10_src, dl_err = self.download_and_stage(sha, msg)
            if not ok_dl or v10_src is None:
                with self._lock:
                    self.state["status"] = "error"
                    self.state["last_error"] = dl_err
                return {"ok": False, "updated": False, "message": f"Gagal mengunduh update: {dl_err}"}

            db.record_audit("system", "system", "auto_update_start", f"sha={sha[:7]} msg={msg[:80]}")
            script_p = self._build_swapper_script(v10_src, sha, msg)
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_p)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
            except OSError as e:
                with self._lock:
                    self.state["status"] = "error"
                    self.state["last_error"] = str(e)[:180]
                return {"ok": False, "updated": False, "message": f"Gagal menjalankan pemasang update: {e}"}

            # Dicatat setelah pemasang berjalan, supaya kegagalan di atas dicoba lagi pada pengecekan berikutnya.
            with self._lock:
                self.state["installed_sha"] = sha
                self.state["last_update"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.state["updates_applied"] = int(self.state.get("updates_applied") or 0) + 1
                self._save_state()

            # Beri waktu 1,5 detik agar jawaban API terkirim, lalu tutup semuanya agar port bebas untuk versi baru
            threading.Timer(1.5, self._exit_for_update).start()
            return {
                "ok": True,
                "updated": True,
                "sha": sha[:7],
                "commit_msg": msg,
                "message": f"Update {sha[:7]} mulai dipasang otomatis (restart aman ~15 detik, auto-rollback jika gagal).",
            }
        finally:
            with self._lock:
                self._applying = False

    def start(self):
        if IS_VERCEL:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v18-auto-updater")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        # Tunggu 20 detik setelah boot agar server stabil dulu
        self._stop.wait(20.0)
        while not self._stop.is_set():
            try:
                if cfg.AUTO_UPDATE_ENABLED:
                    self.check_and_apply(force=False)
            except Exception:
                pass
            self._stop.wait(float(max(60, cfg.AUTO_UPDATE_INTERVAL_SEC)))


updater = AutoUpdaterService()
