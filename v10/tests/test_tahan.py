"""Uji ketahanan: disk penuh, file terkunci, catatan rusak, jam laptop meleset, internet buruk, dan data setahun.
Jalankan: python -m v10.tests.test_tahan. Tidak butuh internet."""
import contextlib
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time

from v10.tests.test_pusat import db
from v10.pusat import core, store, supervisor, updater
from v10.pusat.core import DATA, Config, cfg


@contextlib.contextmanager
def ganti(obj, **baru):
    """Ganti sementara, lalu kembalikan."""
    lama = {k: getattr(obj, k) for k in baru}
    for k, v in baru.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in lama.items():
            setattr(obj, k, v)


def tmp() -> pathlib.Path:
    return pathlib.Path(tempfile.mkdtemp(dir=DATA))


# ---------------------------------------------------------------- database
def uji_sambungan_ditutup_bila_rusak():
    """Di Windows file yang masih dibuka tidak bisa diganti namanya, jadi server tidak akan pernah menyala lagi."""
    p = tmp() / "satpam.db"
    p.write_bytes(b"ini bukan database" * 500)
    buka, asli = [], sqlite3.connect

    class Con(sqlite3.Connection):
        tutup = False

        def close(self):
            self.tutup = True
            super().close()

    def connect(f, **k):
        c = asli(f, factory=Con, **k)
        buka.append(c)
        return c
    with ganti(store.sqlite3, connect=connect):
        store.Store(p)
    assert buka[0].tutup, "sambungan ke file rusak masih terbuka"


def uji_salinan_pulih_rusak():
    p = tmp() / "satpam.db"
    s = store.Store(p)
    s.set_meta("a", "1")
    s._con.close()
    pathlib.Path(f"{p}.pulih").write_bytes(b"rusak" * 3000)
    for _ in range(2):
        s = store.Store(p)      # dulu: gagal di setiap kali menyala
        assert s.meta("a") == "1"
        s._con.close()
    assert not pathlib.Path(f"{p}.pulih").exists()


def uji_selamatkan_semua_tabel():
    p = tmp() / "satpam.db"
    s = store.Store(p)
    s.x("INSERT INTO sessions VALUES('h','fathur','admin','HP',1,1,9e9)")
    s.x("INSERT INTO activity(at,who,title) VALUES(1,'fathur','x')")
    s.x("INSERT INTO visits(first,last,n,sig) VALUES(1,1,1,'[]')")
    for i in range(20):
        s.add_event("orang", f"Orang {i}")
    s._con.close()
    b = tmp() / "satpam.db"
    n = store.Store(b)
    n._salvage(n._con, p)
    semua = [r["name"] for r in n.q("SELECT name FROM sqlite_master WHERE type='table'")]
    for t in semua:
        assert n.one(f"SELECT count(*) n FROM {t}")["n"] >= {"sessions": 1, "activity": 1, "visits": 1, "events": 20}.get(t, 0), t
    assert set(semua) - {"outbox"} <= set(store.SALVAGE), set(semua) - set(store.SALVAGE)


def uji_rusak_saat_berjalan():
    s = store.Store(tmp() / "satpam.db")
    minta = []
    s.on_broken = lambda: minta.append(1)
    try:
        s._guard(sqlite3.DatabaseError("database disk image is malformed"))
    except sqlite3.DatabaseError:
        pass
    assert minta == [1] and s.flag.is_file(), "harus minta dinyalakan ulang supaya diperbaiki"
    s._guard(sqlite3.IntegrityError("UNIQUE constraint failed"))
    assert minta == [1]
    s._con.close()
    s2 = store.Store(s.path)
    s2.on_broken = lambda: minta.append(1)
    s2._guard(sqlite3.DatabaseError("database disk image is malformed"))
    assert minta == [1], "tidak boleh menyala ulang terus-menerus"


def uji_catatan_tindakan_tidak_menahan_sirine():
    from v10.pusat import siren
    mati = []
    def penuh(*a):
        raise sqlite3.OperationalError("database or disk is full")
    with ganti(db, x=penuh), ganti(siren.siren, _silence=lambda: mati.append(1), active=True):
        siren.siren.stop("fathur")
        time.sleep(.1)
    assert mati, "sirine tidak dimatikan karena disk penuh"


