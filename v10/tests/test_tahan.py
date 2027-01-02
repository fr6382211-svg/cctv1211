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
