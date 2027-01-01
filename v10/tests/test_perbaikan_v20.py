"""Tes regresi untuk perbaikan v20. Jalankan: python v10/tests/test_perbaikan_v20.py [nama_tes ...]
Tidak menyentuh kamera, internet, database asli, maupun .env asli (lihat bagian atas test_v10.py)."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_v10 as base  # noqa: E402  (menyiapkan folder data sementara)

from fastapi.testclient import TestClient  # noqa: E402

from v10.backend import db  # noqa: E402
from v10.backend.ai import plate_ocr  # noqa: E402
from v10.backend.api import app as api  # noqa: E402
from v10.backend.services import auth, deps, notifier, ptz, report, siren, storage, sweep180, tg_bot, timelapse, updater  # noqa: E402
from v10.backend.settings import cfg  # noqa: E402
from v10.backend.video.detector import DetectorEngine  # noqa: E402
from v10.backend.video.watchdog import CameraWatchdog  # noqa: E402

client = TestClient(api.app)


class patched:
    """with patched(obj, nama=nilai): ganti sementara lalu kembalikan."""

    def __init__(self, obj, **kw):
        self.obj, self.kw = obj, kw

    def __enter__(self):
        self.old = {k: getattr(self.obj, k) for k in self.kw}
        for k, v in self.kw.items():
            setattr(self.obj, k, v)

    def __exit__(self, *exc):
        for k, v in self.old.items():
            setattr(self.obj, k, v)


def _headers(role: str = "admin") -> dict:
    user = {"email": f"{role}@uji.local", "role": role}
    tok = f"uji-{role}"
    auth._token_cache[tok] = (time.time() + 3600, user)
    return {"Authorization": f"Bearer {tok}"}


def _wait(cond, sec: float = 5.0) -> bool:
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return bool(cond())


def test_data_tes_terpisah():
    assert str(cfg.DATA_DIR) == base._TMP.name


# --- Login & izin ---
def test_token_palsu_ditolak():
    with patched(cfg, WEB_PASS="", SUPABASE_SECRET_KEY="", TELEGRAM_TOKEN=""):
        for secret in ("cctv-v10-secret", "cctv-v10", "", cfg.WEB_USER):
            raw = f"{cfg.WEB_USER}|{int(time.time()) + 9999}"
            sig = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
            assert auth.verify_token(f"{raw}|{sig}") is None
        good = auth.create_tg_webapp_token(60)
        assert auth.verify_token(good) and auth.verify_token(good[:-1] + ("0" if good[-1] != "0" else "1")) is None


def test_login_dibatasi_dan_password_bawaan_ditolak_dari_internet():
    with patched(cfg, WEB_USER="admin@uji.local", WEB_PASS=auth.PLACEHOLDER_WEB_PASS, SUPABASE_URL=""):
        body = {"email": "admin@uji.local", "password": auth.PLACEHOLDER_WEB_PASS}
        assert client.post("/api/auth/login", json=body, headers={"cf-connecting-ip": "203.0.113.9"}).status_code == 403
        auth.record_login_result("testclient", True)
        codes = [client.post("/api/auth/login", json={"email": "x@y.z", "password": "salah"}).status_code for _ in range(10)]
        assert codes[0] == 401 and codes[-1] == 429, codes
        auth.record_login_result("testclient", True)


def test_viewer_tidak_bisa_mengirim_suara():
    sdp = "v=0\r\nm=audio 9 X 0\r\na=sendrecv\r\nm=video 9 X 96\r\na=recvonly\r\n"
    sent = []
    with patched(api.hub, exchange_webrtc_sdp=lambda s, stream="": (sent.append(s), (True, "v=0"))[1], stream_audio_info=lambda: {}):
        client.post("/api/webrtc/offer", json={"sdp": sdp}, headers=_headers("viewer"))
        client.post("/api/webrtc/offer", json={"sdp": sdp}, headers=_headers("admin"))
    assert "sendrecv" not in sent[0] and "a=recvonly" in sent[0] and sent[1] == sdp
    assert "a=recvonly" in api._listen_only_sdp("v=0\r\nm=audio 9 X 0\r\na=mid:0\r\n")  # tanpa arah = sendrecv
    assert client.get("/api/audio/tmp-talk/x", headers={"cf-connecting-ip": "203.0.113.9"}).status_code == 403


# --- API untuk web, APK lama, dan Flutter ---
def test_alamat_yang_dipakai_aplikasi():
    h = _headers()
    (cfg.DATA_DIR / "foto").mkdir(exist_ok=True)
    for i in range(3):
        db.insert_event(f"api_{i}", "Orang", "person", suspicious=(i == 0), reasons=[], photo_path=f"foto/api_{i}.jpg")
        (cfg.DATA_DIR / "foto" / f"api_{i}.jpg").write_bytes(b"jpg")
    st = client.get("/api/status", headers=h).json()
    for key in ("camera_online", "camera_id", "notify", "stream", "perekam", "detektor", "isi", "web_port", "retensi_hari"):
        assert key in st, key
    page = client.get("/api/events?limit=2&category=person", headers=h).json()
    assert len(page["items"]) == 2 and page["has_more"] and page["events"] == page["items"] and page["items"][0]["detected_at"]
    assert client.get(page["items"][0]["photo_url"], headers=h).status_code == 200
    assert client.get("/api/media/event/api_1.jpg", headers=h).status_code == 200
    assert client.get("/api/events?suspicious=1", headers=h).json()["total"] >= 1
    assert client.delete("/api/events/api_2", headers=_headers("viewer")).status_code == 403
    assert client.delete("/api/events/api_2", headers=h).status_code == 200 and not (cfg.DATA_DIR / "foto/api_2.jpg").exists()
    assert client.get("/api/recordings", headers=h).json()["recordings"] == []
    assert client.get("/api/auth/state").json()["needs_admin"] is False
    an = client.get("/api/analytics?days=7", headers=h).json()
    assert len(an["by_day"]) == 7 and len(an["by_hour"]) == 24 and len(an["hourly"]) == 24
    for path in ("/api/alarm", "/api/alarm/toggle"):
        assert client.post(path, json={"enabled": True}, headers=h).json()["instant_alarm"] is True
        assert client.get("/api/status", headers=h).json()["instant_alarm"] is True  # tidak memakai cache lama
        assert client.post(path, json={"instant_alarm": False}, headers=h).json()["instant_alarm"] is False
    assert client.post("/api/privacy/toggle", json={"enabled": False}, headers=h).status_code == 200
    got = []
    with patched(api.audio_svc, send_talk_audio_to_camera=lambda d, e, u: (got.append((len(d), e)), {"ok": True})[1]):
        client.post("/api/audio/talk", files={"audio": ("talk.webm", bytes(range(256)) * 2, "audio/webm")}, headers=h)
    assert got == [(512, ".webm")], got


def test_simpan_sebagian_tidak_mengosongkan_yang_lain():
    cfg.update_env({"TELEGRAM_CHAT_ID": "42", "DISCORD_WEBHOOK_URL": "http://127.0.0.1:9/x", "R2_BUCKET": "ember"})
    h = _headers()
    client.post("/api/settings/notifications", json={"daily_report_time": "7:05"}, headers=h)
    client.post("/api/config/storage", json={"gdrive_mode": "off"}, headers=h)
    assert (cfg.TELEGRAM_CHAT_ID, cfg.DISCORD_WEBHOOK_URL, cfg.DAILY_REPORT_TIME, cfg.R2_BUCKET) == ("42", "http://127.0.0.1:9/x", "07:05", "ember")
    client.post("/api/config/notify", json={"telegram_chat_id": "", "discord_webhook_url": ""}, headers=h)
    assert cfg.TELEGRAM_CHAT_ID == "" and cfg.DISCORD_WEBHOOK_URL == ""
    cfg.update_env({"CAMERA_ID": "teras\nWEB_PASS=curang"})
    assert "\nWEB_PASS=curang" not in pathlib.Path(cfg.DATA_DIR / ".env").read_text(encoding="utf-8")


# --- Penjaga kamera & database ---
def test_watchdog_tidak_macet():
    wd = CameraWatchdog(is_online_fn=lambda: True)
    out = []
    th = threading.Thread(target=lambda: out.append(wd.snapshot()), daemon=True)
    th.start()
    th.join(3)
    assert out and out[0]["status"]


def test_database_rusak_tidak_dihapus():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        p = pathlib.Path(td) / "v10.db"
        p.write_bytes(b"bukan sqlite " * 400)
        db.init_db(p)
        db.insert_event("baru", "Orang", "person", db_path=p)
        assert db.list_events(db_path=p)[0]["uid"] == "baru"
        kept = [f for f in pathlib.Path(td).iterdir() if f.name != "v10.db" and f.read_bytes().startswith(b"bukan sqlite")]
        assert kept, "berkas lama harus disimpan, bukan dihapus"


# --- Detektor ---
def test_detektor_streak_objek_diam_dan_klip():
    d = DetectorEngine()
    t0 = time.time()
    for i in range(20):
        d._note_person_seen(t0 + i)
    assert t0 + 19 - d._person_streak_start >= 18
    d._note_person_seen(t0 + 40)
    assert d._person_streak_start == t0 + 40
    a, old = d._track_static("Mobil", (10, 10, 100, 100), t0)
    b, same = d._track_static("Mobil", (12, 11, 101, 99), t0 + 5)
    assert not old and same and a is b and not d._track_static("Mobil", (300, 10, 400, 100), t0 + 6)[1]
    try:
        import cv2
        import numpy as np
    except ImportError:
        return
    img = np.zeros((90, 160, 3), np.uint8)
    frames = [(t0 + i * 0.1, cv2.imencode(".jpg", img)[1].tobytes()) for i in range(30)]
    (cfg.DATA_DIR / "klip").mkdir(exist_ok=True)
    d._write_clip("uji", frames)
    cap = cv2.VideoCapture(str(cfg.DATA_DIR / "klip" / "uji.mp4"))
    assert abs(cap.get(cv2.CAP_PROP_FPS) - 10.0) < 0.5
    cap.release()


# --- Sirine & PTZ ---
def test_sirine_tidak_menyala_lagi_setelah_dimatikan():
    s = siren.SirenService()
    with patched(cfg, SIREN_PUSH_CAMERA=False, SIREN_LIGHT_AUTO=False):
        s.trigger_alarm(reason="a", mode="auto", turn_on_light=False)
        s.stop_alarm(by="uji")
        assert s.trigger_alarm(reason="b", mode="auto", turn_on_light=False).get("snoozed") and not s.status()["active"]
        s.trigger_alarm(reason="c", mode="manual", turn_on_light=False)
        time.sleep(1.3)  # loop alarm pertama sudah berakhir dan tidak boleh mematikan alarm baru
        assert s.status()["active"] and s._loop_thread.is_alive()
        s.stop_alarm(by="uji")


def test_ptz_stop_langsung_dan_preset_gagal_tidak_disimpan():
    calls = []
    ep = {"ptz_url": "x", "profile": "P", "user": "", "password": ""}
    with patched(ptz, _discover_onvif=lambda u: ep, _soap_call=lambda u, b, *a, **k: (calls.append(b.split(">")[0]), (True, ""))[1]):
        out = []
        th = threading.Thread(target=lambda: out.append(ptz.onvif_move("rtsp://x", "left", duration=3.0)), daemon=True)
        th.start()
        _wait(lambda: calls)
        t = time.time()
        assert ptz.onvif_move("rtsp://x", "stop")["ok"] and time.time() - t < 0.5
        th.join(1.0)
        assert out and out[0].get("aborted") and ptz.is_moving()
    with patched(ptz, _discover_onvif=lambda u: None):
        assert ptz.save_named_preset("Gagal")["ok"] is False
        assert all(p["name"] != "Gagal" for p in ptz.list_saved_presets())
    assert ptz.sequence_lock.acquire(blocking=False)
    try:
        assert ptz.ptz_patrol.run_cycle_once().get("busy") and sweep180.sweep180.run_sweep_once().get("busy")
    finally:
        ptz.sequence_lock.release()


# --- Penyimpanan ---
def test_rekaman_hanya_dihapus_bila_upload_berhasil():
    rec = cfg.DATA_DIR / "rekaman"
    rec.mkdir(exist_ok=True)
    f = rec / "2026-01-01_00-00-00.mp4"
    f.write_bytes(b"v" * 2000)
    os.utime(f, (time.time() - 7200,) * 2)
    newest = rec / "2026-01-01_00-10-00.mp4"  # segmen terakhir masih ditulis perekam: tidak boleh disentuh
    newest.write_bytes(b"v" * 10)
    for ok in (False, True):
        with patched(storage, gdrive_configured=lambda: True, upload_file_to_drive=lambda *a, **k: (ok, "id" if ok else "gagal")), \
                patched(cfg, GDRIVE_BACKUP_MODE="all_with_24h"):
            storage.sync_local_to_drive(delete_local=True)
        assert f.exists() is (not ok) and newest.exists()
    newest.unlink()


def test_upload_drive_melanjutkan_dan_memeriksa_ukuran():
    data = os.urandom(9 * 1024 * 1024)
    src = cfg.DATA_DIR / "besar.mp4"
    src.write_bytes(data)
    for wrong_size in (False, True):
        got = bytearray()

        class Resp:
            def __init__(self, body=b"", headers=None):
                self.status, self.headers, self._b = 200, headers or {}, body

            def read(self, *a):
                return self._b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=0):
            if req.get_method() == "POST":
                return Resp(headers={"Location": "https://upload.uji/x"})
            start = int(req.get_header("Content-range").split()[1].split("-")[0])
            assert start == len(got)
            got.extend(req.data[:3_000_000] if len(req.data) > 3_000_000 else req.data)  # Google hanya menerima sebagian
            if len(got) < len(data):
                raise urllib.error.HTTPError(req.full_url, 308, "Resume", {"Range": f"bytes=0-{len(got) - 1}"}, None)
            return Resp(json.dumps({"id": "1", "size": str(len(data) - (5 if wrong_size else 0))}).encode())
        fake = types.SimpleNamespace(request=types.SimpleNamespace(Request=storage.urllib.request.Request, urlopen=urlopen), error=urllib.error, parse=storage.urllib.parse)
        with patched(storage, urllib=fake, gdrive_configured=lambda: True, _get_token=lambda: ("t", ""), _target_folder=lambda t, s: "f"):
            ok, msg = storage.upload_file_to_drive(src, "rekaman")
        assert ok is (not wrong_size) and bytes(got) == data, msg
    src.unlink()


# --- Telegram, laporan, timelapse ---
def test_telegram_tidak_mengulang_perintah_lama():
    bot = tg_bot.tg_bot
    bot._save_offset(77)
    assert bot._load_offset() == 77
    assert bot._is_stale({"date": time.time() - 3600}) and not bot._is_stale({"date": time.time()})
    assert notifier._plain("**AKTIF** `/siaga on`") == "AKTIF /siaga on"


def test_laporan_harian_tetap_dikirim_bila_laptop_telat_menyala():
    with tempfile.TemporaryDirectory() as td, patched(cfg, DAILY_REPORT_TIME="06:00"):
        m = pathlib.Path(td) / "terkirim.txt"
        at = lambda h, mi: datetime.datetime(2027, 1, 2, h, mi)  # noqa: E731
        due = tg_bot.tg_bot._report_due
        assert not due(at(5, 59), m) and due(at(6, 0), m) and due(at(9, 30), m) and not due(at(12, 1), m)
        m.write_text("2027-01-02")
        assert not due(at(9, 30), m)


def test_laporan_memuat_semua_kejadian_dan_pakaian():
    with db._connect() as con:
        con.executemany(
            "INSERT INTO events (uid, ts, label, category, suspicious, person_profile) VALUES (?,?,?,?,0,?)",
            [(f"r{i}", f"2026-03-05 {i % 24:02d}:00:00", "Orang", "person", json.dumps({"clothing": "Atasan Merah", "activity": "Berjalan"})) for i in range(700)],
        )
    d = report.build_report_data(day="2026-03-05")
    assert d["total_events"] == 700 and d["person_profiles"][0]["clothing"] == "Atasan Merah" and d["person_profiles"][0]["posture"] == "Berjalan"


def test_timelapse_tidak_menahan_dan_memberi_path():
    try:
        import cv2
        import numpy as np
    except ImportError:
        return
    if not base.find_ffmpeg():
        return
    day = datetime.datetime.now().strftime("%Y-%m-%d")
    folder = timelapse.timelapse._day_dir(day) if hasattr(timelapse.timelapse, "_day_dir") else timelapse.timelapse._base_dir() / day
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(6):
        cv2.imwrite(str(folder / f"{i:06d}.jpg"), np.full((90, 160, 3), i * 30, np.uint8))
    done = []
    assert timelapse.timelapse.build_async(on_done=done.append)["ok"]
    assert _wait(lambda: done, 15) and pathlib.Path(done[0]["path"]).is_file(), done


def test_wajah_lama_atau_model_belum_siap_tidak_menebak():
    from v10.backend.ai import face_registry as fr
    row = db.add_known_face("Lama", [0.1] * 64)
    with patched(fr, _get_engine=lambda: None):
        assert fr.match_face(None)["status"] == "unconfigured"
        new = db.add_known_face("Baru", [0.1] * fr.EMBEDDING_SIZE)
        assert fr.match_face(None)["status"] == "unconfigured"
        assert fr.register_face_from_image("X", jpg_bytes=b"")["ok"] is False
    faces = {f["name"]: f for f in client.get("/api/faces", headers=_headers()).json()["faces"]}
    assert faces["Lama"]["needs_reregister"] and not faces["Baru"]["needs_reregister"]
    db.delete_known_face(row["id"])
    db.delete_known_face(new["id"])


# --- Plat, paket tambahan, auto-update ---
def test_plat_nomor():
    cases = {"B 1234 ABC": "B 1234 ABC", "B1234ABC 08.28": "B 1234 ABC", "B I234 ABC": "B 1234 ABC", "QX 12 Z": "", "DATA 12 KM": "", "": ""}
    for raw, want in cases.items():
        assert plate_ocr.normalize_plate(raw) == want, (raw, plate_ocr.normalize_plate(raw))
    try:
        import cv2
        import numpy as np
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return
    plate_ocr.reset_engine()
    img = np.full((160, 520, 3), 25, np.uint8)
    cv2.putText(img, "B 1234 ABC", (25, 105), cv2.FONT_HERSHEY_DUPLEX, 2.0, (240, 240, 240), 4)
    assert plate_ocr.extract_plate_from_image(img) == "B 1234 ABC"


def test_pemasang_paket_lanjut_walau_satu_gagal():
    tried = []

    class R:
        def __init__(self, code):
            self.returncode, self.stderr = code, b"gagal"

    def run(cmd, **k):
        tried.append(cmd[-1])
        return R(1 if len(tried) == 1 else 0)
    with patched(deps, missing_packages=lambda: {"a_x": "a-x", "b_x": "b-x"}):
        assert deps.install_missing(run) == ["b_x"] and tried == ["a-x", "b-x"]


def test_updater_menolak_python_rusak_dan_pesan_commit_berbahaya():
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        (root / "ok.py").write_text("x = 1\n")
        assert not updater.updater._first_broken_file(root)
        (root / "rusak.py").write_text("def (:\n")
        assert "rusak.py" in updater.updater._first_broken_file(root)
        script = updater.updater._build_swapper_script(root, "a" * 40, "ok'; Remove-Item C:\\ -Recurse #\n$(calc)")
        txt = script.read_text(encoding="utf-8-sig")
        assert "ok'; Remove-Item" not in txt


if __name__ == "__main__":
    wanted = sys.argv[1:]
    sys.exit(base.run_all({k: v for k, v in list(globals().items()) if not wanted or k in wanted}))