# ---------------------------------------------------------------- pengaturan
def uji_pengaturan_terkunci_tidak_ditimpa():
    p = tmp() / "config.json"
    c = Config(p)
    c.update({"camera_name": "Rumah Fathur"})
    isi, asli = p.read_bytes(), pathlib.Path.read_text

    def kunci(self, *a, **k):
        if self.name in ("config.json", "config.bak"):
            raise PermissionError(13, "dipakai program lain")
        return asli(self, *a, **k)
    with ganti(pathlib.Path, read_text=kunci):
        c.load()
        assert c.camera_name == "Rumah Fathur"
        Config(p)
    assert p.read_bytes() == isi, "pengaturan ditimpa saat filenya hanya terkunci sebentar"
    assert Config(p).camera_name == "Rumah Fathur"


def uji_pengaturan_rusak_disimpan():
    p = tmp() / "config.json"
    for x in (p, p.with_suffix(".bak")):
        x.write_text('{"camera_name": "Ruma')
    Config(p)
    assert list(p.parent.glob("config.rusak-*")), "salinan pengaturan yang rusak harus disimpan"


def uji_pengaturan_batal_bila_gagal_disimpan():
    c = Config(tmp() / "config.json")
    def penuh(*a):
        raise OSError(28, "No space left on device")
    with ganti(core, atomic_write=penuh):
        try:
            c.update({"camera_name": "Baru"})
            raise AssertionError("harus gagal")
        except OSError:
            pass
    assert c.camera_name != "Baru"


def uji_ruang_darurat():
    """Disk penuh total: server tetap harus bisa membuka catatannya."""
    d = tmp()
    for n in ("rekaman", "tmp", "kilat/2027-01-01"):
        (d / n).mkdir(parents=True)
    for i in range(5):
        (d / "rekaman" / f"2027-01-0{i + 1}_00-00-00.mp4").write_bytes(b"x" * 1000)
    (d / "tmp" / "sisa.ts").write_bytes(b"x" * 1000)
    sisa = lambda: 100 + sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
    penuh = sisa()
    free = lambda: 100 + penuh - sisa()
    core.make_room(d, need=2500, free=free)
    assert free() >= 2500 and not (d / "tmp" / "sisa.ts").exists()
    left = sorted(p.name for p in (d / "rekaman").glob("*"))
    assert left and left[-1].startswith("2027-01-05"), "yang terbaru dipertahankan"
    core.make_room(d, need=1, free=free)
    assert sorted(p.name for p in (d / "rekaman").glob("*")) == left


# ---------------------------------------------------------------- pengawas
def uji_pengawas_tidak_mati():
    s = supervisor.Supervisor()
    s.rest = .01
    n = []

    def jalan(sha, root):
        n.append(1)
        if len(n) < 4:
            raise OSError(28, "No space left on device")
        s.stop.set()
        return "stop"
    s.run_once = jalan
    s.loop()
    assert len(n) == 4, "pengawas ikut mati karena disk penuh"


def uji_pengawas_catatan_gagal():
    def penuh(*a):
        raise OSError(28, "No space left on device")
    with ganti(supervisor, atomic_write=penuh):
        assert supervisor.note_state(good="x") is False
    (DATA / "pids.json").write_text("[]")
    def kunci(self, **k):
        raise PermissionError(13, "dipakai program lain")
    with ganti(pathlib.Path, unlink=kunci):
        supervisor.kill_orphans()


def uji_port_ditunggu():
    """Server lama kadang butuh beberapa detik untuk melepas port. Versi baru tidak boleh dianggap gagal karena itu."""
    import socket
    import threading
    from v10.pusat import app
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)
    port = s.getsockname()[1]
    threading.Timer(.8, s.close).start()
    assert app.port_free(port, 6)
    s2 = socket.socket()
    s2.bind(("127.0.0.1", 0))
    s2.listen(5)
    assert not app.port_free(s2.getsockname()[1], .5)
    s2.close()


# ---------------------------------------------------------------- pembaruan
def uji_pembaruan_gagal_ditunda():
    a, b = "a" * 64, "b" * 64
    now = time.time()
    supervisor.save_state(tunda=None)
    assert updater.due(a, now)
    jeda = []
    for _ in range(9):
        updater.failed(a, now)
        t = supervisor.load_state()["tunda"]
        jeda.append(t["next"] - now)
        assert not updater.due(a, now + 60) and updater.due(a, t["next"] + 1)
    assert jeda == sorted(jeda) and jeda[0] <= 900 and jeda[-1] == 6 * 3600, jeda
    assert updater.due(b, now), "versi berikutnya langsung dicoba"
    supervisor.save_state(tunda=None)


