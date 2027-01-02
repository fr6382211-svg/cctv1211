"""Gambar timelapse per menit dari sistem lama: dijadikan satu video per hari, dikirim ke Google Drive, lalu gambarnya dihapus dari laptop.

Gambar satu hari baru dihapus bila videonya memuat semua gambar hari itu dan salinannya di Drive sudah terbukti sama (lihat vault.py)."""
from __future__ import annotations

import pathlib
import re
import shutil
import threading
import time

from . import alerts, vault
from .core import OLD_DATA, TMP, cfg, find_tool, log, run
from .store import db

BASE = OLD_DATA / "timelapse"
_failed: set[str] = set()       # dicoba lagi sesudah server dimulai ulang


def days() -> list[pathlib.Path]:
    """Folder hari yang sudah lewat, dari yang paling lama."""
    today = time.strftime("%Y-%m-%d")
    return sorted(p for p in BASE.iterdir() if re.fullmatch(r"\d{4}-\d\d-\d\d", p.name) and p.name < today and p.is_dir()) if BASE.is_dir() else []


def _frames(d: pathlib.Path) -> list[pathlib.Path]:
    """Gambar yang utuh. Yang terpotong, misalnya ditulis saat disk penuh, tidak bisa masuk video dan dibiarkan di tempatnya."""
    def whole(p: pathlib.Path) -> bool:
        if not p.is_file() or p.stat().st_size < 100:
            return False
        with p.open("rb") as fh:
            head = fh.read(2)
            fh.seek(-2, 2)
            return head == b"\xff\xd8" and fh.read(2) == b"\xff\xd9"
    return sorted(p for p in d.glob("*.jpg") if whole(p))


def _every(before: list, after: list, timeout: float):
    """ffmpeg tanpa menggandakan atau membuang gambar. Nama pilihannya berbeda pada ffmpeg lama."""
    for way in ("-fps_mode", "-vsync"):
        r = run([find_tool("ffmpeg"), *before, way, "passthrough", *after], timeout=timeout)
        if b"Unrecognized option" not in r.stderr:
            break
    return r


def _count(p: pathlib.Path) -> int:
    """Jumlah gambar di video, dihitung dengan membuka semuanya."""
    r = _every(["-hide_banner", "-threads", 1, "-i", p, "-map", "0:v:0"], ["-f", "null", "-"], 900)
    m = re.findall(r"frame=\s*(\d+)", r.stderr.decode(errors="ignore"))
    return int(m[-1]) if m and not r.returncode else 0


def build(d: pathlib.Path, files: list[pathlib.Path]) -> bool:
    lst, tmp = TMP / f"lama-{d.name}.txt", TMP / f"lama-{d.name}.mp4"
    try:
        lst.write_text("".join(f"file '{p.as_posix()}'\nduration 0.04\n" for p in files), encoding="utf-8")
        r = _every(["-y", "-loglevel", "error", "-threads", 1, "-f", "concat", "-safe", 0, "-i", lst, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"],
                   ["-c:v", "libx264", "-threads", 1, "-preset", "veryfast", "-crf", 23, "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp], 3600)
        n = _count(tmp) if not r.returncode and tmp.is_file() else 0
        if n < len(files):
            log.warning("Timelapse lama %s: video memuat %d dari %d gambar, jadi gambarnya dibiarkan. %s", d.name, n, len(files), r.stderr.decode(errors="ignore")[-200:])
            return False
        db.set_meta(f"lama_{d.name}", str(len(files)))
        tmp.replace(BASE / f"hari-{d.name}.mp4")
        vault.wake.set()
        return True
    finally:
        lst.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)


def safe(d: pathlib.Path, files: list[pathlib.Path]) -> bool:
    """Videonya sudah ada di Drive, sudah dicocokkan, dan dibuat dari semua gambar yang ada sekarang."""
    r = vault.row(f"lama/timelapse/hari-{d.name}.mp4")
    return bool(r and r["at"] and r["drive_id"] and db.meta(f"lama_{d.name}") == str(len(files)))


def step() -> str:
    """Satu langkah untuk hari terlama yang masih bisa dikerjakan. Hasil: hapus | buat | tunggu | selesai"""
    for d in days():
        if d.name in _failed:
            continue
        files = _frames(d)
        if not files:      # tidak ada gambar yang berisi: tidak disentuh
            continue
        if safe(d, files):
            freed = 0
            for p in files:
                n = p.stat().st_size
                p.unlink()
                freed += n
            for p in d.glob("*.jpg"):
                if not p.stat().st_size:
                    p.unlink()
            try:
                d.rmdir()
            except OSError:
                pass
            db.set_meta("lama_bebas", str(float(db.meta("lama_bebas") or 0) + freed))
            log.info("Timelapse lama %s sudah di Drive, %d gambar dihapus dari laptop", d.name, len(files))
            return "hapus"
        if (BASE / f"hari-{d.name}.mp4").is_file() and db.meta(f"lama_{d.name}") == str(len(files)):
            return "tunggu"
        if not build(d, files):
            _failed.add(d.name)
            continue
        return "buat"
    return "selesai"


def loop(stop: threading.Event):
    from .detect import detector
    stop.wait(300)
    while not stop.is_set():
        wait = 60
        try:
            if vault.on() and cfg.gdrive_mode == "semua" and cfg.delete_after_upload and not detector.event and shutil.disk_usage(BASE.parent).free > 1e9:
                was = step()
                if was == "selesai":
                    wait = 6 * 3600
                    freed = float(db.meta("lama_bebas") or 0)
                    if freed > 1e8:
                        left = f" {len(_failed)} hari dibiarkan di laptop karena videonya tidak lengkap." if _failed else ""
                        alerts.send(f"🧹 Gambar timelapse sistem lama sudah menjadi video per hari di Google Drive. Laptop bertambah lega {freed / 1e9:.1f} GB.{left}")
                        db.set_meta("lama_bebas", "0")
        except Exception:
            log.exception("Timelapse lama belum bisa dipindahkan")
            wait = 1800
        stop.wait(wait)
