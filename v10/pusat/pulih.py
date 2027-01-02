"""Pemulihan: tiap bagian sistem diawasi sendiri-sendiri. Yang macet dinyalakan lagi tanpa mematikan bagian lain."""
from __future__ import annotations

import os
import threading
import time

from .core import cfg, log
from .store import db

GRACE = 180                  # bagian yang baru menyala belum dinilai
TRIES = 3                    # sesudah ini orang diberi tahu
REBOOT_GAP = 6 * 3600        # server hanya dimulai ulang untuk pemulihan paling sering tiap 6 jam
VITAL = ("gambar", "rekam", "deteksi")


class Pulse(threading.Event):
    """Tanda berhenti untuk satu bagian. Tiap kali bagian itu menengoknya, denyutnya tercatat."""

    def __init__(self):
        super().__init__()
        self.beat = time.time()
        self.resting = False

    def is_set(self) -> bool:
        self.beat = time.time()
        return super().is_set()

    def wait(self, timeout: float | None = None) -> bool:
        self.beat, self.resting = time.time(), True
        try:
            return super().wait(timeout)
        finally:
            self.beat, self.resting = time.time(), False

    def silent(self, now: float) -> float:
        """Berapa detik bagian ini tidak menengok tanda berhentinya. Sedang menunggu giliran berarti sehat."""
        return 0.0 if self.resting else now - self.beat


# nama bagian: (sebutan, paling lama boleh diam dalam detik, paling lama boleh bermasalah dalam detik)
PARTS = {
    "gambar": ("Gambar kamera", 120, 120), "rekam": ("Rekaman", 180, 150), "deteksi": ("Deteksi", 900, 120), "gudang": ("Pengiriman ke Google Drive", 1800, 900),
    "telegram": ("Bot Telegram", 600, 900), "penjaga": ("Penjaga kamera", 900, 0), "rawat": ("Perawatan rekaman", 3600, 0), "kirim-telegram": ("Pengirim Telegram", 1800, 0), "kirim-discord": ("Pengirim Discord", 1800, 0),
    "kirim-wa": ("Pengirim WhatsApp", 1800, 0), "laporan": ("Laporan", 3600, 0), "komando": ("Pusat komando", 600, 0), "pembaruan": ("Pembaruan", 1800, 0), "dengar": ("Deteksi suara", 600, 0), "aktivitas": ("Laporan aktivitas", 600, 0),
}
state: dict[str, dict] = {}          # nama -> {since, tries, next, why, told}
_fixed: list[dict] = []              # pemulihan terakhir, untuk ditampilkan


def trouble(name: str, now: float) -> str:
    """Gejala yang terlihat dari luar, atau kosong bila bagian itu bekerja."""
    from . import komando, vault
    from .bot import state as bot
    from .camera import ptz, reader
    from .detect import detector
    from .record import recorder
    if name == "gambar":   # kamera yang benar-benar mati diurus penjaga kamera, bukan di sini
        from .camera import hub, keeper
        return "kamera menjawab tetapi gambarnya tidak masuk" if cfg.rtsp_url and not reader.online() and hub.up() and keeper.detail.startswith("Kamera menjawab") else ""
    if name == "rekam":
        return (recorder.error or "rekaman tidak bertambah") if recorder.wanted() and reader.online() and not recorder.running else ""
    if name == "deteksi":
        if not detector.model or not reader.online() or cfg.mode == "privasi" or ptz.moving:
            return ""
        return "gambar masuk tetapi tidak dianalisa" if now - detector._seen_at > 60 else ""
    if name == "gudang":
        return vault.state["error"] if vault.on() and vault.state["why"] in ("lain", "hilang") else ""
    if name == "telegram":
        return bot["error"] if cfg.telegram_token and bot["error"] and komando.state["net"] and "Token" not in bot["error"] and "program lain" not in bot["error"] else ""
    return ""


def fix(name: str, why: str) -> None:
    """Hentikan satu bagian dan nyalakan lagi. Bagian lain tidak disentuh."""
    from . import app, drive, vault
    from .camera import reader
    from .detect import detector
    from .record import recorder
    log.warning("Memulihkan bagian '%s': %s", name, why)
    proc = {"gambar": reader, "rekam": recorder}.get(name)
    if name == "deteksi":
        detector.reload()
    elif name == "gudang":
        drive.forget()
    app.restart_part(name)     # yang lama diberi tanda berhenti dulu, baru programnya dimatikan
    if proc and proc.proc and proc.proc.poll() is None:
        proc.proc.kill()
    if name == "gudang":
        vault.wake.set()


def step(now: float, pulses: dict[str, Pulse], started: float) -> None:
    from . import alerts
    for name, (label, quiet, patience) in PARTS.items():
        p, s = pulses.get(name), state.get(name)
        if not p:
            continue
        hung = p.silent(now) > quiet
        why = f"tidak menjawab {p.silent(now) / 60:.0f} menit" if hung else trouble(name, now) if patience else ""
        if not why:
            if s and now - s["ok"] > 30:      # pulih sungguhan, bukan sesaat
                state.pop(name)
                if s["tries"]:
                    mins = max(1, round((now - s["since"]) / 60))
                    _fixed.append({"at": now, "part": label, "why": s["why"], "minutes": mins})
                    del _fixed[:-20]
                    db.audit("sistem", "pulih sendiri", f"{label}, {mins} menit")
                    if s["told"] or name in VITAL:
                        alerts.send(f"🛠 {label} sempat macet dan sudah dipulihkan sendiri, sekitar {mins} menit. Bagian lain tetap berjalan.")
            continue
        if not s:
            s = state[name] = {"since": now, "ok": now, "tries": 0, "next": now if hung else now + patience, "why": why, "told": False}
        s.update(ok=now, why=why)
        if now < s["next"] or now - started < GRACE:
            continue
        s["tries"] += 1
        s["next"] = now + min(1800, 120 * 2 ** s["tries"])
        fix(name, why)
        if s["tries"] == TRIES:
            s["told"] = True
            alerts.send(f"⚠️ {label} belum pulih setelah {TRIES} kali dicoba: {why}. Saya terus mencoba.", level="waspada")
        if s["tries"] > TRIES and name in VITAL:
            restart_server(label, now)


def restart_server(label: str, now: float) -> bool:
    """Jalan terakhir, bila satu bagian penting tidak bisa dipulihkan sendirian."""
    from . import app
    from .detect import detector
    from .siren import siren
    if not os.getenv("SATPAM_SUPERVISED") or siren.active or detector.event or now - float(db.meta("pulih_server") or 0) < REBOOT_GAP:
        return False
    db.set_meta("pulih_server", str(now))
    db.audit("sistem", "mulai ulang untuk pemulihan", label)
    log.error("%s tidak bisa dipulihkan sendirian, server dimulai ulang", label)
    app.shutdown(10)
    return True


def report() -> dict:
    return {"now": [{"part": PARTS[n][0], "why": s["why"], "tries": s["tries"]} for n, s in state.items() if s["tries"]], "last": _fixed[-5:][::-1]}


def loop(stop: threading.Event):
    from . import app
    started, last = time.time(), time.time()
    while not stop.wait(15):
        now = time.time()
        if now - last > 120:      # laptop baru bangun dari tidur: semua bagian tampak diam, padahal tidak macet
            started = now
            state.clear()
            for p in app.pulses.values():
                p.beat = now
        last = now
        step(now, app.pulses, started)