def uji_pindah_folder_dicoba_lagi():
    d = tmp()
    (d / "a").mkdir()
    asli, n = pathlib.Path.replace, []

    def replace(self, t):
        n.append(1)
        if len(n) < 3:
            raise PermissionError(5, "Access is denied")
        return asli(self, t)
    with ganti(pathlib.Path, replace=replace):
        core.move(d / "a", d / "b", wait=.01)
    assert (d / "b").is_dir() and len(n) == 3


def uji_sisa_unduhan_dibuang():
    p = DATA / "unduh-sisa"
    p.mkdir(exist_ok=True)
    (p / "x").write_text("x")
    os.utime(p, (time.time() - 9000,) * 2)
    updater.sweep_leftovers()
    assert not p.exists()


def uji_pasang_sebelum_login():
    """pasang.ps1 dijalankan dari folder versi yang diunduh. Dulu polanya hanya cocok dengan nama 40 huruf, padahal foldernya 16 huruf."""
    import re
    ps = (pathlib.Path(__file__).parents[1] / "satpam" / "windows" / "pasang.ps1").read_text(encoding="utf-8")
    m = re.search(r"-match '([^']+)'", ps)
    d = "C:\\cctvv\\data\\satpam\\releases\\" + supervisor.release_dir("ab12" * 16).name + "\\v10\\satpam\\windows"
    assert re.search(m[1], d), m[1]
    assert not re.search(m[1], "C:\\cctvv\\v10\\satpam\\windows")


# ---------------------------------------------------------------- kamera
def uji_mesin_video_tidak_diputus_sembarangan():
    """Laptop lama bisa telat menjawab sekali. Dulu satu kali telat langsung memutus rekaman dan siaran."""
    from v10.pusat import camera
    hidup = type("P", (), {"poll": lambda s: None})()
    k = camera.Keeper()
    with ganti(camera.hub, proc=hidup, up=lambda: False):
        assert [k.sick() for _ in range(5)] == [False] * 4 + [True]
    with ganti(camera.hub, proc=None, up=lambda: False):
        assert k.sick(), "program yang benar-benar mati dinyalakan seketika"
    k.ip = "192.168.1.5"
    assert [k.moved(x) for x in ("192.168.1.5", "10.0.0.2", "192.168.1.5", "", "192.168.1.9", "192.168.1.9", "192.168.1.9")] == [False] * 5 + [True, False]


def uji_putaran_selalu_pulang():
    from v10.pusat import camera
    p, cmds = camera.Ptz(), []
    p._cmd = lambda name, inner="": cmds.append(name + inner) or "<PresetToken>T9</PresetToken>"
    p._hold = lambda s: None

    def move(side, sec=None):
        cmds.append(side)
        p.at = "lain"
    p.move = move
    db.x("DELETE FROM presets")

    def rusak():
        raise ValueError("model deteksi gagal")
    with ganti(camera.time, sleep=lambda s: None):
        ok, _ = p.patrol(rusak)
    assert not ok and "GotoPreset" in cmds[-1] and "T9" in cmds[-1], cmds


# ---------------------------------------------------------------- rekaman
def uji_rekaman_jam_meleset():
    from v10.pusat import record
    d = tmp()
    nama = lambda t: time.strftime("%Y-%m-%d_%H-%M-%S.mp4", time.localtime(t))
    now = time.time()
    (d / nama(now + 86400 * 30)).write_bytes(b"x" * 9000)
    baru = d / nama(now - 20)
    baru.write_bytes(b"x" * 9000)
    with ganti(record, RECORDINGS=d):
        assert record.Recorder()._newest()[0] == baru.name, "nama dari masa depan membuat rekaman tampak macet"


def uji_segmen_gagal_tidak_diulang_selamanya():
    from v10.pusat import record
    d, n = tmp(), []
    p = d / time.strftime("%Y-%m-%d_%H-%M-%S.mp4", time.localtime(time.time() - 4000))
    p.write_bytes(b"x" * 9000)

    def macet(cmd, **k):
        n.append(1)
        raise subprocess.TimeoutExpired("ffmpeg", 240)
    with ganti(record, RECORDINGS=d, run=macet):
        r = record.Recorder()
        for _ in range(6):
            r.finish_segments()
    assert len(n) == 3 and db.one("SELECT seconds FROM recordings WHERE name=?", p.name)["seconds"] > 0
    db.x("DELETE FROM recordings")


