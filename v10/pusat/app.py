"""Titik mulai server. Dijalankan oleh pengawas (supervisor.py)."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

from . import VERSION, core
from .core import DATA, NO_WINDOW, WINDOWS, cfg, log
from .pulih import Pulse
from .store import db, import_old

BOOT = time.time()
stop = threading.Event()
exit_code = 0
_threads: dict[str, threading.Thread] = {}
_parts: dict[str, tuple] = {}          # nama -> (fungsi, argumen)
pulses: dict[str, Pulse] = {}          # nama -> tanda berhenti milik bagian itu


def service(name: str, fn, *args):
    """Jalankan satu bagian sistem; bila berhenti karena kesalahan, dinyalakan lagi sendiri."""
    halt = Pulse()
    args = tuple(halt if a is stop else a for a in args)
    _parts[name], pulses[name] = (fn, args), halt
    if stop.is_set():
        halt.set()

    def runner():
        pause = 2
        while not halt.is_set():
            began = time.time()
            try:
                fn(*args)
            except Exception:
                log.exception("Bagian '%s' berhenti, dinyalakan lagi", name)
            pause = 2 if time.time() - began > 120 else min(60, pause * 2)
            halt.wait(pause)
    _threads[name] = threading.Thread(target=runner, daemon=True, name=name)
    _threads[name].start()


def restart_part(name: str) -> bool:
    """Nyalakan lagi satu bagian. Yang lama berhenti begitu sempat menengok tandanya, yang baru langsung bekerja."""
    if name not in _parts or stop.is_set():
        return False
    fn, args = _parts[name]
    old = pulses[name]
    old.set()
    _threads[name].join(3)
    service(name, fn, *(stop if a is old else a for a in args))
    return True


def halt_all():
    stop.set()
    for p in list(pulses.values()):
        p.set()


def shutdown(code: int = 0):
    global exit_code
    exit_code = code
    halt_all()


def reboot(who: str) -> str:
    db.audit(who, "mulai ulang laptop")
    if not WINDOWS:
        return "Hanya bisa di laptop Windows"
    subprocess.Popen(["shutdown", "/r", "/t", "8", "/c", "Dimulai ulang dari aplikasi CCTV"], stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return "Laptop dimulai ulang, tunggu sekitar 3 menit"


def autostart_ready() -> bool | None:
    """Apakah server menyala sendiri sebelum login Windows (dibuat oleh windows/pasang.ps1)."""
    return (DATA / "autostart.ok").is_file() if WINDOWS else None


def status() -> dict:
    from . import ai, alerts, backup, deps, pulih, selfset, tunnel, updater, vault
    from .bot import state as bot_state
    from .camera import hub, keeper, reader
    from .detect import detector
    from .record import recorder
    from .siren import siren
    du = shutil.disk_usage(DATA)
    info = hub.info() if hub.proc else {"video": "", "audio": False, "speaker": False, "viewers": 0}
    problems = []
    if not cfg.rtsp_url:
        problems.append("Kamera belum diatur")
    elif not reader.online() and time.time() - BOOT > 60:
        problems.append("Kamera terputus: " + (keeper.detail or reader.error or "sedang dicari"))
    if recorder.wanted() and not recorder.running and reader.online() and time.time() - BOOT > 90:
        problems.append("Rekaman tidak berjalan: " + (recorder.error or "sedang dimulai"))
    if detector.error:
        problems.append(detector.error)
    if info["video"] == "h265":
        problems.append("Kamera memakai H.265, siaran langsung bisa gelap di sebagian HP. Ubah ke H.264 di aplikasi EZVIZ.")
    if du.free / 1e9 < cfg.min_free_gb:
        problems.append("Disk laptop hampir penuh")
    if vault.problem():
        problems.append(vault.problem())
    if not alerts.channels():
        problems.append("Belum ada tujuan notifikasi")
    if cfg.telegram_token and not cfg.telegram_chat:
        problems.append("ID chat Telegram belum diisi, jadi bot tidak bisa mengirim")
    if cfg.telegram_token and bot_state["error"]:
        problems.append("Bot Telegram: " + bot_state["error"])
    if updater.state["fails"] >= 3:
        problems.append("Pembaruan tidak berjalan: " + updater.state["error"])
    for ch, s in alerts.status().items():
        if s["error"]:
            problems.append(f"Notifikasi {ch} bermasalah: {s['error']}")
    for x in pulih.report()["now"]:
        problems.append(f"{x['part']} sedang dipulihkan: {x['why']}")
    if autostart_ready() is False:
        problems.append("CCTV menyala saat login Windows, belum sebelum login" + (f" ({selfset.state['error']})" if selfset.state["error"] else ""))
    return {
        "version": VERSION, "release": (updater.current() or "")[:7], "uptime": int(time.time() - BOOT), "mode": cfg.mode, "problems": problems,
        "camera": {"name": cfg.camera_name, "online": reader.online(), "configured": bool(cfg.rtsp_url), "state": keeper.state, "detail": keeper.detail, **info},
        "recorder": {"running": recorder.running, "wanted": recorder.wanted(), "error": recorder.error},
        "detector": {"ready": detector.model is not None, "error": detector.error, "model": detector.name, "passed": detector.today() if any(z["type"] == "garis" for z in cfg.zones) else None, "fps": detector.fps, "boxes": detector.boxes, "event": bool(detector.event)},
        "masks": [z["points"] for z in cfg.zones if z["type"] == "samar"], "open": db.one("SELECT count(*) n FROM incidents WHERE status IN ('baru','ditangani') AND urgency>=2")["n"],
        "siren": siren.status(), "disk": {"free": round(du.free / 1e9, 1), "total": round(du.total / 1e9, 1)},
        "notify": alerts.status(), "telegram_bot": bot_state, "tunnel": {"url": tunnel.link(), "error": tunnel.error if cfg.tunnel else ""},
        "backup": {"gdrive": {**vault.state, "on": vault.on()}, "r2": {**backup.state, "on": backup.r2_ready()}},
        "update": updater.state, "ai": {"on": ai.ready(), "error": ai.last_error}, "packages": deps.state, "autostart": autostart_ready(),
    }


def arm_clock(ev: threading.Event):
    """Ganti mode sesuai jadwal, hanya pada saat jamnya lewat, supaya pilihan manual tidak ditimpa."""
    was = None
    while not ev.wait(5):
        if not cfg.arm_schedule:
            was = None
            continue
        now = core.in_window(cfg.arm_start, cfg.arm_end)
        last = db.meta("arm_window")
        if str(now) != last:
            db.set_meta("arm_window", str(now))
            if cfg.mode != "privasi" and (last or now):
                cfg.update({"mode": "siaga" if now else "normal"})
                from . import alerts
                alerts.send("🛡 Mode siaga aktif sesuai jadwal." if now else "🏠 Mode siaga selesai sesuai jadwal.")
        was = now


def note_pids(ev: threading.Event):
    from . import tunnel
    from .camera import hub, reader
    from .record import recorder
    while True:
        pids = [p.pid for p in (hub.proc, reader.proc, recorder.proc, tunnel.proc) if p and p.poll() is None]
        core.try_write(DATA / "pids.json", json.dumps(pids).encode())
        cfg.retry()
        if ev.wait(15):
            return


def start_services():
    from . import aktivitas, alerts, auth, backup, cuaca, deps, hidup, komando, lama, periksa, pulih, report, selfset, suara, tunnel, updater, vault
    from .bot import bot
    from .camera import hub, keeper, reader
    from .detect import detector
    from .record import recorder
    auth.first_admin()
    import_old(db)
    last_stop = db.meta("running")
    db.set_meta("running", "ya")
    log.info("Satpam %s menyala", VERSION)
    for ch in ("telegram", "discord", "wa"):
        service(f"kirim-{ch}", alerts.worker, ch, stop)
    service("aktivitas", aktivitas.loop, stop)
    try:
        hidup.started(last_stop == "ya")
    except Exception:      # kabar ini tidak boleh menggagalkan CCTV menyala
        log.exception("Kabar menyala lagi gagal dibuat")
    service("penjaga", keeper.loop, stop)
    hub.start()
    service("gambar", reader.loop, stop)
    service("rekam", recorder.loop, stop)
    service("rawat", recorder.care, stop)
    service("deteksi", detector.loop, stop)
    service("dengar", suara.loop, stop)
    service("telegram", bot.loop, stop)
    service("gudang", vault.loop, stop)
    service("cadangan", backup.loop, stop)
    service("laporan", report.loop, stop)
    service("tunnel", tunnel.loop, stop)
    service("pembaruan", updater.loop, stop)
    service("paket", deps.loop, stop)
    service("jadwal", arm_clock, stop)
    service("patroli", patrol_loop, stop)
    service("senyap", quiet_camera, stop)
    service("pid", note_pids, stop)
    service("laptop", selfset.loop, stop)
    service("komando", komando.loop, stop)
    service("cuaca", cuaca.loop, stop)
    service("pemulihan", pulih.loop, stop)
    service("periksa", periksa.loop, stop)
    service("lama", lama.loop, stop)
    if not db.meta("salam"):
        db.set_meta("salam", "1")
        alerts.send("✅ Sistem CCTV baru sudah menyala. Tidak perlu mengetik apa pun di laptop server.\nTekan tombol di bawah untuk membuka aplikasi di HP ini tanpa password.",
                    only="telegram", buttons=[[("🔗 Buka aplikasi", "link"), ("📷 Foto", "photo")], [("☰ Menu", "menu")]])

    def changed(keys):
        if "rtsp_url" in keys:
            db.set_meta("cam_mac", "")
            threading.Thread(target=hub.restart, daemon=True).start()
        if "city" in keys:
            cuaca.wake.set()
    cfg.on_change(changed)


_sweeping = threading.Lock()


def sweep() -> str:
    """Sapu 180 derajat sambil merekam, kirim videonya. Mengembalikan alasan bila gagal."""
    from . import alerts
    from .camera import ptz
    from .detect import detector
    from .record import Shot, recorder
    if cfg.mode == "privasi":
        return "Mode privasi aktif"
    if not _sweeping.acquire(blocking=False):
        return "Kamera sedang berputar"
    try:
        (core.MEDIA / "putaran").mkdir(parents=True, exist_ok=True)
        out, began = core.MEDIA / "putaran" / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}.mp4", time.time()
        shot = Shot(out, 180)
        ok, msg = ptz.patrol(detector.spot if cfg.patrol_follow and detector.model else None)
        video = shot.done(early=True)
        if not ok:
            return msg
        if not video:
            log.warning("Video putaran gagal direkam langsung (%s), dipotong dari rekaman 24 jam", shot.why[:300])
            core.wipe(out)
            try:
                video = out if recorder.clip(began, time.time(), out) else None
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("Video putaran dari rekaman juga gagal: %s", core.mask(e)[:200])
        if not video:
            return "Kamera sudah berputar, tetapi videonya gagal direkam"
        alerts.send(f"🔄 Putaran 180° · {time.strftime('%d/%m %H:%M')}. " + (f"Ada orang, kamera berhenti dan mengikutinya {ptz.followed:.0f} detik, lalu kembali ke posisi semula." if ptz.followed else "Kamera sudah kembali ke posisi semula."),
                    video, "video", level="waspada" if ptz.followed and core.in_window(cfg.night_start, cfg.night_end) else "normal")
        return ""
    except RuntimeError as e:
        return str(e)
    finally:
        _sweeping.release()


def quiet_camera(ev: threading.Event):
    """Bunyi TIT bawaan kamera dimatikan sekali sehari, karena aplikasi EZVIZ bisa menyalakannya lagi."""
    from .camera import ezviz
    ev.wait(90)
    while not ev.is_set():
        wait = 3600
        if cfg.ezviz_quiet and cfg.ezviz_account:
            ok, msg = ezviz.quiet()
            log.info("EZVIZ: %s", msg)
            wait = 86400 if ok else 6 * 3600
        ev.wait(wait)


def patrol_loop(ev: threading.Event):
    from .camera import reader
    from .detect import detector
    last = time.time()
    while not ev.wait(10):
        if not (cfg.patrol and cfg.mode != "privasi" and reader.online()) or time.time() - last < cfg.patrol_minutes * 60 or detector.event:
            continue
        last = time.time()
        msg = sweep()
        if msg:
            log.info("Putaran dilewati: %s", msg)


def follow_supervisor():
    """Pipa dari pengawas tertutup berarti pengawasnya mati. Server ikut berhenti supaya tidak menahan port dan kamera."""
    try:
        pipe = os.dup(0)  # dipindah supaya program lain yang dijalankan server tidak ikut memegang pipa ini
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
    except OSError:
        return
    try:
        while os.read(pipe, 1):
            pass
    except OSError:
        pass
    if not stop.is_set():
        log.warning("Pengawas mati, server ikut berhenti")
        shutdown(0)


def port_free(port: int, patience: float = 20) -> bool:
    """Server yang baru dihentikan butuh beberapa detik untuk melepas portnya. Jangan langsung menyerah."""
    end = time.time() + patience
    while True:
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)):
                return True
        if time.time() > end:
            return False
        time.sleep(.5)


def main():
    from . import server
    if "--periksa" in sys.argv:  # dipakai sebelum memasang versi baru
        from . import ai, aktivitas, alerts, auth, backup, bot, camera, cari, catat, cuaca, deps, detect, diagnosa, hp, komando, lama, periksa, pulih, record, report, selfset, siren, suara, tunnel, updater, vault  # noqa: F401
        server.build()
        status()
        print("OK", VERSION)
        if "--sambungan" in sys.argv:
            print(json.dumps(periksa.links()))
        return
    core.setup_logging("server")
    if not port_free(cfg.web_port):
        # Dihentikan sebelum bot dan kamera menyala: dua server sekaligus saling merebut perintah Telegram.
        log.error("Port %s masih dipakai server lain", cfg.web_port)
        sys.exit(1)
    db.on_broken = lambda: shutdown(10)
    if sys.stderr:
        import faulthandler
        faulthandler.enable()      # program yang mati mendadak meninggalkan jejak di server-keluaran.log
    if os.getenv("SATPAM_SUPERVISED"):
        try:
            from . import diagnosa
            diagnosa.early()
        except Exception:
            log.exception("Catatan kegagalan tidak bisa disiapkan")
    if os.environ.pop("SATPAM_PIPA", ""):
        threading.Thread(target=follow_supervisor, daemon=True, name="pengawas").start()
    threading.Thread(target=_safe_start, daemon=True, name="mulai").start()
    try:
        server.serve(stop)
    finally:
        halt_all()
        from . import tunnel
        from .camera import hub, reader
        from .record import recorder
        recorder.stop()
        for p in (reader.proc, tunnel.proc):
            if p and p.poll() is None:
                p.kill()
        hub.stop()
        try:
            db.set_meta("running", "")
        except Exception as e:      # catatan rusak atau disk penuh: kode keluarnya tetap harus sampai ke pengawas
            log.error("Tanda berhenti belum tercatat: %s", e)
        log.info("Server berhenti")
        logging_flush()
        os._exit(exit_code)  # thread yang menunggu jaringan tidak boleh menahan proses


def _safe_start():
    try:
        start_services()
    except Exception:
        log.exception("Gagal memulai")
        shutdown(1)


def logging_flush():
    for h in log.handlers:
        h.flush()


if __name__ == "__main__":
    from v10.pusat.app import main as run  # satu salinan modul, supaya tombol mulai ulang menyentuh server yang benar
    run()
