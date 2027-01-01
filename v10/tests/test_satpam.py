"""Uji sistem baru (v10/satpam). Jalankan: python -m v10.tests.test_satpam
Memakai folder sementara; data dan pengaturan asli tidak disentuh."""
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import zipfile

TMP = pathlib.Path(tempfile.mkdtemp(prefix="uji-satpam-"))
os.environ.update(SATPAM_HOME=str(TMP), V10_DATA_DIR=str(TMP / "lama"), V10_ENV_FILE=str(TMP / ".env"), SATPAM_TANPA_PAKET="1")
(TMP / "lama").mkdir()
(TMP / ".env").write_text("RTSP_URL=rtsp://admin:KODE%401@127.0.0.1:18554/h264_stream\nWEB_USER=admin\nWEB_PASS=uji-coba-123\nV10_PORT=18000\n", encoding="utf-8")

from fastapi.testclient import TestClient  # noqa: E402

from v10.satpam import alerts, auth, server, supervisor, updater  # noqa: E402
from v10.satpam.core import cfg, mask  # noqa: E402
from v10.satpam.plates import find_plate  # noqa: E402
from v10.satpam.store import db  # noqa: E402

H = {"x-satpam": "1"}
app = TestClient(server.build(), base_url="http://127.0.0.1:18000")
console = TestClient(server.build_console(), base_url="http://127.0.0.1:18010", client=("127.0.0.1", 50000))

auth.first_admin()


def login(c, name="admin", pw="uji-coba-123"):
    return c.post("/api/login", json={"name": name, "password": pw}, headers=H)


def uji_impor_env():
    assert cfg.web_port == 18000 and "KODE" in cfg.rtsp_url
    assert "KODE%401" not in mask("gagal " + cfg.rtsp_url)


def uji_wajib_login():
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    for p in ("state", "events", "recordings", "settings", "live.jpg", "users"):
        assert c.get("/api/" + p).status_code in (401, 405), p
    assert login(c, pw="salah").status_code == 401


def uji_admin_dan_penonton():
    assert login(app).status_code == 200
    assert app.post("/api/mode", json={"mode": "siaga"}).status_code == 403, "tanpa header harus ditolak"
    assert app.post("/api/mode", json={"mode": "siaga"}, headers=H).json()["mode"] == "siaga"
    app.post("/api/mode", json={"mode": "normal"}, headers=H)
    assert "KODE" not in app.get("/api/settings").text
    assert app.post("/api/settings", json={"confidence": 5}, headers=H).status_code == 400
    assert app.post("/api/users", json={"name": "ibu", "password": "rahasia-ibu", "role": "penonton"}, headers=H).status_code == 200
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    assert login(c, "ibu", "rahasia-ibu").status_code == 200
    assert c.get("/api/state").status_code == 200
    assert c.get("/api/settings").status_code == 403
    assert c.post("/api/siren", json={"on": True}, headers=H).status_code == 403


def uji_layar_laptop():
    assert console.get("/healthz").json()["ok"]
    assert console.get("/healthz", headers={"Host": "jahat.example"}).status_code == 403
    assert console.post("/api/qr").status_code == 403, "tanpa kunci halaman harus ditolak"


def uji_kode_sekali_pakai():
    code = auth.new_code("penonton")
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    assert c.post("/api/pair", json={"code": code}, headers=H).status_code == 200
    assert c.get("/api/state").status_code == 200
    assert c.post("/api/pair", json={"code": code}, headers=H).status_code >= 400


def uji_email_admin_lama():
    from v10.satpam.core import BY_KEY
    assert BY_KEY["admin_emails"].default, "pemilik lama harus tetap bisa masuk walau .env tidak memuat ADMIN_EMAIL"
    cfg.update({"supabase_url": "https://contoh.supabase.co", "supabase_key": "k"})
    asli = alerts.http
    alerts.http = lambda url, body, *a, **k: json.dumps({"access_token": "x", "user": {"email": body["email"]}}).encode()
    try:
        c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
        assert login(c, BY_KEY["admin_emails"].default, "x" * 9).json()["role"] == "admin"
        assert login(c, "orang-lain@contoh.id", "x" * 9).status_code == 401
    finally:
        alerts.http = asli


def uji_atur_laptop_sendiri():
    from v10.satpam import selfset
    assert (selfset.PS1 / "pasang.ps1").is_file() and (selfset.PS1 / "saat-login.ps1").is_file()
    assert "RunAs" in selfset.setup_command(False)[-1]
    a = selfset.setup_command(True, True)[-1]
    assert "RunAs" not in a and a.endswith(" diam'")
    assert app.post("/api/autostart", headers=H).status_code == 200
    assert TestClient(server.build()).post("/api/autostart", headers=H).status_code == 401