def uji_rawat_bagian_terpisah():
    from v10.pusat import record
    import threading
    r, jalan, stop = record.Recorder(), [], threading.Event()
    def gagal():
        raise PermissionError(13, "dipakai")
    r.clean_disk = gagal
    r.finish_segments = lambda: (jalan.append(1), stop.set())
    stop.wait = lambda t=0: stop.is_set()
    r.care(stop)
    assert jalan


def uji_sisa_klip_dibuang():
    from v10.pusat import record
    d, out = tmp(), tmp()
    now = time.time()
    (d / time.strftime("%Y-%m-%d_%H-%M-%S.mp4", time.localtime(now - 50))).write_bytes(b"x" * 9000)

    def macet(cmd, **k):
        pathlib.Path(cmd[-1]).write_bytes(b"x" * 9000)
        raise subprocess.TimeoutExpired("ffmpeg", 180)
    with ganti(record, RECORDINGS=d, TMP=out, run=macet, find_tool=lambda n: "ffmpeg"):
        try:
            record.Recorder().clip(now - 30, now - 20, out / "k.mp4")
        except subprocess.TimeoutExpired:
            pass
    assert not list(out.iterdir()), list(out.iterdir())


def uji_video_putaran_dari_rekaman():
    from v10.pusat import app, alerts, camera, record
    kirim = []

    class Gagal:
        why = "Connection reset"
        def __init__(self, out, sec): self.out = out
        def done(self, early=False): return None

    def clip(a, b, out):
        out.write_bytes(b"x" * 5000)
        return True
    with ganti(record, Shot=Gagal), ganti(record.recorder, clip=clip), ganti(camera.ptz, patrol=lambda f: (True, "")), ganti(alerts, send=lambda *a, **k: kirim.append(a)):
        assert app.sweep() == ""
    assert kirim and kirim[0][1].is_file()


# ---------------------------------------------------------------- google drive
def uji_sebab_internet():
    import http.client
    import ssl
    from v10.pusat import drive
    for e in (http.client.RemoteDisconnected("x"), http.client.IncompleteRead(b""), ssl.SSLError("EOF"), ConnectionResetError(10054, "x")):
        assert drive.explain(e).why == "internet", e


def uji_sampah_drive_tidak_menahan():
    import threading
    from v10.pusat import drive, vault
    db.x("DELETE FROM vault")
    for i in range(3):
        db.x("INSERT INTO vault(path,kind,drive_id,bytes,start,at,dead) VALUES(?,?,?,1,1,1,1)", f"k{i}", "rekaman", f"id{i}")
    def delete(fid):
        if fid == "id0":
            raise drive.DriveError("lain", "ditolak (kode 403)")
    with ganti(drive, delete=delete):
        for _ in range(7):
            vault.empty_bin(threading.Event())
    assert [r["path"] for r in db.q("SELECT path FROM vault")] == ["k0"]
    def mati(fid):
        raise drive.DriveError("internet", "putus")
    db.x("UPDATE vault SET dead=1")
    with ganti(drive, delete=mati):
        try:
            vault.empty_bin(threading.Event())
            raise AssertionError("internet putus harus menghentikan putaran")
        except drive.DriveError:
            pass
    db.x("DELETE FROM vault")


def uji_kirim_ulang_tidak_kembar():
    """Kiriman yang putus tepat di akhir bisa sebenarnya sudah sampai. Diperiksa dulu sebelum dikirim ulang."""
    import threading
    from v10.pusat import drive, vault
    p = core.MEDIA / "2027-01" / "x.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"isi")
    size, md5 = drive.fingerprint(p)
    naik = []
    def upload(*a):
        naik.append(1)
        raise ConnectionResetError(10054, "putus")
    ada = [{"id": "sudah", "name": "x.jpg", "size": str(size), "md5Checksum": md5}]
    with ganti(drive, upload=upload, find=lambda w, n: ada):
        try:
            vault.send(p, "2027-01/x.jpg", "kejadian", threading.Event())
        except OSError:
            pass
        vault.send(p, "2027-01/x.jpg", "kejadian", threading.Event())
    assert len(naik) == 1 and vault.row("2027-01/x.jpg")["drive_id"] == "sudah"
    p.unlink(missing_ok=True)
    db.x("DELETE FROM vault")
    db.x("DELETE FROM uploads")


