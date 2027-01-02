"""Uji sistem baru (v10/pusat). Jalankan: python -m v10.tests.test_pusat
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

from v10.pusat import alerts, auth, server, supervisor, updater  # noqa: E402
from v10.pusat.core import cfg, mask  # noqa: E402
from v10.pusat.plates import find_plate  # noqa: E402
from v10.pusat.store import db  # noqa: E402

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
    from v10.pusat.core import BY_KEY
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
    from v10.pusat import selfset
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
    from v10.pusat import bot as b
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
        assert any(c == 77 and "🏠" in t and "versi" in t for c, t in said), said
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
            for p in [root / "__init__.py", *(root / "satpam").rglob("*"), *(root / "pusat").rglob("*")]:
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
    try:  # repo ini memakai nomor versi 64 huruf
        supervisor.save_state(current="", baseline="c" * 64)
        alerts.http = lambda *a, **k: json.dumps({"sha": "d" * 64, "commit": {"message": "baru"}}).encode()
        assert updater.check() == "d" * 64
        alerts.http = lambda *a, **k: pack(False)
        updater.install("d" * 64)
        assert supervisor.choose()[0] == "d" * 64
    finally:
        alerts.http = asli
        supervisor.save_state(current="", bad=[], baseline="", previous="")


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
    from v10.pusat import detect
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
    from v10.pusat.detect import Detector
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
    from v10.pusat import detect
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


def uji_profil_orang():
    import numpy as np
    from v10.pusat import detect, profile
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal", "vehicle_seconds": 10, "loiter_seconds": 20, "bag_seconds": 3600})
    f = np.full((720, 1280, 3), 110, np.uint8)
    f[290:400, 380:520], f[400:540, 380:520] = (30, 30, 200), (20, 20, 20)      # baju merah, celana hitam (BGR)
    assert profile.clothes(f, (.3, .3, .4, .75)) == ("merah", "hitam")
    assert profile.colorless(np.repeat(f[:, :, :1], 3, 2)) and not profile.colorless(f)
    tubuh = lambda lutut, tangan: [[50, 10]] + [[50, 8]] * 4 + [[40, 30], [60, 30], [40, 50], [60, 50], [40, tangan], [60, tangan], [45, 80], [55, 80], [45, lutut], [55, lutut], [45, 160], [55, 160]]
    yakin = [.9] * 17
    assert profile.posture(tubuh(120, 70), yakin) == "berdiri"
    assert profile.posture(tubuh(85, 70), yakin) == "jongkok"
    assert profile.posture(tubuh(120, 2), yakin) == "angkat tangan"
    bolak = [(t, .2 + .3 * abs((t % 8) / 4 - 1), .7) for t in range(24)]
    assert profile.turns(bolak) >= 2 and profile.turns([(t, .1 + t * .05, .7) for t in range(15)]) == 0
    orang = lambda x: ("orang", "Orang", (x, .3, x + .08, .7))
    motor = ("kendaraan", "Motor", (.5, .5, .65, .72))
    dekat = _adegan(lambda t: [motor] + ([orang(.53)] if t > 125 else []), 145)
    assert dekat and detect.detector is not None
    d = detect.Detector()
    d._open = lambda *a: None
    d._identify = lambda *a: None
    t0, pisau = 3e9, ("benda", "Pisau", (.36, .5, .38, .55), .8)
    for i in range(4):
        d.event = None
        d._tracks(f, d.tracker.update([(*orang(.3), .9)], t0 + i), t0 + i, [pisau])
    p = d.tracker.tracks[0].profile
    assert p["items"] == ["Pisau"] and p["score"] >= 40 and p["level"] == "waspada", p
    for lv, rs, known, lo, hi in ((0, [], False, 0, 39), (1, ["berlari"], False, 40, 74), (2, [], False, 75, 100), (0, ["jam rawan"], True, 0, 15)):
        assert lo <= profile.score(lv, rs, known) <= hi


def uji_lama_di_dekat_motor():
    from v10.pusat import detect
    alasan = []
    asli, detect.Detector._extend = detect.Detector._extend, lambda self, t, level, reasons, *a: alasan.extend(reasons)
    try:
        d = detect.Detector()
        d._open = lambda kind, label, level, reasons, *a: alasan.extend(reasons)
        d._identify = lambda *a: None
        import numpy as np
        f = np.zeros((720, 1280, 3), np.uint8)
        for i in range(145 * 4):
            now = 4e9 + i / 4
            d.event = None
            dets = [("kendaraan", "Motor", (.5, .5, .65, .72), .9)] + ([("orang", "Orang", (.53, .3, .61, .7), .9)] if i > 125 * 4 else [])
            d._tracks(f, d.tracker.update(dets, now), now)
    finally:
        detect.Detector._extend = asli
    assert "lama di dekat kendaraan parkir" in alasan


def uji_gerakan_instan():
    import numpy as np
    from v10.pusat import detect
    cfg.update({"mode": "normal", "detect_tamper": False, "zones": []})
    d, buka = detect.Detector(), []
    d._open = lambda *a: buka.append(a[5])
    f = np.full((720, 1280, 3), 90, np.uint8)
    for i in range(20):
        d.step(f, 5e9 + i / 8)
    for i in range(20, 30):
        g = f.copy()
        x = (i - 20) * 40
        g[300:500, x:x + 120] = 220
        d.step(g, 5e9 + i / 8)
    assert any(b["kind"] == "gerakan" for b in d.boxes), "gerakan harus langsung tampil"
    assert buka and buka[0] - (5e9 + 20 / 8) < 1, "gerakan harus tercatat dalam satu detik"
    cfg.update({"detect_tamper": True})


def uji_telegram_lengkap():
    import hashlib
    import hmac
    import urllib.parse
    from v10.pusat import bot as b
    db.x("INSERT OR IGNORE INTO presets(id,name,token,home) VALUES(77,'Gerbang','t',0)")
    for ketik, tombol in {"/menu": "menu", "/foto@satpam_bot": "photo", "/dengar 20": "listen:20", "/lampu mati": "light:off", "/ptz kiri": "ptz:kiri", "/preset gerbang": "preset:77", "/motion sensitif": "motion:sensitif",
                          "/sirine off": "siren:off", "/ai siapa datang?": "ai:siapa datang?", "/pdf": "report", "/aneh": "", "/": "", "/siaga off": "mode:normal", "/privasi on": "mode:privasi", "/sirine auto": "set:siren_auto:on", "/patroli 30": "patrol:30", "/putar kiri": "ptz:kiri", "/kejadian bahaya": "events:penting"}.items():
        assert b.command(ketik) == tombol, (ketik, b.command(ketik))
    for c, _ in b.COMMANDS:
        assert b.command("/" + c), c
    cfg.update({"telegram_token": "1:uji", "telegram_chat": "42"})
    kirim, asli, b.tg = [], b.tg, lambda m, **k: kirim.append((m, k)) or {}
    try:
        for tombol in ("menu", "events", "presets", "faces", "plates", "motion:sensitif", "ai:", "reset:ask", "reset:yes", "live"):
            try:
                b.bot.act(42, tombol, "uji")
            except RuntimeError as e:
                assert "tersambung" in str(e), e  # /live tanpa link mencoba video, kamera memang mati di sini
        assert cfg.motion_area == .35 and len(kirim) >= 10
        kirim.clear()
        cfg.update({"public_url": "https://cctv.contoh.id"})
        b.bot.act(42, "live", "uji")
        assert kirim[0][1]["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"].startswith("https://")
    finally:
        b.tg = asli

    def data(uid, token="1:uji", at=None):
        d = {"auth_date": str(int(at or time.time())), "query_id": "q", "user": json.dumps({"id": uid, "first_name": "F"})}
        k = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        d["hash"] = hmac.new(k, "\n".join(f"{x}={d[x]}" for x in sorted(d)).encode(), hashlib.sha256).hexdigest()
        return urllib.parse.urlencode(d)
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    masuk = lambda s: c.post("/api/telegram", json={"data": s}, headers=H).status_code
    auth._fails.clear()
    assert masuk(data(43)) == 401 and masuk(data(42, "1:palsu")) == 401 and masuk(data(42, at=time.time() - 7200)) == 401 and masuk("rusak") == 401
    assert c.get("/api/state").status_code == 401
    assert masuk(data(42)) == 200 and c.get("/api/settings").status_code == 200
    auth._fails.clear()
    cfg.update({"telegram_token": "", "telegram_chat": "", "public_url": ""})


def uji_semua_tombol_telegram():
    """Tekan setiap tombol yang pernah dikirim bot, mulai dari menu, perintah ketikan, dan tombol sistem lama. Semuanya harus dijawab."""
    import re
    import urllib.error
    from v10.pusat import app as aplikasi, bot as b, camera
    kirim, foto, semula = [], TMP / "contoh.mp4", dict(cfg._v)
    foto.write_bytes(b"x" * 100)

    def tg(m, **k):
        if m == "getFile":
            return {"result": {"file_path": "a/b.jpg"}}
        if m == "editMessageText" and k["message_id"] == 404:
            raise OSError("pesan terlalu lama")
        kirim.append((m, k))
        return {}

    class Rekam:
        def __init__(self, *a, **k):
            pass

        def done(self, *a):
            foto.write_bytes(b"x" * 100)
            return foto
    ganti = [(b, "tg", tg), (b, "Shot", Rekam), (camera.hub, "photo", lambda: b"jpg"), (camera.hub, "play", lambda *a: (True, "Diputar")), (camera, "to_wav", lambda *a: b"w"), (camera, "light", lambda on: (True, "Lampu")),
             (camera.ezviz, "quiet", lambda: (True, "Senyap")), (camera.keeper, "hunt", lambda: (False, "Tidak ada")), (b.detector, "analyze", lambda: {"items": [], "photo": b"jpg"}), (b.detector.faces, "add", lambda n, r: (True, f"Wajah {n} tersimpan")),
             (aplikasi, "sweep", lambda: ""), (aplikasi, "reboot", lambda w: "Dimulai ulang"), (aplikasi, "shutdown", lambda *a: None), (b.updater, "apply", lambda **k: "Sudah versi terbaru"), (alerts, "http", lambda *a, **k: b"raw"),
             (b.cuaca, "refresh", lambda *a: None), (b.vault, "restore_db", lambda: "2027-01-01"), (b.time, "sleep", lambda s: None), *[(camera.ptz, n, f) for n, f in (("move", lambda *a: None), ("goto", lambda *a: None), ("stop", lambda: None), ("remove", lambda i: None), ("save", lambda n, h=False: {"name": n}))]]
    asli = [(o, n, getattr(o, n)) for o, n, _ in ganti]
    for o, n, f in ganti:
        setattr(o, n, f)
    cfg.update({"telegram_token": "1:uji", "telegram_chat": "42", "siren_camera": False, "siren_light": False})
    eid = db.add_event("orang", "Orang", "waspada", ["jam rawan"])
    db.set_event(eid, clip="uji/klip.mp4")
    try:
        nomor = iter(range(1, 10 ** 6))

        def tekan(data, mid=7):
            kirim.clear()
            b.bot.handle({"callback_query": {"id": str(next(nomor)), "data": data, "from": {"first_name": "F"}, "message": {"message_id": mid, "chat": {"id": 42}}}})
            return [k for k in kirim if k[0] != "answerCallbackQuery"]

        def tulis(**isi):
            kirim.clear()
            b.bot.handle({"message": {"message_id": 1, "chat": {"id": 42}, "from": {"first_name": "F"}, "date": time.time(), **isi}})
            return list(kirim)

        def periksa(asal, hasil):
            assert hasil, f"{asal} tidak dijawab"
            kata = " ".join(str(k.get("text") or k.get("caption") or "") for _, k in hasil)
            assert "tidak dikenal" not in kata and "Belum berhasil" not in kata, (asal, kata[:200])
            return {t["callback_data"] for _, k in hasil for r in (k.get("reply_markup") or {}).get("inline_keyboard", []) for t in r if "callback_data" in t}
        sumber = (pathlib.Path(b.__file__).parent)
        antre = {"menu"} | {"cb:" + k for k in b.OLD} | {"cb:preset_77"}
        antre |= {x for f in ("app.py", "siren.py", "updater.py", "detect.py") for x in re.findall(r'\("[^"]+", "([a-z]+(?::[a-z]+)?)"\)', (sumber / f).read_text(encoding="utf-8")) if x.split(":")[0] in ("siren", "photo", "menu", "link", "update")}
        lama = (sumber.parent / "backend" / "services").glob("*.py")
        for x in {x for f in lama for x in re.findall(r'"callback_data": "(cb:\w+)"', f.read_text(encoding="utf-8"))}:
            assert x[3:] in b.OLD, f"tombol lama {x} belum punya fungsi"
        for c, _ in b.COMMANDS:
            antre |= periksa("/" + c, tulis(text="/" + c))
        sudah = set()
        while antre - sudah:
            t = sorted(antre - sudah)[0]
            sudah.add(t)
            antre |= periksa(t, tekan(t))
        assert len(sudah) > 90, len(sudah)
        assert periksa("menu lama", tekan("settings", 404))
        for t in ("/sirine auto", "/sirine manual", "/siaga off", "/privasi off", "/malam siaga", "/malam biasa", "/patroli 30", "/patroli off", "/update off", "/update on", "/ezviz", "/ezviz diam", "/ezviz set a@b.id rahasia id", "/preset simpan Pagar", "/jaga Budi", "/serah kunci di laci", "/kota Bandung", "/mingguan", "foto", "lampu mati", "apa kabar rumah malam ini?"):
            periksa(t, tulis(text=t))
        assert cfg.mode == "normal" and cfg.ezviz_account == "a@b.id"
        assert "tidak dikenal" in str(tulis(text="/ngawur")) and "tidak dikenal" in str(tekan("ngawur:1"))
        periksa("suara", tulis(voice={"file_id": "v"}))
        periksa("stiker", tulis(sticker={}))
        assert "Siapa nama" in str(tulis(photo=[{"file_id": "f"}])) and "Wajah Budi tersimpan" in str(tulis(text="Budi"))
        assert "Wajah Ani tersimpan" in str(tulis(photo=[{"file_id": "f"}], caption="wajah Ani"))
        tekan("duty:on:")
        assert "Ani mulai berjaga" in str(tulis(text="Ani"))
        b.komando.end_duty()
        periksa("laporan", tekan(f"inc:lihat:{eid}"))
        tekan("savepos:")
        assert "Posisi Gerbang Depan tersimpan" in str(tulis(text="Gerbang Depan"))

        def basi(m, **k):
            if m == "answerCallbackQuery":
                raise urllib.error.HTTPError("u", 400, "query is too old", {}, io.BytesIO(b""))
            return tg(m, **k)
        b.siren.stop("uji")
        b.tg = basi
        assert "tidak dijalankan" in str(tekan("siren:on")) and not b.siren.active, "sirine tidak boleh menyala dari tombol yang basi"
    finally:
        for o, n, f in asli:
            setattr(o, n, f)
        b.siren.stop("uji")
        b.siren._snooze = 0
        db.x("DELETE FROM events WHERE id=?", eid)
        cfg._v = semula  # semua saklar sudah ditekan


def uji_layar_telegram():
    """Satu layar berubah di tempat, peringatan tidak ditimpa, dan versi baru diumumkan sekali."""
    import urllib.error
    from v10.pusat import VERSION, app as aplikasi, bot as b, camera
    semula, kirim, galat = dict(cfg._v), [], []
    nomor = iter(range(100, 999))

    def tg(m, **k):
        if galat and m.startswith("edit"):
            raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(galat[0]))
        kirim.append((m, k))
        return {"result": {"message_id": next(nomor)}} if m.startswith("send") else {"result": {}}
    asli = (b.tg, camera.hub.photo, camera.reader.online)
    b.tg, camera.hub.photo, camera.reader.online = tg, lambda: b"jpg", lambda: True
    cfg.update({"telegram_token": "1:uji", "telegram_chat": "42,-5", "public_url": "https://cctv.contoh.id"})

    def tekan(data, mid, chat=42, photo=True):
        kirim.clear()
        b.bot.handle({"callback_query": {"id": "1", "data": data, "from": {}, "message": {"message_id": mid, "chat": {"id": chat}, **({"photo": [1]} if photo else {})}}})
        return [(m, k) for m, k in kirim if m != "answerCallbackQuery"]
    try:
        db.set_meta("bot_versi", "")
        b.bot.welcome()
        assert [m for m, _ in kirim] == ["sendMessage", "sendPhoto"] and VERSION in kirim[0][1]["text"] and "keyboard" in kirim[0][1]["reply_markup"]
        assert VERSION in kirim[1][1]["caption"]
        kirim.clear()
        b.bot.welcome()
        assert not kirim, "salam hanya sekali"
        layar = 101
        for data, cara in (("go:aman", "editMessageCaption"), ("mode:siaga", "editMessageCaption"), ("menu", "editMessageMedia"), ("photo", "editMessageMedia"), ("go:kamera", "editMessageMedia")):
            r = tekan(data, layar)
            assert [m for m, _ in r] == [cara] and r[0][1]["message_id"] == layar, (data, r)
        kembali = [t["callback_data"] for t in tekan("photo", layar)[0][1]["reply_markup"]["inline_keyboard"][-1]]
        assert kembali == ["go:lihat", "menu"]
        assert [m for m, _ in tekan("menu", 5)] == ["sendPhoto"], "pesan peringatan tidak boleh ditimpa"
        assert [m for m, _ in tekan("menu", layar, -5)] == ["sendPhoto"], "nomor pesan berlaku per chat"
        assert "web_app" not in str(tekan("menu", 5, -5)) and "web_app" in str(tekan("menu", 5))
        galat.append(b"message is not modified")
        assert tekan("go:aman", layar) == []
        galat[0] = b"message to edit not found"
        assert [m for m, _ in tekan("go:aman", layar)] == ["sendMessage"]
        for tombol, isi in b.QUICK_KEYS.items():
            kirim.clear()
            b.bot.handle({"message": {"message_id": 1, "chat": {"id": 42}, "from": {}, "text": tombol}})
            assert kirim and "tidak dikenal" not in str(kirim), tombol
        db.add_event("orang", "Orang", "info", [])
        b.updater.state.update(fails=3, error="GitHub tidak menjawab")
        assert any("Pembaruan tidak berjalan" in p for p in aplikasi.status()["problems"])
    finally:
        b.tg, camera.hub.photo, camera.reader.online = asli
        b.updater.state.update(fails=0, error="")
        db.x("DELETE FROM events")
        cfg._v = semula


def uji_ringkasan_ai():
    from v10.pusat import ai, detect
    d, tanya, asli = detect.Detector(), [], ai.ask
    ev = {"kind": "orang", "level": "waspada", "label": "Orang", "who": "", "plate": "", "owner": "", "reasons": ["jam rawan"], "start": time.time() - 20, "seen": time.time(), "profile": {"activity": "berjalan", "top": "merah", "score": 45}}
    ai.ask = lambda prompt, *a, **k: tanya.append(prompt) or "Ringkas."
    try:
        cfg.update({"ai_keys": ""})
        assert d._story(ev) == ""
        cfg.update({"ai_keys": "kunci"})
        assert d._story(ev) == "Ringkas." and "baju merah" in tanya[0] and "45/100" in tanya[0]
        assert d._story({**ev, "level": "normal"}) == "", "kejadian biasa tidak diringkas beruntun"
    finally:
        ai.ask = asli
        cfg.update({"ai_keys": ""})


def uji_sirine_terus():
    from v10.pusat.siren import siren
    asli, alerts.send = alerts.send, lambda *a, **k: None
    try:
        cfg.update({"siren_hold": True, "siren_camera": False, "siren_light": False})
        siren.start("uji")
        assert siren.status()["hold"] and siren.status()["active"]
        siren.stop("uji")
        assert not siren.status()["active"] and not siren.status()["hold"]
        cfg.update({"siren_hold": False})
        siren.start("uji")
        assert 0 < siren.status()["left"] <= cfg.siren_seconds
        siren.stop("uji")
    finally:
        alerts.send = asli
        cfg.update({"siren_hold": True, "siren_camera": True, "siren_light": True})


def uji_laporan_lengkap():
    from v10.pusat import report
    now = time.time()
    for i in range(130):
        e = db.add_event("orang", "Orang", "waspada" if i % 9 == 0 else "normal", ["jam rawan"] if i % 9 == 0 else [], start=now - 3600 + i)
        db.set_event(e, profile={"activity": "berjalan", "top": "merah", "bottom": "hitam", "items": ["Ransel"], "score": i % 90}, end=now)
    db.seen_plate("B 1234 XYZ")
    a = db.add_event("sistem", "Kamera terputus", start=now - 600)
    b_ = db.add_event("sistem", "Kamera tersambung lagi", start=now - 300)
    assert abs(report.downtime(now - 3600, now) - 300) < 1
    pdf, _ = report.build(now - 7200, now + 1)
    assert pdf.read_bytes()[:4] == b"%PDF" and pdf.stat().st_size > 50_000
    assert db.events(1, kind="orang")[0]["profile"]["top"] == "merah"
    for x in (a, b_):
        db.x("DELETE FROM events WHERE id=?", x)


def uji_komando_kejadian():
    """Dari peringatan sampai selesai: berkas, pengingat, bukti, tombol darurat, dan angka kinerja."""
    from v10.pusat import camera, komando as k
    from v10.pusat.core import MEDIA
    kirim, asli = [], (alerts.send, camera.hub.photo, camera.hub.play)
    alerts.send = lambda *a, **b: kirim.append(a[0])
    camera.hub.photo, camera.hub.play = lambda: b"jpg", lambda *a: (True, "Diputar")
    now = time.time()
    buat = lambda label, level, why, kind="orang", lalu=0: db.add_event(kind, label, level, why, start=now - lalu)
    db.x("DELETE FROM incidents")
    db.x("DELETE FROM events")
    db.set_meta("komando_sejak", str(now - 80000))
    cfg.update({"escalate_minutes": 5, "contacts": "Pak RT 0812-3456-789, Satpam: 08129"})
    ids = []
    try:
        a = buat("Orang", "bahaya", ["saat siaga"], lalu=400)
        biasa = buat("Orang", "normal", [])
        putus = buat("Internet terputus", "waspada", [], "sistem", 500)
        pulih = buat("Internet tersambung lagi", "normal", [], "sistem", 100)
        ids += [a, biasa, putus, pulih]
        k.sync(now)
        buka = k.incidents()
        assert [i["id"] for i in buka if i["id"] in ids] == [a] and buka[0]["urgency"] == 4 and buka[0]["type"] == "kriminal", buka
        assert k.ensure(putus)["status"] == "pulih"
        assert sum("Belum diperiksa" in t for t in kirim) == 1, kirim
        k.sync(now + 5)
        assert sum("Belum diperiksa" in t for t in kirim) == 1, "pengingat kedua menunggu lebih lama"
        k.sync(now + 700)
        k.sync(now + 5000)
        assert sum("Belum diperiksa" in t for t in kirim) == 2, "paling banyak dua kali"
        i = k.act(a, "benar", "Budi")
        assert i["status"] == "ditangani" and i["officer"] == "Budi" and i["verified"]
        assert k.act(a, "langkah", "Budi", "1")["sop"][1]["done"]
        try:
            k.act(a, "kunci", "Budi")
            raise AssertionError("tanpa foto tidak bisa dikunci")
        except ValueError:
            pass
        (MEDIA / "uji").mkdir(exist_ok=True)
        (MEDIA / "uji" / "b.jpg").write_bytes(b"asli")
        db.set_event(a, photo="uji/b.jpg")
        assert k.act(a, "kunci", "Budi")["locked"] and k.check_evidence(a)[0]
        login(app)
        assert app.delete(f"/api/events/{a}", headers=H).status_code == 409 and db.event(a)
        (MEDIA / "uji" / "b.jpg").write_bytes(b"diubah")
        assert not k.check_evidence(a)[0]
        k.act(a, "selesai", "Budi", "Tamu salah alamat")
        assert a not in [x["id"] for x in k.incidents()]
        b_ = buat("Orang", "waspada", ["jam rawan"], lalu=60)
        ids.append(b_)
        k.sync(now)
        k.act(b_, "palsu", "Budi")
        v = {x["key"]: x for x in k.kpi(now - 3600, now + 60)}
        assert v["false"]["value"] == 50 and v["checked"]["value"] == 100 and v["false"]["ok"] is False, v
        k.start_duty("Budi")
        d = k.emergency("Budi")
        ids.append(d["id"])
        assert d["urgency"] == 4 and d["event"]["photo"] and any("DARURAT" in t and "0812" in t for t in kirim)
        teks = k.end_duty("kunci di laci")
        assert "Tombol darurat" in teks and "kunci di laci" in teks and not k.on_duty()
    finally:
        from v10.pusat.siren import siren
        siren.stop("uji")
        siren._snooze = 0
        time.sleep(.2)
        alerts.send, camera.hub.photo, camera.hub.play = asli
        for x in ids:
            db.x("DELETE FROM events WHERE id=?", x)
        db.x("DELETE FROM incidents")


def uji_peran_petugas():
    login(app)
    assert app.post("/api/users", json={"name": "satpam1", "password": "rahasia-satpam", "role": "petugas"}, headers=H).status_code == 200
    c, v = (TestClient(server.build(), base_url="http://127.0.0.1:18000") for _ in range(2))
    assert login(c, "satpam1", "rahasia-satpam").status_code == 200 and login(v, "ibu", "rahasia-ibu").status_code == 200
    eid = db.add_event("orang", "Orang", "waspada", ["jam rawan"])
    assert c.get("/api/command").status_code == 200 and v.get("/api/command").status_code == 403
    assert c.post(f"/api/incidents/{eid}", json={"do": "benar"}, headers=H).json()["officer"] == "satpam1"
    assert c.post(f"/api/incidents/{eid}", json={"do": "lepas"}, headers=H).status_code == 403
    assert c.get("/api/settings").status_code == 403 and c.post("/api/mode", json={"mode": "privasi"}, headers=H).status_code == 403
    assert v.post(f"/api/incidents/{eid}", json={"do": "palsu"}, headers=H).status_code == 403
    db.x("DELETE FROM events WHERE id=?", eid)
    db.x("DELETE FROM incidents")


def uji_dua_langkah():
    assert auth.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30) == "287082", "contoh resmi RFC 6238"
    login(app)
    s = app.post("/api/users/ibu/2fa", json={}, headers=H).json()["secret"]
    assert app.post("/api/users/ibu/2fa", json={"code": "000"}, headers=H).status_code == 400 and not auth.two_factor("ibu")
    kode = auth.totp(s, int(time.time() // 30))
    assert app.post("/api/users/ibu/2fa", json={"code": kode}, headers=H).status_code == 200
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    masuk = lambda k: c.post("/api/login", json={"name": "ibu", "password": "rahasia-ibu", "code": k}, headers=H)
    assert "Kode 6 angka" in masuk("").json()["detail"]
    kode = auth.totp(s, int(time.time() // 30))
    assert masuk(kode).status_code == 200 and masuk(kode).status_code == 401, "satu kode sekali pakai"
    auth.two_factor_off("ibu")
    assert masuk("").status_code == 200
    auth._fails.clear()


def uji_listrik_internet():
    from v10.pusat import komando as k
    kirim, asli = [], alerts.send
    alerts.send = lambda *a, **b: kirim.append(a[0])
    db.x("DELETE FROM health")
    try:
        w, t = k.Watch(), time.time() - 600
        w.last = t
        for n in range(40):
            putus, padam = 10 <= n < 20, 12 <= n < 24
            w.tick(t + n * 15, True, True, n % 2 == 0, True, not putus, not padam, 15 if n > 18 else 90)
        assert sum("Internet rumah tersambung lagi" in x for x in kirim) == 1 and sum("Listrik padam" in x for x in kirim) == 1, kirim
        assert sum("Baterai laptop CCTV tinggal" in x for x in kirim) == 1 and sum("Listrik menyala lagi" in x for x in kirim) == 1
        a = k.availability(t, t + 600)
        assert a["cam"] == 100 and 45 < a["rec"] < 55 and 70 < a["net"] < 80, a
    finally:
        alerts.send = asli
        db.x("DELETE FROM health")
        db.x("DELETE FROM events WHERE kind='sistem'")


def uji_arah_parkir_hitung():
    db.x("DELETE FROM counts")
    motor = lambda x: [("kendaraan", "Motor", (x, .5, x + .1, .7))]
    cfg.update({"zones": [{"type": "searah", "points": [[.5, 1], [.5, 0]]}], "detect_odd": False})
    assert _ada(_adegan(lambda t: motor(.8 - t * .1), 6), "salah arah") and not _ada(_adegan(lambda t: motor(.1 + t * .1), 6), "salah arah")
    assert {r["what"]: r["n"] for r in db.q("SELECT what,n FROM counts")} == {"Motor": 2}
    cfg.update({"zones": [{"type": "parkir", "points": [[.4, .4], [.9, .4], [.9, .9], [.4, .9]]}], "park_seconds": 20})
    datang = lambda t: motor(min(.55, .1 + t * .1))
    assert not _ada(_adegan(datang, 15), "parkir di area terlarang") and _ada(_adegan(datang, 40), "parkir di area terlarang")
    assert sum("parkir di area terlarang" in r for _, _, r in _adegan(datang, 200)) == 1, "dilaporkan sekali"
    cfg.update({"zones": [], "detect_odd": True})


def uji_indikasi_api():
    import numpy as np
    from v10.pusat import detect
    rng = np.random.default_rng(1)

    def putar(gambar):
        d, hasil = detect.Detector(), []
        d._open = lambda kind, *a: hasil.append(kind)
        for i in range(40):
            d._fire(gambar(i), 6e9 + i / 2)
        return hasil
    dasar = np.full((180, 320, 3), 60, np.uint8)

    def api(i):
        f = dasar.copy()
        for x in range(140, 180):
            f[120 - int(rng.integers(10, 50)):120, x] = (60, 160, 250)
        return f

    def lampu(i):
        f = dasar.copy()
        f[80:110, 140:180] = (60, 160, 250)
        return f

    def lewat(i):
        f = dasar.copy()
        f[80:110, 5 + i * 6:45 + i * 6] = (60, 160, 250)
        return f
    assert putar(api) == ["api"] and not putar(lampu) and not putar(lewat) and not putar(lambda i: np.repeat(api(i)[..., :1], 3, 2))


def uji_cuaca_gempa():
    from v10.pusat import cuaca as c
    kirim, asli, now = [], (alerts.send, alerts.http), time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now - 300))
    gempa = {"DateTime": iso, "Magnitude": "5.6", "Kedalaman": "10 km", "Wilayah": "Dekat Cianjur", "Potensi": "Tidak berpotensi tsunami", "Coordinates": "-6.86,107.01"}
    lain = {"DateTime": iso.replace("+00:00", "Z"), "Magnitude": "4.0", "point": {"coordinates": "140.1,-2.5"}, "Wilayah": "Papua"}
    assert c.parse_quakes({"Infogempa": {"gempa": gempa}})[0]["lat"] == -6.86 and c.parse_quakes({"gempa": [lain]})[0]["lon"] == 140.1
    tulis = time.strftime("%Y-%m-%dT%H:%M:%S+07:00", time.gmtime(now - 300 + 7 * 3600))
    assert c.parse_quakes({**gempa, "DateTime": tulis})[0]["at"] == int(now - 300)

    def http(url, *a, **k):
        if "geocoding" in url:
            return json.dumps({"results": [{"latitude": -6.92, "longitude": 107.6, "name": "Bandung", "admin1": "Jawa Barat"}]}).encode()
        if "open-meteo" in url:
            return json.dumps({"current": {"temperature_2m": 24, "precipitation": 1, "weather_code": 63, "wind_gusts_10m": 20}, "daily": {"precipitation_sum": [72], "precipitation_probability_max": [90], "wind_gusts_10m_max": [30], "weather_code": [65]}}).encode()
        if "www.bmkg" in url:
            raise OSError("alamat baru mati, pakai cadangan")
        return json.dumps({"Infogempa": {"gempa": [gempa, lain] if "dirasakan" in url else gempa}}).encode()
    alerts.send, alerts.http = (lambda *a, **b: kirim.append(a[0])), http
    try:
        cfg.update({"city": "Bandung"})
        db.set_meta("cuaca_kabar", "")
        db.set_meta("gempa_kabar", "0")
        c.refresh()
        c.refresh()
        assert len(kirim) == 2 and "72 mm" in kirim[0] and "M5.6" in kirim[1] and "BMKG" in kirim[1], kirim
        assert 60 < c.state["quakes"][0]["km"] < 70 and "Bandung" in c.text()
    finally:
        alerts.send, alerts.http = asli
        cfg.update({"city": ""})
        db.x("DELETE FROM events WHERE kind='sistem'")


def uji_area_privasi():
    import numpy as np
    from v10.pusat.core import blur_filter, blur_zones
    f = np.full((100, 200, 3), 200, np.uint8)
    assert blur_zones(f) is f and blur_filter() == ""
    cfg.update({"zones": [{"type": "samar", "points": [[0, 0], [.5, 0], [.5, .5], [0, .5]]}]})
    g = blur_zones(f)
    assert g[10, 10, 0] == 40 and g[90, 190, 0] == 200 and f[10, 10, 0] == 200 and "drawbox" in blur_filter()
    cfg.update({"zones": []})


def uji_laporan_berkala():
    from v10.pusat import report
    t = lambda *a: time.mktime((*a, 0, 0, 0, 0, 0, -1))
    assert report.months_back(t(2027, 1, 1)) == t(2026, 12, 1) and report.months_back(t(2027, 3, 1)) == t(2027, 2, 1)
    pdf, teks = report.build(report._day(time.time() - 6 * 86400), time.time(), "mingguan")
    assert "mingguan" in pdf.name and "mingguan" in teks and pdf.stat().st_size > 20_000


def _gudang():
    """Drive tiruan yang bersih, dan laptop yang bersih."""
    import shutil
    from v10.pusat import core, drive, vault
    from v10.tests.drive_tiruan import Drive
    d = Drive()
    drive.API = f"http://127.0.0.1:{d.port}"
    drive.FILES, drive.TOKEN = drive.API + "/drive/v3/files", drive.API + "/token"
    drive.forget()
    for t in ("vault", "uploads", "recordings", "events", "outbox"):
        db.x(f"DELETE FROM {t}")
    db.x("DELETE FROM meta WHERE k IN ('v30','drive_dikenali','salinan') OR k LIKE 'ingat_%'")
    for p in (core.MEDIA, core.RECORDINGS, core.DATA / "laporan", vault.CACHE, core.OLD_DATA / "foto", core.OLD_DATA / "rekaman"):
        shutil.rmtree(p, ignore_errors=True)
    core.setup_dirs()
    cfg.update({"gdrive_mode": "semua", "gdrive_client_id": "a", "gdrive_client_secret": "b", "gdrive_refresh_token": "c", "delete_after_upload": True})
    vault.state.update(error="", why="", checked=0.0, waiting=0, oldest=0.0)
    db.set_meta("salinan", time.strftime("%Y-%m-%d"))
    return d


def _berkas(p, isi, umur=3600):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(isi)
    os.utime(p, (time.time() - umur,) * 2)
    return p


def _rekaman(umur, isi, catat=True):
    from v10.pusat import core
    at = time.time() - umur
    p = _berkas(core.RECORDINGS / time.strftime("%Y-%m-%d_%H-%M-%S.mp4", time.localtime(at)), isi, umur - 60)
    if catat:
        db.x("INSERT INTO recordings(name,start,seconds,bytes) VALUES(?,?,60,?)", p.name, at, len(isi))
    return p


def uji_gudang_kirim_hapus():
    from v10.pusat import core, vault
    d, stop = _gudang(), threading.Event()
    r1, baru, mentah = _rekaman(7200, b"r" * 5000), _rekaman(200, b"b" * 3000), _rekaman(100, b"m" * 100, catat=False)
    eid = db.add_event("orang", "Orang", photo="2027-01/a.jpg")
    db.set_event(eid, clip="2027-01/a.mp4", end=time.time() - 3000)
    foto, klip = _berkas(core.MEDIA / "2027-01/a.jpg", b"foto"), _berkas(core.MEDIA / "2027-01/a.mp4", b"klip" * 900)
    buka = db.add_event("orang", "Orang", photo="2027-01/buka.jpg")
    foto2 = _berkas(core.MEDIA / "2027-01/buka.jpg", b"belum final")
    pdf, antre = _berkas(core.DATA / "laporan/laporan-2027-01-01.pdf", b"pdf"), _berkas(core.DATA / "laporan/laporan-antre.pdf", b"antre")
    db.x("INSERT INTO outbox(channel,kind,file,created,next) VALUES('telegram','document',?,0,0)", str(antre))
    d.mode = "sebagian"
    vault.tick(stop)
    hari = time.strftime("%Y-%m-%d", time.localtime(time.time() - 7200))
    assert f"CCTV-Satpam/rekaman/{hari}/{r1.name}" in d.paths() and "CCTV-Satpam/laporan/laporan-2027-01-01.pdf" in d.paths(), d.paths()
    assert not any(p.exists() for p in (r1, foto, klip, pdf)), "sudah aman di Drive, jadi dihapus dari laptop"
    assert foto2.exists() and not any("buka.jpg" in x for x in d.paths()), "foto kejadian yang masih berlangsung belum final"
    assert mentah.exists() and not any(mentah.name in x for x in d.paths()), "segmen yang masih ditulis"
    assert baru.exists() and antre.exists() and any(baru.name in x for x in d.paths()), "terkirim, tetapi masih dipakai"
    assert all(f["raw"] in (b"r" * 5000, b"b" * 3000, b"foto", b"klip" * 900, b"pdf", b"antre") for f in d.files.values() if f["raw"] is not None)
    n = len(d.paths())
    vault.tick(stop)
    assert len(d.paths()) == n, "tidak dikirim dua kali"
    # diputar dari Drive
    login(app)
    hasil = app.get("/api/recordings", params={"day": hari}).json()
    assert r1.name in [x["name"] for x in hasil["items"]] and hari in hasil["days"]
    x = app.get(f"/api/recordings/{r1.name}", headers={"Range": "bytes=10-19"})
    assert x.status_code == 206 and x.content == b"r" * 10 and x.headers["content-range"] == "bytes 10-19/5000"
    assert app.get(f"/api/media/{eid}/photo").content == b"foto" and app.get(f"/api/media/{eid}/clip").content == b"klip" * 900
    assert app.get("/api/recordings/2020-01-01_00-00-00.mp4").status_code == 404 and app.get("/api/recordings/..%2f..%2fconfig.json").status_code == 404
    # bukti dikunci saat internet mati tidak boleh disebut hilang
    from v10.pusat import komando
    import shutil
    komando.act(eid, "kunci", "uji")
    assert komando.check_evidence(eid)[0]
    shutil.rmtree(vault.CACHE)
    d.mode = "putus"
    try:
        komando.check_evidence(eid)
        raise AssertionError("harus bilang belum bisa dibuka")
    except RuntimeError as e:
        assert "internet" in str(e)
    assert app.get(f"/api/recordings/{r1.name}").status_code == 503
    d.mode = ""
    # hapus kejadian ikut menghapus di Drive
    komando.act(eid, "lepas", "uji")
    assert app.delete(f"/api/events/{eid}", headers=H).json()["ok"]
    vault.tick(stop)
    assert not any("/a.jpg" in x or "/a.mp4" in x for x in d.paths())
    db.x("DELETE FROM events WHERE id=?", buka)


def uji_gudang_gangguan():
    """Dalam keadaan apa pun, file di laptop tidak hilang sebelum salinannya di Drive terbukti sama."""
    from v10.pusat import drive, vault
    d, stop = _gudang(), threading.Event()
    p = _rekaman(7200, b"z" * 4000)
    for mode, why in (("putus", "internet"), ("izin", "izin"), ("rusak", "lain")):
        vault._rest.clear()
        vault.state["streak"] = 4      # kegagalan kelima berturut-turut menghentikan kiriman
        drive.forget()
        d.mode = mode
        try:
            vault.tick(stop)
            raise AssertionError(mode)
        except Exception as e:
            x = drive.explain(e)
            assert x.why == why, (mode, x.why, str(e))
        assert p.exists() and not vault.row("rekaman/" + p.name), mode
    assert not d.paths(), "salinan rusak dibuang dari Drive"
    vault.state.update(why="izin", error="x")
    assert "Izin Google Drive habis" in vault.problem()
    vault.state.update(why="", error="")
    # listrik mati tepat setelah terkirim, sebelum dicatat: tidak dikirim dua kali
    d.mode = ""
    vault.state["streak"] = 0
    drive.upload(p, vault._home(p, "", "rekaman"), *drive.fingerprint(p), stop)
    vault.tick(stop)
    assert len(d.paths()) == 1 and not p.exists() and vault.row("rekaman/" + p.name)
    # Drive rusak isinya saat diambil
    f = next(f for f in d.files.values() if f["raw"])
    f["raw"] = b"y" * 4000
    try:
        vault.fetch("rekaman/" + p.name)
        raise AssertionError
    except drive.DriveError:
        pass


def uji_gudang_penuh():
    from v10.pusat import core, vault
    from v10.pusat.record import recorder
    d, stop = _gudang(), threading.Event()
    cfg.update({"drive_reserve_gb": .5})
    for i in range(6):
        k = f"rekaman/{time.strftime('%Y-%m-%d_%H-%M-%S.mp4', time.localtime(time.time() - (10 - i) * 86400))}"
        vault.note(k, "rekaman", d.add(k[8:], "x", b"1")["id"], 200_000_000, "m", time.time() - (10 - i) * 86400)
    vault.note("2027-01/penting.jpg", "kejadian", d.add("penting.jpg", "x", b"1")["id"], 900_000_000, "m", 1)
    d.limit, d.other = 10 ** 10, 10 ** 10 - 300_000_000
    vault.make_room(stop)
    sisa = db.q("SELECT kind,start FROM vault ORDER BY start")
    assert len(sisa) == 5 and sisa[0]["kind"] == "kejadian" and len([f for f in d.files.values() if f["raw"]]) == 5, sisa   # butuh 0,3 GB: dua rekaman terlama
    cfg.update({"telegram_token": "1:x", "telegram_chat": "9", "drive_reserve_gb": 5})
    vault.make_room(stop)
    assert [r["kind"] for r in db.q("SELECT kind FROM vault")] == ["kejadian"], "kejadian tidak pernah dihapus"
    assert "hampir penuh" in db.one("SELECT text FROM outbox ORDER BY id DESC LIMIT 1")["text"]
    # internet mati lama: tempat tunggu di laptop dibatasi, yang terlama dilepas, kejadian tetap ada
    cfg.update({"wait_gb": 1})
    tua, sedang, muda = _rekaman(9000, b"1"), _rekaman(8000, b"1"), _rekaman(7000, b"1")
    db.x("UPDATE recordings SET bytes=600000000")
    foto = _berkas(core.MEDIA / "2027-01/x.jpg", b"1")
    recorder.clean_disk()
    assert not tua.exists() and sedang.exists() and muda.exists() and foto.exists()
    db.x("DELETE FROM outbox")
    cfg.update({"telegram_token": "", "telegram_chat": "", "drive_reserve_gb": 2, "wait_gb": 20})


def uji_gudang_data_lama():
    """File yang dulu sudah di Drive dikenali; file lama di laptop dipindahkan hanya bila isinya sama."""
    from v10.pusat import core, drive, vault
    d, stop = _gudang(), threading.Event()
    d.page = 2   # paksa membaca beberapa halaman
    akar = drive.folder("rekaman")
    for m in range(5):
        d.add(f"2026-12-30_10-{m:02d}-00.mp4", akar, b"lama%d" % m)
    beda = _berkas(core.RECORDINGS / "2026-12-30_10-01-00.mp4", b"LAMA1", 99999)   # ukuran sama, isi beda
    sama = _berkas(core.RECORDINGS / "2026-12-30_10-02-00.mp4", b"lama2", 99999)
    for p in (beda, sama):
        db.x("INSERT INTO recordings(name,start,seconds,bytes) VALUES(?,?,60,5)", p.name, vault.segment_start(p.name))
    db.x("INSERT INTO events(id,start,end,kind,label,photo) VALUES('lama-1',5,5,'orang','Orang','lama/foto/tua.jpg')")
    tua = _berkas(core.OLD_DATA / "foto/tua.jpg", b"tua", 99999)
    v20 = _berkas(core.OLD_DATA / "rekaman/2026-12-01_01-00-00.mp4", b"v20", 99999)
    vault.tick(stop)
    assert not any(p.exists() for p in (beda, sama, tua, v20))
    isi = [f["raw"] for f in d.files.values() if f["raw"]]
    vault.tick(stop)
    isi = [f["raw"] for f in d.files.values() if f["raw"]]
    assert b"LAMA1" in isi and b"lama1" not in isi and isi.count(b"lama2") == 1 and b"tua" in isi and b"v20" in isi, isi
    assert vault.fetch("lama/foto/tua.jpg").read_bytes() == b"tua"
    assert [r["seconds"] for r in vault.recordings(0, time.time())][1:4] == [60, 60, 60] and vault.recording_days() == ["2026-12-30", "2026-12-01"]
    for jahat in ("lama/foto/../../v10.db", "../config.json", "rekaman/../satpam.db", "laporan/../config.json", ""):
        assert vault.local(jahat) is None, jahat


def uji_gudang_salinan_catatan():
    import importlib.util
    if importlib.util.find_spec("cryptography") is None:
        print("       (paket cryptography belum ada, salinan catatan dilewati)")
        return
    from v10.pusat import core, vault
    from v10.pusat.store import Store
    d, stop = _gudang(), threading.Event()
    cfg.update({"telegram_token": "123:rahasia"})
    db.x("INSERT INTO plates VALUES('B1234XY','Budi',1,1,1,1)")
    vault.backup_db(stop)
    assert d.paths() == [f"CCTV-Satpam/sistem/catatan-{time.strftime('%Y-%m-%d')}.kunci"]
    raw = next(f["raw"] for f in d.files.values() if f["raw"])
    assert b"SQLite" not in raw and b"Budi" not in raw
    db.x("DELETE FROM plates")
    assert vault.restore_db() == time.strftime("%Y-%m-%d")
    lagi = Store(core.DATA / "satpam.db")
    assert lagi.one("SELECT owner FROM plates WHERE plate='B1234XY'")["owner"] == "Budi" and list(core.DATA.glob("satpam.sebelum-pulih-*.db"))
    lagi._con.close()
    cfg.update({"telegram_token": "999:lain"})
    try:
        vault.restore_db()
        raise AssertionError
    except RuntimeError as e:
        assert "token" in str(e)
    db.x("DELETE FROM plates")
    cfg.update({"telegram_token": "", "gdrive_client_id": ""})


def uji_kembali_ke_versi_23():
    """Versi dari .bat tidak bisa menyala sama sekali: pengawas mengambil versi 23, bukan berputar di versi yang rusak."""
    asli = updater.install
    supervisor.save_state(current="", good="", bad=[], baseline="e" * 64)
    def pasang(sha):
        (supervisor.release_dir(sha) / "v10/satpam").mkdir(parents=True)
        (supervisor.release_dir(sha) / "v10/satpam/app.py").write_text("")
    updater.install = pasang
    try:
        assert supervisor.Supervisor.step_back()
        assert supervisor.choose()[0] == supervisor.SEBELUMNYA and "e" * 64 in supervisor.load_state()["bad"]
    finally:
        updater.install = asli
        supervisor.save_state(current="", good="", bad=[], baseline="", failed="")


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