def uji_plat():
    assert find_plate(["B 1234 XYZ"]) == "B 1234 XYZ"
    assert find_plate(["HALO"]) == "" and not find_plate(["B1 2345"]).endswith("S")


def uji_antrean_notifikasi():
    cfg.update({"telegram_token": "123456789:" + "a" * 35, "telegram_chat": "1"})
    asli, sent, offline = alerts.http, [], [True]

    def http(url, *a, **k):
        if offline[0]:
            raise OSError("internet mati")
        sent.append(url)
        return b'{"ok":true}'
    alerts.http = http
    stop = threading.Event()
    try:
        alerts.send("halo")
        threading.Thread(target=alerts.worker, args=("telegram", stop), daemon=True).start()
        time.sleep(1)
        assert alerts.status()["telegram"]["waiting"] == 1, "pesan harus tetap di antrean"
        offline[0] = False
        db.x("UPDATE outbox SET next=0")
        alerts._wake["telegram"].set()
        time.sleep(1.5)
        assert sent and alerts.status()["telegram"]["waiting"] == 0
    finally:
        stop.set()
        alerts.http = asli


def uji_bot_telegram():
    import urllib.error
    from v10.satpam import bot as b
    cfg.update({"telegram_token": "123456789:" + "a" * 35, "telegram_chat": "77"})
    asli, calls, bentrok = alerts.http, [], [True]
    now = int(time.time())
    msg = lambda i, chat, text, date=now: {"update_id": i, "message": {"chat": {"id": chat}, "from": {"first_name": "F"}, "text": text, "date": date}}
    queue = [msg(1, 77, "/foto", now - 4000), msg(2, 77, "/menu"), msg(3, 77, "/status"), msg(4, 99, "/menu"), msg(5, 99, "/sirine"),
             {"update_id": 6, "callback_query": {"id": "c", "data": "mode:siaga", "message": {"chat": {"id": 77}}, "from": {}}}]

    def http(url, body=None, *a, **k):
        m = url.rsplit("/", 1)[1]
        if m == "getUpdates":
            if bentrok[0]:
                bentrok[0] = False
                raise urllib.error.HTTPError(url, 409, "Conflict", {}, io.BytesIO(b"{}"))
            out = [u for u in queue if u["update_id"] >= body["offset"]]
            if not out:
                time.sleep(0.2)
            return json.dumps({"ok": True, "result": out}).encode()
        calls.append((m, body))
        return b'{"ok":true,"result":{}}'
    alerts.http, stop = http, threading.Event()
    try:
        threading.Thread(target=b.bot.loop, args=(stop,), daemon=True).start()
        time.sleep(1)
        assert "program lain" in b.state["error"]
        time.sleep(7.5)
        said = [(c["chat_id"], c["text"]) for m, c in calls if m == "sendMessage"]
        assert any(c == 77 and "Pilih perintah" in t for c, t in said), said
        assert any(c == 77 and "Mode:" in t for c, t in said), said
        assert sum(c == 99 for c, _ in said) == 1, "chat asing cukup dijawab sekali"
        assert cfg.mode == "siaga" and b.state["error"] == ""
        assert not any("Gambar belum ada" in t for _, t in said), "perintah lama harus dilewati"
    finally:
        stop.set()
        alerts.http = asli
        cfg.update({"mode": "normal"})


def uji_pembaruan():
    root = pathlib.Path(__file__).resolve().parents[1]

    def pack(rusak):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for p in [root / "__init__.py", *(root / "satpam").rglob("*")]:
                if p.is_file() and "__pycache__" not in p.parts:
                    z.writestr("r/v10/" + p.relative_to(root).as_posix(), b"def (" if rusak and p.name == "app.py" else p.read_bytes())
            z.writestr("r/v10/../../jahat.txt", "x")
        return b.getvalue()
    asli = alerts.http
    try:
        alerts.http = lambda *a, **k: pack(True)
        try:
            updater.install("a" * 40)
            raise AssertionError("versi rusak diterima")
        except OSError:
            pass
        alerts.http = lambda *a, **k: pack(False)
        updater.install("b" * 40)
    finally:
        alerts.http = asli
    assert supervisor.choose()[0] == "b" * 40
    assert not list(TMP.parent.glob("jahat.txt")) and not list(TMP.rglob("jahat.txt"))
    supervisor.save_state(bad=["b" * 40])
    assert supervisor.choose()[0] == ""


