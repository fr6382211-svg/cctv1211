"""Periksa diri: tiap bagian dicoba sungguhan, bukan hanya dilihat statusnya. Sirine dicoba dengan suara kosong."""
from __future__ import annotations

import io
import json
import re
import shutil
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor

from . import alerts, drive
from .core import DATA, RECORDINGS, TMP, WINDOWS, cfg, log, mask, run as call
from .store import db

_lock = threading.Lock()
MARK = {True: "✅", False: "❌", None: "▫️"}
# bagian yang gagal -> bagian yang dinyalakan lagi sebelum dicoba sekali lagi
REPAIR = {"Kamera": "gambar", "Deteksi": "deteksi", "Rekaman": "rekam", "Google Drive": "gudang"}


def _why(e: Exception) -> str:
    code = getattr(e, "code", 0)
    if code in (401, 403, 404):
        return f"ditolak (kode {code}), token atau alamatnya perlu diperiksa"
    return f"ditolak (kode {code})" if code else mask(e)[:120] or type(e).__name__


# ---------------------------------------------------------------- satu per satu: (hasil, keterangan). None berarti tidak dipakai
def camera_():
    from .camera import probe, reader
    if not cfg.rtsp_url:
        return False, "belum diatur"
    if reader.online():
        seq = reader.seq
        if reader.wait(seq, 5) == seq:
            return False, "gambarnya berhenti"
        f = reader.frame
        if f is not None and float(f.std()) < 3:
            return False, "gambarnya polos, lensa mungkin tertutup"
        return True, "gambar masuk"
    return False, "terputus, " + (probe(cfg.rtsp_url)[1] or "sedang disambungkan lagi")


def sound():
    from .camera import hub, reader
    from .core import find_tool
    if cfg.mode == "privasi":
        return None, "tidak diperiksa saat mode privasi"
    if not reader.online():
        return None, "menunggu kamera"
    if not hub.info()["audio"]:
        return (False, "kamera tidak mengirim suara") if cfg.record_audio or cfg.detect_sound else (None, "tidak dipakai")
    r = call([find_tool("ffmpeg"), "-hide_banner", "-rtsp_transport", "tcp", "-i", hub.rtsp, "-vn", "-t", 3, "-af", "volumedetect", "-f", "null", "-"], timeout=25)
    text = r.stderr.decode("utf-8", "ignore") if isinstance(r.stderr, bytes) else r.stderr or ""
    m = re.search(r"max_volume: (-?[\d.]+|-?inf) dB", text)
    if not m:
        return False, "suara tidak bisa dibaca"
    return (False, "mikrofon kamera senyap total") if "inf" in m[1] or float(m[1]) < -90 else (True, "suara masuk")


def detection():
    from .camera import ptz, reader
    from .detect import detector
    if cfg.mode == "privasi":
        return None, "tidak diperiksa saat mode privasi"
    if not detector.model:
        return False, detector.error or "model belum siap"
    if not reader.online():
        return None, "menunggu kamera"
    began, end = time.time(), time.time() + 45
    while time.time() < end:
        detector._want = time.time()
        if detector._seen_at > began:
            return True, f"menganalisa dalam {detector._slow:.1f} detik".replace(".", ",")
        if ptz.moving:
            end = max(end, time.time() + 10) if time.time() - began < 90 else end
        time.sleep(.3)
    return False, "gambar tidak dianalisa"


def recording():
    from .camera import reader
    from .record import duration, recorder, started
    if not recorder.wanted():
        return None, "dimatikan atau mode privasi"
    if not reader.online():
        return None, "menunggu kamera"
    files = sorted(RECORDINGS.glob("*.mp4"), key=lambda p: p.name)
    if not recorder.running:
        return False, recorder.error or "tidak berjalan"
    done = next((p for p in reversed(files[:-1]) if time.time() - started(p) < 3600), None)
    if done and duration(done) <= 0:
        return False, "file terakhir tidak bisa dibuka"
    return True, "file terakhir bisa diputar" if done else "sedang menulis"


