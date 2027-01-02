"""Rekaman 24 jam tanpa mengubah video, dan pemotongan klip kejadian dari rekaman itu.
File ditulis per potongan kecil, jadi listrik mati paling banyak menghilangkan beberapa detik."""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import threading
import time

from . import alerts, drive, vault
from .camera import hub, reader
from .core import NO_WINDOW, RECORDINGS, TMP, blur_filter, cfg, find_tool, log, mask, run, wipe
from .store import db

NAME = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.mp4$")


def started(p: pathlib.Path) -> float:
    return time.mktime(time.strptime(p.stem, "%Y-%m-%d_%H-%M-%S"))


def segments() -> list[pathlib.Path]:
    """Segmen rekaman, yang terlama dulu. Nama dari masa depan (jam laptop pernah salah) ditaruh paling depan, supaya tidak dikira yang sedang ditulis."""
    edge = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(time.time() + 120))
    return sorted((p for p in RECORDINGS.glob("*.mp4") if NAME.match(p.name)), key=lambda p: (p.stem <= edge, p.name))


def duration(p: pathlib.Path) -> float:
    """Panjang video, dibaca dari ffmpeg (ffprobe belum tentu terpasang)."""
    r = run([find_tool("ffmpeg"), "-hide_banner", "-i", p, "-map", "0:v:0", "-c", "copy", "-f", "null", "-"], timeout=120)
    times = re.findall(r"time=(\d+):(\d+):([\d.]+)", r.stderr.decode(errors="ignore"))
    return int(times[-1][0]) * 3600 + int(times[-1][1]) * 60 + float(times[-1][2]) if times else 0.0