# ---------------------------------------------------------------- pesan
def _antre(**k):
    db.x("DELETE FROM outbox")
    db.x("INSERT INTO outbox(channel,kind,text,file,extra,created,next) VALUES('telegram',?,?,?,?,?,0)", k.get("kind", ""), "Bahaya", k.get("file", ""), json.dumps({"buttons": [[["x", "y"]]], "level": "bahaya"}), time.time())


def _pekerja(tiruan, lama=1.0):
    import threading
    from v10.pusat import alerts
    stop = threading.Event()
    with ganti(alerts, tg=tiruan, channels=lambda: ["telegram"]):
        t = threading.Thread(target=lambda: contextlib.suppress(Exception).__enter__() or alerts.worker("telegram", stop), daemon=True)
        t.start()
        time.sleep(lama)
        stop.set()
        alerts._wake["telegram"].set()
        t.join(3)


def _tolak(code, rusak=False):
    import io
    import urllib.error
    e = urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b'{"description":"Bad Request"}'))
    if rusak:
        def read(*a):
            raise ConnectionResetError(10054, "putus")
        e.read = read
    return e


def uji_pesan_ditolak_dikirim_polos():
    """Tombol atau foto yang ditolak Telegram tidak boleh ikut menghilangkan kabar bahayanya."""
    f = tmp() / "a.jpg"
    f.write_bytes(b"x" * 100)
    _antre(kind="photo", file=str(f))
    sampai = []
    def tg(method, **p):
        if p.get("file") or p.get("reply_markup") or p.get("parse_mode"):
            raise _tolak(400)
        sampai.append(p["text"])
        return {}
    with ganti(cfg, _v={**cfg._v, "telegram_chat": "1", "telegram_token": "1:a"}):
        _pekerja(tg)
    assert len(sampai) == 1 and "Bahaya" in sampai[0] and not db.q("SELECT * FROM outbox")


def uji_jawaban_gagal_dibaca():
    _antre()
    def tg(method, **p):
        raise _tolak(502, True)
    with ganti(cfg, _v={**cfg._v, "telegram_chat": "1"}):
        _pekerja(tg, .5)
    assert db.one("SELECT tries FROM outbox")["tries"] == 1
    db.x("DELETE FROM outbox")


def uji_pesan_tidak_berulang_saat_disk_penuh():
    import threading
    from v10.pusat import alerts
    _antre()
    sampai = []
    def penuh(sql, *a):
        raise sqlite3.OperationalError("database or disk is full")
    with ganti(cfg, _v={**cfg._v, "telegram_chat": "1"}), ganti(db, x=penuh), ganti(alerts, tg=lambda m, **p: sampai.append(1) or {}, channels=lambda: ["telegram"]):
        for _ in range(3):
            stop = threading.Event()
            threading.Timer(.3, stop.set).start()
            try:
                alerts.worker("telegram", stop)
            except sqlite3.Error:
                pass
    assert len(sampai) == 1, "pesan yang sama terkirim berkali-kali"
    db.x("DELETE FROM outbox")


def uji_pesan_tanpa_antrean():
    from v10.pusat import alerts
    sampai = []
    def penuh(*a):
        raise sqlite3.OperationalError("database or disk is full")
    with ganti(cfg, _v={**cfg._v, "telegram_chat": "1"}), ganti(db, x=penuh), ganti(alerts, tg=lambda m, **p: sampai.append(p["text"]) or {}, channels=lambda: ["telegram"]):
        alerts.send("Ada orang", level="bahaya")
        time.sleep(.3)
    assert sampai


def uji_pengirim_video_lambat_tidak_dianggap_macet():
    from v10.pusat import pulih
    assert all(pulih.PARTS[f"kirim-{c}"][1] >= 1500 for c in ("telegram", "discord", "wa")), "48 MB dengan internet lambat butuh sampai 20 menit"


def uji_perintah_lama_tidak_diulang():
    """Perintah mulai ulang yang belum sempat diakui ke Telegram dulu dijalankan lagi sesudah menyala, berulang-ulang."""
    from v10.pusat import bot
    with ganti(cfg, _v={**cfg._v, "telegram_token": "77:a"}):
        b = bot.Bot()
        b.remember(501)
        b2 = bot.Bot()
        b2.recall()
        assert b2.offset == 501 and not b2.stale
        db.set_meta("bot_urutan", f"77:501:{time.time() - 900}")
        b2.recall()
        assert b2.stale, "tombol yang ditekan saat laptop mati tidak dijalankan belakangan"
        db.set_meta("bot_urutan", f"88:501:{time.time()}")
        b2.recall()
        assert b2.offset == 0, "bot lain punya urutan sendiri"