def drive_():
    if not drive.ready():
        return (None, "dimatikan") if cfg.gdrive_mode == "mati" else (False, "belum diatur")
    p = TMP / f"periksa-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    try:
        p.write_text("Uji harian CCTV, dihapus lagi otomatis.\n" + str(time.time()), encoding="utf-8")
        raw = p.read_bytes()
        fid = drive.upload(p, "sistem", *drive.fingerprint(p), threading.Event())
        try:
            with drive.open_file(fid) as r:
                same = r.read() == raw
        finally:
            drive.delete(fid)
        return (True, "kirim, baca, dan hapus berhasil") if same else (False, "isi yang dibaca berbeda dari yang dikirim")
    except Exception as e:
        return False, str(drive.explain(e))
    finally:
        p.unlink(missing_ok=True)


def telegram():
    if not cfg.telegram_token:
        return None, "belum diatur"
    try:
        alerts.tg("getMe", timeout=12)
        if not cfg.telegram_chat:
            return False, "ID chat belum diisi"
        alerts.tg("getChat", timeout=12, chat_id=cfg.telegram_chat.split(",")[0].strip())
        return True, "bot dan chat terjangkau"
    except Exception as e:
        return False, _why(e)


def discord():
    if not cfg.discord_webhook:
        return None, "belum diatur"
    try:
        json.loads(alerts.http(cfg.discord_webhook, timeout=12))
        return True, "webhook terjangkau"
    except Exception as e:
        return False, _why(e)


def assistant():
    from . import ai
    return ai.check()


def watchers():
    """Laptop yang mati tidak bisa memberi kabar sendiri. Yang melakukannya aplikasi di HP Android."""
    from . import hp
    n = hp.guards()
    if not n:
        return None, "belum ada HP Android yang menjaga, ketik /aplikasi untuk memasangnya"
    return (True, f"dijaga {n} HP, kabarnya juga masuk Telegram") if hp.kit_taken() else (None, f"dijaga {n} HP, tetapi belum bisa mengirim ke Telegram. Di aplikasi buka Lainnya > Aplikasi di HP ini > Siapkan kamera tanpa laptop")


def notes():
    return (True, "utuh") if db.one("PRAGMA quick_check(1)")["quick_check"] == "ok" else (False, "rusak, pulihkan dari Google Drive lewat /pulihkan")


def disk():
    free = shutil.disk_usage(DATA).free / 1e9
    return free >= cfg.min_free_gb, f"sisa {free:.0f} GB"


def silent_wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes(16000))
    return out.getvalue()


def siren_():
    """Jalurnya sama dengan sirine sungguhan, tetapi isinya satu detik hening."""
    from . import camera
    from .siren import siren
    if siren.active:
        return None, "sedang menyala"
    got = {}
    if cfg.siren_camera:
        ok, msg = camera.hub.play(camera.publish_sound(silent_wav())) if camera.reader.online() else (False, "menunggu kamera")
        got["speaker kamera"] = ok, msg
        time.sleep(1.5)
        if not siren.active:
            camera.hub.hush()
    if cfg.siren_laptop and WINDOWS:
        got["speaker laptop"] = _laptop(siren)
    if not got:
        return None, "semua speaker dimatikan di pengaturan" if not (cfg.siren_camera or cfg.siren_laptop) else "hanya di Windows"
    good, bad = [k for k, v in got.items() if v[0]], [f"{k}: {v[1]}" for k, v in got.items() if not v[0]]
    text = ", ".join(([" dan ".join(good) + " siap"] if good else []) + bad)
    return bool(good), text + (" (diuji tanpa bunyi)" if good else "")


def _laptop(siren) -> tuple[bool, str]:
    try:
        import winsound
        p = DATA / "hening.wav"
        p.write_bytes(silent_wav())
        if siren.active:      # jangan sampai uji ini memotong sirine yang baru saja menyala
            return True, ""
        winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_NODEFAULT | winsound.SND_NOSTOP)
        return True, ""
    except Exception as e:
        return False, str(e)[:60] or "tidak bisa dipakai"


CHECKS = (("Kamera", camera_), ("Suara", sound), ("Deteksi", detection), ("Rekaman", recording), ("Google Drive", drive_), ("Telegram", telegram), ("Discord", discord), ("Asisten AI", assistant), ("Kabar laptop mati", watchers), ("Catatan", notes), ("Disk", disk), ("Sirine", siren_))


