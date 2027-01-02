"""Pembaruan: versi baru diunduh ke folder terpisah, diuji dulu, lalu dipakai. Versi lama tidak ditimpa."""
from __future__ import annotations

import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from . import VERSION, alerts
from .core import DATA, NO_WINDOW, OLD_DATA, cfg, log, mask, move
from .store import db
from .supervisor import UPDATE, load_state, note_state, release_dir, release_root, save_state, valid_sha

state = {"checked": 0.0, "error": "", "available": "", "message": "", "busy": False, "fails": 0}
_lock = threading.Lock()


def current() -> str:
    st = load_state()
    if st.get("current"):
        return st["current"]
    if st.get("baseline"):
        return st["baseline"]
    try:  # versi yang dipasang oleh sistem lama
        return json.loads((OLD_DATA / "updater_state.json").read_text(encoding="utf-8")).get("installed_sha") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def check() -> str:
    """Tanya GitHub. Mengembalikan SHA versi baru, atau kosong bila sudah terbaru."""
    d = json.loads(alerts.http(f"https://api.github.com/repos/{cfg.update_repo}/commits/{cfg.update_branch}", headers={"Accept": "application/vnd.github+json"}, timeout=20))
    sha = str(d.get("sha") or "")
    if not valid_sha(sha):
        raise OSError("jawaban GitHub tidak dikenal")
    state.update(checked=time.time(), error="", fails=0, message=str(d["commit"]["message"]).splitlines()[0][:120])
    have = current()
    if not have:
        save_state(baseline=sha)
        have = sha
    state["available"] = sha if sha != have else ""
    return state["available"]


def due(sha: str, now: float) -> bool:
    """Versi yang baru saja gagal diunduh atau diuji tidak diulang tiap lima menit, supaya internet dan laptop tidak habis untuk itu."""
    t = load_state().get("tunda") or {}
    return t.get("sha") != sha or not now < t.get("next", 0) <= now + 7 * 3600


def failed(sha: str, now: float):
    t = load_state().get("tunda") or {}
    n = t.get("n", 0) + 1 if t.get("sha") == sha else 1
    note_state(tunda={"sha": sha, "n": n, "next": now + min(6 * 3600, 300 * 2 ** n)})


def sweep_leftovers():
    """Sisa unduhan bila listrik mati di tengah jalan."""
    for p in DATA.glob("unduh-*"):
        try:
            if time.time() - p.stat().st_mtime > 3600:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            continue


def _unpack(raw: bytes, dest: pathlib.Path):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 300_000_000:
            raise OSError("isi pembaruan terlalu besar")
        for i in z.infolist():
            parts = pathlib.PurePosixPath(i.filename).parts[1:]
            if i.is_dir() or not parts or parts[0] != "v10" or ".." in parts or any(":" in p or "\\" in p for p in parts) or i.filename.endswith(".apk"):
                continue
            out = dest.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(z.read(i))