# ---------------------------------------------------------------- web
def uji_file_terkunci_bukan_salah_masuk():
    """401 membuat aplikasi HP menganggap sesinya habis dan berhenti berjaga."""
    from fastapi.testclient import TestClient
    from v10.pusat import server
    a = server.build()
    @a.get("/uji/kunci")
    def kunci():
        raise PermissionError(13, "Access is denied")
    @a.get("/uji/masuk")
    def masuk():
        raise PermissionError("Password salah")
    for _ in range(2):      # halaman web menangkap semua alamat, jadi alamat uji ditaruh paling depan
        a.router.routes.insert(0, a.router.routes.pop())
    c = TestClient(a)
    got = [c.get(f"/uji/{x}").status_code for x in ("kunci", "masuk")]
    assert got == [503, 401], got


def uji_banyak_penonton():
    import anyio
    from v10.pusat import server
    async def go():
        server.widen()
        return anyio.to_thread.current_default_thread_limiter().total_tokens
    assert anyio.run(go) >= 100


# ---------------------------------------------------------------- deteksi dan sirine
def uji_kejadian_tetap_dikabarkan_saat_disk_penuh():
    import numpy as np
    from v10.pusat import alerts, catat, detect
    kirim = []
    def penuh(*a):
        raise OSError(28, "No space left on device")
    def dbpenuh(*a):
        raise sqlite3.OperationalError("database or disk is full")
    f = np.zeros((720, 1280, 3), np.uint8)
    with ganti(core, atomic_write=penuh), ganti(alerts, send=lambda t, *a, **k: kirim.append((t, a, k))):
        d = detect.Detector()
        d._open("orang", "Orang", "bahaya", ["zona bahaya"], f, time.time())
        time.sleep(.8)
        assert kirim and d.event, "kejadian hilang karena fotonya gagal disimpan"
        kirim.clear()
        catat.event("barang", "Paket", "waspada", [], "Ada paket", f)
        assert kirim
        kirim.clear()
        with ganti(db, x=dbpenuh):
            d = detect.Detector()
            d._open("orang", "Orang", "bahaya", ["zona bahaya"], f, time.time())
            time.sleep(.8)
        assert kirim, "kejadian hilang karena catatannya gagal disimpan"


def uji_jam_mundur():
    import numpy as np
    from v10.pusat import camera, detect
    f = np.zeros((720, 1280, 3), np.uint8)
    d, lihat = detect.Detector(), []
    d.model = object()
    d.predict = lambda fr: lihat.append(1) or []
    now = time.time()
    d.step(f, now + 7200)
    n = len(lihat)
    d.step(f, now)
    d.step(f, now + 9)
    assert len(lihat) > n, "deteksi berhenti dua jam karena jam laptop dibetulkan mundur"
    with ganti(camera.reader, ts=now + 7200):
        assert not camera.reader.online()


def uji_sirine_tahan_gangguan():
    import threading
    from v10.pusat import camera, siren
    s, n = siren.Siren(), []
    def play(url):
        n.append(1)
        raise OSError("speaker kamera tidak menjawab")
    s.active, s.hold, s.until = True, False, time.time() + 60
    s._off = off = threading.Event()
    asli = off.wait
    off.wait = lambda t=None: asli(.01)
    with ganti(cfg, _v={**cfg._v, "siren_camera": True, "siren_light": False, "siren_laptop": False}), ganti(camera.hub, play=play):
        t = threading.Thread(target=s._run, args=(off,), daemon=True)
        t.start()
        time.sleep(.3)
        assert t.is_alive() and s.active and len(n) > 1, "sirine berhenti karena speaker kamera gagal sekali"
        off.set()
        t.join(2)


# ---------------------------------------------------------------- aplikasi android dan laporan
def uji_kirim_aplikasi_hemat_internet():
    from v10.pusat import hp
    db.set_meta("apk_terkirim", "")
    jam, n = [1000.0], []
    def gagal():
        import http.client
        n.append(jam[0])
        raise http.client.RemoteDisconnected("putus")
    class T:
        def __init__(self, target, **k): self.f = target
        def start(self): self.f()
    class W:
        time = staticmethod(lambda: jam[0])
    with ganti(hp, offer_apk=gagal, time=W, threading=type("X", (), {"Thread": T}), _offer={"next": 0.0, "n": 0}):
        while jam[0] < 86400:
            hp.offer_soon()
            jam[0] += 60
    assert 4 <= len(n) <= 9, f"{len(n)} kali mengirim 43 MB dalam sehari"