def _one(name: str, fn) -> dict:
    try:
        ok, text = fn()
    except Exception as e:
        log.exception("Pemeriksaan %s gagal", name)
        ok, text = False, mask(e)[:120] or type(e).__name__
    return {"name": name, "ok": ok, "text": text}


def run(repair: bool = False) -> dict:
    """Jalankan semua pemeriksaan. repair: bagian yang gagal dipulihkan lalu dicoba sekali lagi."""
    if not _lock.acquire(blocking=False):
        raise RuntimeError("Pemeriksaan sedang berjalan")
    try:
        with ThreadPoolExecutor(4, thread_name_prefix="periksa") as pool:    # sirine terakhir, supaya tidak mengganggu uji suara
            rows = list(pool.map(lambda c: _one(*c), CHECKS[:-1]))
        rows.append(_one(*CHECKS[-1]))
        if repair:
            from . import pulih
            from .camera import keeper
            todo = [i for i, r in enumerate(rows) if r["ok"] is False and r["name"] in REPAIR and "belum diatur" not in r["text"]]
            for i in todo:
                if rows[i]["name"] == "Kamera":
                    keeper.hunt()
                pulih.fix(REPAIR[rows[i]["name"]], "gagal saat periksa diri")
            if todo:
                time.sleep(25)
            for i in todo:
                rows[i] = {**_one(*CHECKS[i]), "fixed": True}
        out = {"at": time.time(), "rows": rows, "bad": sum(r["ok"] is False for r in rows)}
        db.set_meta("periksa_diri", json.dumps(out, ensure_ascii=False))
        return out
    finally:
        _lock.release()


def last() -> dict | None:
    try:
        return json.loads(db.meta("periksa_diri") or "null")
    except ValueError:
        return None


def text(r: dict) -> str:
    head = f"🩺 Periksa diri {time.strftime('%d/%m %H:%M', time.localtime(r['at']))}: " + (f"{r['bad']} bagian bermasalah" if r["bad"] else "semua sehat")
    return "\n".join([head, *(f"{MARK[x['ok']]} {x['name']}: {x['text']}" + (" (setelah dipulihkan)" if x.get("fixed") and x["ok"] else "") for x in r["rows"])])


def line() -> str:
    """Satu baris untuk kabar pagi."""
    r = last()
    if not r or time.time() - r["at"] > 86400:
        return ""
    bad = [x["name"] for x in r["rows"] if x["ok"] is False]
    return "🩺 Periksa diri: " + ("perlu dilihat: " + ", ".join(bad) + "." if bad else "semua bagian sehat, sirine diuji tanpa bunyi." if any(x["name"] == "Sirine" and x["ok"] for x in r["rows"]) else "semua bagian sehat.")


# ---------------------------------------------------------------- sebelum memasang versi baru
def links() -> dict:
    """Sambungan yang bisa dicoba tanpa mengubah apa pun: kamera, Telegram, dan Google Drive. Yang belum diatur tidak disebut."""
    from .camera import probe
    def cam():
        return probe(cfg.rtsp_url, 6)[0]
    def tele():
        return bool(alerts.tg("getMe", timeout=15).get("ok"))
    def gd():
        return drive.quota()["used"] >= 0
    todo = {k: f for k, f, on in (("kamera", cam, cfg.rtsp_url), ("Telegram", tele, cfg.telegram_token), ("Google Drive", gd, drive.ready())) if on}
    def safe(f):
        try:
            return bool(f())
        except Exception:
            return False
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(todo, pool.map(safe, todo.values())))


def loop(stop: threading.Event):
    while not stop.wait(20):
        now, today = time.time(), time.strftime("%Y-%m-%d")
        if not (cfg.daily_check and cfg.check_time) or db.meta("periksa_hari") == today:
            continue
        due = time.mktime(time.strptime(f"{today} {cfg.check_time}", "%Y-%m-%d %H:%M"))
        from .app import BOOT
        if due <= now < due + 12 * 3600 and now - BOOT > 240:
            db.set_meta("periksa_hari", today)
            r = run(repair=True)
            log.info("Periksa diri: %d bermasalah", r["bad"])
            if r["bad"]:      # kalau semua sehat cukup satu baris di kabar pagi
                alerts.send(text(r), level="waspada", buttons=[[("🩺 Periksa lagi", "check"), ("📊 Status", "status")]])