def _links_of(root: pathlib.Path) -> dict | None:
    """Minta versi di folder itu mencoba kamera, Telegram, dan Drive dengan pengaturan laptop ini. None: versinya belum mengenal pemeriksaan ini."""
    for old in DATA.glob("uji-*"):      # sisa bila listrik mati di tengah pemeriksaan
        shutil.rmtree(old, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=DATA, prefix="uji-") as td:      # berisi salinan token, jadi dihapus begitu selesai
        home = pathlib.Path(td)
        (home / "satpam").mkdir()
        try:
            shutil.copyfile(cfg.path, home / "satpam" / "config.json")
        except OSError:
            return None
        env = {**os.environ, "SATPAM_HOME": td, "V10_DATA_DIR": td, "V10_ENV_FILE": str(home / ".env"), "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([sys.executable, "-m", "v10.satpam.app", "--periksa", "--sambungan"], stdin=subprocess.DEVNULL, cwd=root, env=env, capture_output=True, text=True, errors="ignore", timeout=240, creationflags=NO_WINDOW)
    for line in reversed(r.stdout.splitlines()):
        if line.startswith("{"):
            try:
                return dict(json.loads(line))
            except ValueError:
                return None
    return None


def _check_links(root: pathlib.Path):
    """Tolak versi yang tidak bisa menyambung padahal versi sekarang bisa. Internet yang mati tidak dianggap salah versi baru."""
    from . import periksa
    for attempt in range(2):
        try:
            got = _links_of(root)
        except subprocess.TimeoutExpired:
            got = None
        if got is None or all(got.values()):
            return
        mine = periksa.links()
        lost = [k for k, ok in got.items() if not ok and mine.get(k)]
        if not lost:
            return
    raise OSError("versi baru tidak bisa menyambung ke " + ", ".join(lost) + ", padahal versi sekarang bisa")


def install(sha: str) -> str:
    """Unduh, uji, lalu jadikan versi berikutnya. Server tidak dihentikan bila ada yang gagal."""
    sweep_leftovers()
    dest = release_dir(sha)
    tmp = pathlib.Path(tempfile.mkdtemp(dir=DATA, prefix="unduh-"))
    try:
        _unpack(alerts.http(f"https://codeload.github.com/{cfg.update_repo}/zip/{sha}", timeout=180), tmp)
        if not (tmp / "v10" / "satpam" / "app.py").is_file():
            raise OSError("versi ini tidak berisi sistem baru")
        with tempfile.TemporaryDirectory() as td:
            env = {**os.environ, "SATPAM_HOME": td, "V10_DATA_DIR": td, "V10_ENV_FILE": str(pathlib.Path(td) / ".env"), "PYTHONPATH": str(tmp), "PYTHONDONTWRITEBYTECODE": "1"}
            r = subprocess.run([sys.executable, "-m", "v10.satpam.app", "--periksa"], stdin=subprocess.DEVNULL, cwd=tmp, env=env, capture_output=True, text=True, errors="ignore", timeout=180, creationflags=NO_WINDOW)
        if r.returncode:
            raise OSError("versi baru tidak lolos pemeriksaan: " + (r.stderr.strip().splitlines() or ["?"])[-1][:120])
        _check_links(tmp)
        shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(exist_ok=True)
        move(tmp, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not release_root(sha):
        raise OSError("pembaruan tidak lengkap")
    st = load_state()
    save_state(previous=st.get("current", ""), current=sha, announce=sha)
    return sha


def apply(force: bool = False) -> str:
    """Pesan hasil untuk ditampilkan. Bila berhasil, server dimulai ulang beberapa detik kemudian."""
    if not _lock.acquire(blocking=False):
        return "Pembaruan sedang berjalan"
    state["busy"] = True
    try:
        sha = check()
        if not sha:
            return "Sudah versi terbaru"
        if sha in load_state().get("bad", []):
            if not force:
                return "Versi terbaru pernah gagal menyala, jadi dilewati"
            save_state(bad=[b for b in load_state()["bad"] if b != sha])
        try:
            install(sha)
        except Exception:
            failed(sha, time.time())
            raise
        db.audit("sistem", "pembaruan", sha[:7])
        from .app import shutdown
        threading.Timer(2, shutdown, (UPDATE,)).start()
        return f"Versi {sha[:7]} lolos pemeriksaan dan sedang dipasang"
    except Exception as e:
        state.update(error=mask(e)[:200], fails=state["fails"] + 1)
        log.warning("Pembaruan gagal: %s", e)
        return f"Pembaruan gagal: {state['error']}"
    finally:
        state["busy"] = False
        _lock.release()


def announce():
    """Setelah menyala, kabari hasil pembaruan."""
    st = load_state()
    if st.get("failed"):
        alerts.send(f"⚠️ Versi baru {st['failed'][:7]} gagal menyala. Saya kembali ke versi sebelumnya dan CCTV tetap bekerja.", level="waspada")
        save_state(failed="", announce="")
    elif st.get("announce") and st["announce"] == st.get("good"):
        from .app import BOOT
        if time.time() - BOOT < 180:      # beri waktu kamera dan deteksi siap, supaya hasil periksanya jujur
            return
        save_state(announce="")
        try:
            from . import periksa
            result = "\n" + periksa.text(periksa.run(repair=True))
        except Exception:
            log.exception("Periksa diri sesudah pembaruan gagal")
            result = ""
        alerts.send(f"✅ Sistem CCTV diperbarui ke versi {VERSION}.{result}")


def loop(stop: threading.Event):
    from .siren import siren
    asked, n = "", 0
    while not stop.wait(60):
        n += 1
        announce()
        if cfg.update_mode == "mati" or n % 5 or not os.getenv("SATPAM_SUPERVISED") or siren.active:
            continue
        try:
            sha = check()
            if not sha or sha in load_state().get("bad", []) or not due(sha, time.time()):
                continue
            if cfg.update_mode == "otomatis":
                apply()
            elif sha != asked:
                asked = sha
                alerts.send(f"⬆️ Ada versi baru: {state['message']}", only="telegram", buttons=[[("Pasang sekarang", "update:yes")]])
        except Exception as e:
            state.update(error=mask(e)[:200], fails=state["fails"] + 1)   # muncul di daftar masalah, supaya tidak gagal diam-diam
            log.warning("Pembaruan tidak bisa diperiksa: %s", state["error"])


def use_builtin():
    """Dipakai UPDATE_KE_V10_KLIK_GANDA.bat: folder v10 baru saja diisi kode terbaru, jadi itulah yang dijalankan."""
    sha = ""
    try:
        sha = str(json.loads(alerts.http(f"https://api.github.com/repos/{cfg.update_repo}/commits/{cfg.update_branch}", timeout=15)).get("sha") or "")
    except Exception as e:
        log.warning("Nomor versi belum diketahui: %s", e)
    save_state(current="", good="", previous="", baseline=sha, bad=[], failed="", announce="")


if __name__ == "__main__" and "--bawaan" in sys.argv:
    use_builtin()