def uji_unduhan_aplikasi_putus():
    import http.client
    from v10.pusat import alerts, hp
    def putus(*a, **k):
        raise http.client.IncompleteRead(b"")
    with ganti(alerts, http=putus), ganti(hp, paper=lambda: {"sha256": "f" * 64, "bytes": 1, "commit": "x", "code": 9, "name": "9"}):
        assert hp.apk_file() is None


def uji_rapi_harian_tanpa_jam_tepat():
    from v10.pusat import report
    siang = time.mktime((2027, 1, 5, 11, 20, 0, 0, 0, -1))
    n = []
    db.set_meta("rapi", "")
    def gagal():
        n.append("a")
        raise OSError("x")
    with ganti(report, CHORES=(gagal, lambda: n.append("b"))):
        report.chores(siang)
        report.chores(siang + 60)
        report.chores(siang + 86400)
    assert n == ["a", "b"] * 2


def uji_catatan_lama_dipangkas():
    lama, baru = time.time() - 500 * 86400, time.time()
    for at in (lama, baru):
        db.x("INSERT INTO audit(at,who,action) VALUES(?,?,?)", at, "uji", "ganti mode")
        db.x("INSERT OR REPLACE INTO uploads VALUES('gdrive',?,1,?)", f"u{at}", at)
    db.x("INSERT INTO audit(at,who,action) VALUES(?,?,?)", lama, "uji", "siapkan kamera tanpa laptop")
    db.tidy()
    assert [r["action"] for r in db.q("SELECT action FROM audit WHERE who='uji' ORDER BY id")] == ["ganti mode", "siapkan kamera tanpa laptop"]
    assert db.one("SELECT count(*) n FROM uploads WHERE path LIKE 'u%'")["n"] == 1


def uji_laporan_gagal_tetap_ada_kabar():
    from v10.pusat import alerts, report
    kirim = []
    def gagal(*a, **k):
        raise OSError(28, "No space left on device")
    with ganti(report, build=gagal, flash_video=lambda d: None), ganti(alerts, send=lambda t, *a, **k: kirim.append(t)):
        report.send_daily()
    assert kirim


# ---------------------------------------------------------------- setahun
def uji_data_setahun():
    """525 ribu rekaman di Drive, 50 ribu kejadian: semua halaman harus tetap cepat."""
    import random
    from fastapi.testclient import TestClient
    from v10.pusat import server, vault
    now = time.time()
    c = db._con
    c.execute("BEGIN")
    c.executemany("INSERT OR REPLACE INTO vault(path,kind,drive_id,bytes,md5,start,seconds,at,dead) VALUES(?,'rekaman',?,1,'',?,60,?,0)",
                  ((f"rekaman/{i}", str(i), now - i * 60, now) for i in range(525_000)))
    jenis = [("orang", "Orang"), ("kendaraan", "Motor"), ("gerakan", "Gerakan")]
    c.executemany("INSERT OR REPLACE INTO events(id,start,end,kind,label,level,photo) VALUES(?,?,?,?,?,?,?)",
                  ((f"s{i}", now - i * 630, now - i * 630 + 20, *random.choice(jenis), random.choice(("normal", "normal", "waspada")), f"2026/{i}.jpg") for i in range(50_000)))
    c.executemany("INSERT INTO audit(at,who,action) VALUES(?,'a','b')", ((now - i * 300,) for i in range(100_000)))
    c.execute("COMMIT")
    lambat = {}
    def ukur(nama, f, batas):
        t = time.perf_counter()
        f()
        lama = time.perf_counter() - t
        print(f"   {nama}: {lama * 1000:.0f} ms")
        if lama > batas:
            lambat[nama] = round(lama, 2)
    a = server.build()
    for dep in (server.viewer, server.admin, server.officer):
        a.dependency_overrides[dep] = lambda: {"name": "setahun", "role": "admin", "hash": "x", "device": "uji"}
    w = TestClient(a)
    lewat = ("live", "audio", "photo", "foto", "stream", "feed", "logout", "periksa", "selftest", "apk", "webrtc", "suara")
    for r in a.routes:
        p = getattr(r, "path", "")
        if p.startswith("/api") and "GET" in getattr(r, "methods", ()) and "{" not in p and not any(x in p for x in lewat):
            ukur(p, lambda: w.get(p), .6)
    ukur("hari rekaman", vault.recording_days, .15)
    assert 360 < len(vault.recording_days()) < 370
    ukur("rapikan", db.tidy, 1.5)
    for t in ("vault", "audit"):
        db.x(f"DELETE FROM {t}")
    db.x("DELETE FROM events WHERE id LIKE 's%'")
    assert not lambat, lambat