class Recorder:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.running = False
        self.error = ""
        self._audio_off_until = 0.0
        self._fails: dict[str, int] = {}

    def wanted(self) -> bool:
        return bool(cfg.record and cfg.mode != "privasi" and cfg.rtsp_url)

    def _command(self, ff: str) -> list[str]:
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", hub.rtsp, "-map", "0:v:0", "-c:v", "copy"]
        if hub.info()["video"] == "h265":
            cmd += ["-tag:v", "hvc1"]
        if cfg.record_audio and time.time() > self._audio_off_until:
            cmd += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-ar", "16000"]
        return cmd + ["-f", "segment", "-segment_time", str(cfg.segment_seconds), "-segment_atclocktime", "1", "-reset_timestamps", "1", "-strftime", "1",
                      "-segment_format", "mp4", "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof:flush_packets=1",
                      str(RECORDINGS / "%Y-%m-%d_%H-%M-%S.mp4")]

    def _newest(self) -> tuple:
        p = next(iter(segments()[-1:]), None)
        try:
            return (p.name, p.stat().st_size) if p else ("", 0)
        except OSError:
            return ("", 0)

    def stop(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                p.communicate(b"q", timeout=6)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                p.kill()
                p.wait(5)
        self.running = False

    def loop(self, stop: threading.Event):
        pause = 2.0
        while not stop.is_set():
            ff = find_tool("ffmpeg")
            if not (self.wanted() and ff and hub.up()):
                self.error = "" if not self.wanted() else "Menunggu mesin video"
                stop.wait(2)
                continue
            self.proc = p = subprocess.Popen(self._command(ff), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            tail: list[str] = []
            threading.Thread(target=lambda: [tail.append(mask(x.decode(errors="ignore").strip())) or tail.__delitem__(slice(0, -3)) for x in p.stderr], daemon=True).start()
            began = grew = time.monotonic()      # bukan jam dinding, yang bisa dibetulkan kapan saja
            size, wrote, sig = self._newest(), False, (cfg.record_audio, cfg.segment_seconds)
            while p.poll() is None and not stop.wait(1):
                now = self._newest()
                if now != size:
                    size, grew, wrote = now, time.monotonic(), True
                    self.running, self.error = True, ""
                if not self.wanted() or sig != (cfg.record_audio, cfg.segment_seconds):
                    self.stop()
                elif time.monotonic() - grew > 40:
                    self.error = "Rekaman macet, dimulai ulang"
                    log.warning(self.error)
                    p.kill()
            if p.poll() is None:
                self.stop()
            p.wait()
            self.running = False
            if not stop.is_set() and self.wanted():
                self.error = self.error or (tail[-1] if tail else "Perekam berhenti")
                if not wrote and time.monotonic() - began < 15 and any(w in " ".join(tail).lower() for w in ("audio", "aac", "sample")):
                    self._audio_off_until = time.time() + 1800
                pause = 2.0 if wrote else min(30, pause * 1.7)
                stop.wait(pause)

    # --- merapikan & merawat disk
    def finish_segments(self, everything: bool = False):
        """Segmen yang sudah selesai ditulis ulang agar bisa langsung digeser maju mundur, lalu dicatat."""
        files = segments()
        known = {r["name"] for r in db.q("SELECT name FROM recordings")}
        busy = files[-1:] if self.proc and self.proc.poll() is None and not everything else []
        if busy and time.time() - started(files[-1]) < 8:
            busy = files[-2:]      # file sebelumnya baru saja ditutup, di Windows bisa masih terkunci
        for p in files:
            if p.name in known or p in busy:
                continue
            tmp = TMP / f"rapi-{p.name}"
            try:
                if p.stat().st_size < 2000:
                    p.unlink()
                    continue
                r = run([find_tool("ffmpeg"), "-y", "-loglevel", "error", "-i", p, "-map", "0", "-c", "copy", "-movflags", "+faststart", tmp], timeout=240)
                if r.returncode == 0 and tmp.stat().st_size > p.stat().st_size * 0.8:
                    tmp.replace(p)
                sec = duration(p)
                db.x("INSERT OR REPLACE INTO recordings(name,start,seconds,bytes) VALUES(?,?,?,?)", p.name, started(p), sec, p.stat().st_size)
                self._fails.pop(p.name, None)
            except subprocess.SubprocessError as e:
                n = self._fails[p.name] = self._fails.get(p.name, 0) + 1
                log.warning("Segmen %s belum bisa dirapikan: %s", p.name, type(e).__name__)
                if n >= 3:      # dicatat apa adanya, supaya tetap terkirim ke Drive dan tidak menghabiskan tenaga laptop terus
                    self._fails.pop(p.name)
                    db.x("INSERT OR REPLACE INTO recordings(name,start,seconds,bytes) VALUES(?,?,?,?)", p.name, started(p), cfg.segment_seconds, p.stat().st_size)
            except PermissionError:
                log.info("Segmen %s sedang dipakai, dirapikan pada putaran berikutnya", p.name)
            except Exception as e:
                log.warning("Segmen %s belum bisa dirapikan: %s", p.name, e)
            finally:
                wipe(tmp)
        have = {p.name for p in files}
        for n in known - have:
            db.x("DELETE FROM recordings WHERE name=?", n)

    def clean_disk(self):
        """Hapus hanya bila perlu: lewat batas hari yang kamu pilih, atau disk hampir penuh (yang sudah ada di Drive didahulukan)."""
        if cfg.keep_days:
            for r in db.q("SELECT name FROM recordings WHERE start<?", time.time() - cfg.keep_days * 86400):
                self._delete(r["name"])
        if vault.on() and db.one("SELECT coalesce(sum(bytes),0) b FROM recordings")["b"] > cfg.wait_gb * 1e9:
            # Internet mati lama: kejadian selalu disimpan, rekaman biasa yang paling lama dilepas.
            over = db.one("SELECT sum(bytes) b FROM recordings")["b"] - cfg.wait_gb * 1e9
            for r in db.q("SELECT name,bytes FROM recordings ORDER BY drive DESC, start")[:-2]:
                if over <= 0:
                    break
                self._delete(r["name"])
                over -= r["bytes"]
            vault.warn("tunggu", f"Rekaman yang menunggu dikirim ke Google Drive melewati {cfg.wait_gb:g} GB, jadi yang paling lama dihapus. Periksa internet dan Google Drive.")
        free = lambda: shutil.disk_usage(RECORDINGS).free / 1024 ** 3
        if free() < cfg.min_free_gb:
            safe = db.q("SELECT name FROM recordings WHERE drive=1 ORDER BY start")
            # Yang belum ada di Drive baru dilepas bila disk benar-benar genting. Sebelum itu lebih baik menunggu terkirim.
            unsent = db.q("SELECT name FROM recordings WHERE drive=0 ORDER BY start")[:-2]
            floor = min(cfg.min_free_gb, 2.0) if vault.on() else cfg.min_free_gb
            for r in safe:
                if free() > cfg.min_free_gb + 1:
                    break
                self._delete(r["name"])
            for r in unsent:
                if free() > floor + (.5 if vault.on() else 1):
                    break
                self._delete(r["name"])
            if free() < cfg.min_free_gb and time.time() - float(db.meta("ingat_disk", "0")) > 86400:
                db.set_meta("ingat_disk", str(time.time()))
                from . import diagnosa
                wait = "\n\nRekaman yang menunggu dihapus sendiri begitu sudah ada di Google Drive." if vault.on() else ""
                alerts.send(f"⚠️ Disk laptop hampir penuh.\n{diagnosa.usage_text()}{wait}", level="waspada", buttons=[[("☁️ Google Drive", "drive"), ("💾 Isi disk", "disk")]])
        for e in db.q("SELECT id,photo,clip FROM events WHERE start<? AND starred=0 AND id NOT LIKE 'lama-%' AND id NOT IN (SELECT id FROM incidents WHERE evidence!='{}')", time.time() - cfg.keep_event_days * 86400):
            remove_event(e)
        for p in TMP.iterdir():
            try:
                if p.is_file() and time.time() - p.stat().st_mtime > 6 * 3600:
                    p.unlink(missing_ok=True)
            except OSError:
                continue

    @staticmethod
    def _delete(name: str):
        try:
            (RECORDINGS / name).unlink(missing_ok=True)
            db.x("DELETE FROM recordings WHERE name=?", name)
        except OSError:
            pass  # sedang diputar: dicoba lagi nanti

    def care(self, stop: threading.Event):
        stop.wait(8)
        while not stop.is_set():
            for work in (self.clean_disk, self.finish_segments):      # ruang disk dulu: merapikan segmen sendiri butuh tempat
                try:
                    work()
                except Exception:
                    log.exception("Perawatan rekaman gagal")
            stop.wait(30)

    # --- klip
    def clip(self, start: float, end: float, out: pathlib.Path) -> bool:
        """Potong klip dari rekaman 24 jam, termasuk segmen yang masih ditulis."""
        parts, files = [], segments()
        for i, p in enumerate(files):
            s = started(p)
            e = started(files[i + 1]) if i + 1 < len(files) else time.time()
            if s < end and e > start and e - s < 7200:
                parts.append((p, max(0.0, start - s), min(end, e) - max(start, s)))
        ff = find_tool("ffmpeg")
        if not parts or not ff:
            return False
        encode = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-vf", ",".join(filter(None, (blur_filter(), "scale='min(1280,iw)':-2"))), "-c:a", "aac", "-ac", "1", "-b:a", "64k"]
        tmps: list[pathlib.Path] = []
        made, part = [], out.with_suffix(".part.mp4")
        try:
            for n, (p, ss, t) in enumerate(parts):
                if t < 0.4:
                    continue
                tmp = TMP / f"{out.stem}-{n}.ts"
                made.append(tmp)
                r = run([ff, "-y", "-loglevel", "error", "-ss", f"{ss:.2f}", "-i", p, "-t", f"{t:.2f}", "-map", "0:v:0", "-map", "0:a:0?", *encode, "-f", "mpegts", tmp], timeout=180)
                if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 2000:
                    tmps.append(tmp)
            if not tmps:
                return False
            out.parent.mkdir(parents=True, exist_ok=True)
            r = run([ff, "-y", "-loglevel", "error", "-i", "concat:" + "|".join(str(x) for x in tmps), "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", part], timeout=90)
            if r.returncode:
                r = run([ff, "-y", "-loglevel", "error", "-i", "concat:" + "|".join(str(x) for x in tmps), "-c", "copy", "-an", "-movflags", "+faststart", part], timeout=90)
            if r.returncode == 0:
                part.replace(out)
                return True
            return False
        finally:      # juga bila ffmpeg kehabisan waktu
            for x in (*made, part):
                wipe(x)


class Shot:
    """Rekam video pendek langsung dari siaran, dipakai untuk video putaran dan perintah Telegram."""

    def __init__(self, out: pathlib.Path, seconds: float, audio_only: bool = False):
        ff = find_tool("ffmpeg")
        if not ff or not reader.online():
            raise RuntimeError("Kamera sedang tidak tersambung")
        self.out = out
        what = (["-vn", "-af", "highpass=f=120,lowpass=f=7000,afftdn=nf=-25,alimiter=limit=0.95", "-c:a", "libmp3lame", "-b:a", "64k", "-ac", "1"] if audio_only else
                ["-map", "0:v:0", "-map", "0:a:0?", "-vf", ",".join(filter(None, (blur_filter(), "scale='min(1280,iw)':-2"))), "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart"])
        self.p = subprocess.Popen([ff, "-y", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", hub.rtsp, *what, "-t", str(seconds), str(out)],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        self.limit = seconds + 40
        self._tail: list[str] = []
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        for x in self.p.stderr:
            self._tail = [*self._tail[-2:], mask(x.decode(errors="ignore").strip())]

    @property
    def why(self) -> str:
        """Kenapa gagal, untuk catatan."""
        return f"kode {self.p.returncode}. " + " | ".join(self._tail)

    def done(self, early: bool = False) -> pathlib.Path | None:
        """Tunggu selesai. early: hentikan sekarang, videonya tetap utuh."""
        try:
            if early:
                self.p.stdin.write(b"q")
            self.p.stdin.close()
            self.p.wait(self.limit)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            self.p.kill()
            self.p.wait(5)
        return self.out if self.p.returncode == 0 and self.out.is_file() and self.out.stat().st_size > 2000 else None


def media_path(rel: str, strict: bool = False) -> pathlib.Path | None:
    """File foto atau klip kejadian, dari laptop atau diambil dari Drive. None bila tidak ada.
    strict: bila ada di Drive tetapi tidak terjangkau, beri tahu, jangan dianggap hilang."""
    try:
        return vault.fetch(rel)
    except drive.DriveError as e:
        if strict:
            raise RuntimeError(f"Belum bisa dibuka: {e}") from None
        log.info("Media belum bisa diambil: %s", e)
        return None


def remove_event(e: dict):
    for rel in (e.get("photo"), e.get("clip")):
        if rel:
            vault.drop(rel)
    db.x("DELETE FROM events WHERE id=?", e["id"])


recorder = Recorder()