def uji_klik_update():
    """UPDATE_KE_V10_KLIK_GANDA.bat harus memakai folder v10 yang baru diisi, bukan versi unduhan sebelumnya."""
    asli = alerts.http
    supervisor.save_state(current="b" * 40, good="b" * 40, bad=[])
    assert supervisor.choose()[0] == "b" * 40
    try:
        alerts.http = lambda *a, **k: json.dumps({"sha": "d" * 40}).encode()
        updater.use_builtin()
    finally:
        alerts.http = asli
    assert supervisor.choose()[0] == "" and updater.current() == "d" * 40


def _adegan(step, secs, fps=5, t0=2e9):
    """Putar adegan buatan: step(detik) mengembalikan daftar (jenis, nama, kotak)."""
    import numpy as np
    from v10.satpam import detect
    d, hasil = detect.Detector(), []
    d._open = lambda kind, label, level, reasons, *a: hasil.append((label, level, list(reasons)))
    d._identify = lambda *a: None
    frame = np.zeros((720, 1280, 3), np.uint8)
    for i in range(int(secs * fps)):
        now = t0 + i / fps
        d.event = None
        d._tracks(frame, d.tracker.update([(k, n, b, 0.9) for k, n, b in step(i / fps)], now), now)
    return hasil


def _ada(hasil, alasan):
    return any(alasan in r for _, _, r in hasil)


def uji_deteksi_perilaku():
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal", "crowd": 3, "bag_seconds": 20})
    orang = lambda x, w=.08: ("orang", "Orang", (x, .3, x + w, .7))
    jalan, lari = _adegan(lambda t: [orang(.05 + t * .05)], 6), _adegan(lambda t: [orang(.05 + t * .45)], 2)
    assert not _ada(jalan, "berlari") and _ada(lari, "berlari")
    assert _ada(_adegan(lambda t: [orang(.1), orang(.4), orang(.7)], 2), "ramai")
    assert not _ada(_adegan(lambda t: [orang(.1), orang(.4)], 2), "ramai")
    tas = ("barang", "Tas", (.5, .6, .55, .7))
    assert _ada(_adegan(lambda t: [tas] + ([orang(.48)] if t < 5 else []), 32), "barang tertinggal")
    assert not _ada(_adegan(lambda t: [tas, orang(.48)], 40), "barang tertinggal"), "pemiliknya masih di dekatnya"
    motor = lambda x: ("kendaraan", "Motor", (x, .5, x + .1, .7))
    assert _ada(_adegan(lambda t: [motor(.3 if t < 130 else .3 + (t - 130) * .03)], 145), "motor yang parkir berpindah")
    assert not _adegan(lambda t: [motor(.3 + .01 * (int(t * 5) % 2))], 145), "motor parkir tidak dilaporkan"


def uji_garis_hitung():
    from v10.satpam.detect import Detector
    cfg.update({"zones": [{"type": "garis", "points": [[.5, 1], [.5, 0]]}]})
    db.set_meta("lewat", "")
    o = lambda x: [("orang", "Orang", (x, .3, x + .08, .7))]
    assert _ada(_adegan(lambda t: o(.2 + t * .1), 6), "masuk lewat garis")
    assert _ada(_adegan(lambda t: o(.8 - t * .1), 6), "keluar lewat garis")
    d = Detector.today()
    assert (d["in"], d["out"]) == (1, 1), d
    cfg.update({"zones": []})


def uji_kamera_ditutup():
    import numpy as np
    from v10.satpam import detect
    d, sent, asli = detect.Detector(), [], alerts.send
    terang = np.random.default_rng(0).integers(0, 255, (90, 160, 3), np.uint8).repeat(8, 0).repeat(8, 1)
    alerts.send = lambda *a, **k: sent.append(a[0])
    try:
        for t in range(20):
            d._tamper(terang, 1000 + t * 2)
        for t in range(3):
            d._tamper(terang // 60, 1040 + t * 2)
        assert not sent, "gelap sebentar belum dilaporkan"
        for t in range(3, 12):
            d._tamper(terang // 60, 1040 + t * 2)
        assert len(sent) == 1, sent
    finally:
        alerts.send = asli


def uji_satu_pengawas():
    a = supervisor.single_instance()
    assert a and supervisor.single_instance() is None
    a.close()
    b = supervisor.single_instance()
    assert b
    b.close()


if __name__ == "__main__":
    gagal = 0
    for name, f in [(n, f) for n, f in globals().items() if n.startswith("uji_")]:
        try:
            f()
            print("  OK  ", name[4:])
        except Exception as e:
            gagal += 1
            import traceback
            print("  GAGAL", name[4:], type(e).__name__, e, "baris", traceback.extract_tb(e.__traceback__)[-1].lineno)
    print("SEMUA LOLOS" if not gagal else f"{gagal} GAGAL")
    sys.exit(bool(gagal))