# ---------------------------------------------------------------- temuan pemeriksaan kedua
def uji_gambar_pulih_sesudah_jam_mundur():
    import threading
    from v10.pusat import camera
    d = tmp()
    ff = d / "ffmpeg"
    ff.write_text("#!/bin/sh\nsleep 1.5\nhead -c 30000000 /dev/zero\nsleep 20\n")
    ff.chmod(0o755)
    r, stop = camera.Reader(), threading.Event()
    r.ts = time.time() + 3600      # gambar terakhir diterima sebelum jam laptop dibetulkan
    with ganti(camera, find_tool=lambda n: str(ff)), ganti(camera.hub, up=lambda: True), ganti(cfg, _v={**cfg._v, "rtsp_url": "rtsp://a:b@127.0.0.1/x"}):
        t = threading.Thread(target=r.loop, args=(stop,), daemon=True)
        t.start()
        time.sleep(4)
        stop.set()
        t.join(4)
    assert r.seq > 0, "pembaca gambar dimatikan terus"


def uji_bot_tidak_tuli_sesudah_sepi():
    """Sesudah seminggu tanpa pesan, Telegram boleh memulai urutan baru yang lebih kecil."""
    from v10.pusat import bot
    now = time.time()
    with ganti(cfg, _v={**cfg._v, "telegram_token": "77:a"}):
        b = bot.Bot()
        db.set_meta("bot_urutan", f"77:501:{now}:{now - 6 * 86400}")
        b.recall()
        assert b.offset == 0 and not b.stale
        b.offset, b.got = 900, now - 6 * 86400
        assert b.next_offset() == 0
        b.remember(12, True)
        assert b.next_offset() == 12


def uji_selamatkan_saat_disk_penuh():
    d = tmp()
    p = d / "satpam.db"
    s = store.Store(p)
    for i in range(3000):
        s.x("INSERT INTO events(id,start,kind,label) VALUES(?,?,?,?)", f"e{i}", i, "orang", "Orang " + "x" * 200)
    s._con.close()
    raw = bytearray(p.read_bytes())
    raw[-4096 * 3:-4096 * 2] = b"\xff" * 4096
    p.write_bytes(raw)
    asli, n, lega = store.Store._prepare, [], []

    def sempit(self, con):
        con = asli(self, con)
        n.append(1)
        if len(n) == 1:
            con.execute("PRAGMA max_page_count=90")
        return con
    with ganti(store.Store, _prepare=sempit), ganti(store, make_room=lambda *a, **k: lega.append(1)):
        s = store.Store(p)
    assert lega and s.one("SELECT count(*) n FROM events")["n"] > 2500, "sisa catatan hilang karena disk penuh saat diselamatkan"
    assert len(list(d.glob("satpam.rusak-*.db"))) == 1 and not list(d.glob("*.selamat*"))


def uji_pengaturan_terkunci_dibaca_lagi():
    p = tmp() / "config.json"
    c = Config(p)
    c.update({"camera_name": "Rumah Fathur"})
    asli = pathlib.Path.read_text

    def kunci(self, *a, **k):
        if self.name in ("config.json", "config.bak"):
            raise PermissionError(13, "x")
        return asli(self, *a, **k)
    with ganti(pathlib.Path, read_text=kunci):
        c = Config(p)
    ganti_apa = []
    c.on_change(ganti_apa.extend)
    assert c.camera_name != "Rumah Fathur"
    c.retry()
    assert c.camera_name == "Rumah Fathur" and "camera_name" in ganti_apa


if __name__ == "__main__":
    pilih, gagal = sys.argv[1:], 0
    for n, f in [(n, f) for n, f in list(globals().items()) if n.startswith("uji_") and (not pilih or any(p in n for p in pilih))]:
        try:
            f()
            print("ok", n)
        except Exception as e:
            gagal += 1
            print("GAGAL", n, type(e).__name__, str(e)[:160])
    sys.exit(bool(gagal))
