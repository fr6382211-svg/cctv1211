"""Uji kabar laptop mati, tertidur, dan internet putus. Jalankan: python -m v10.tests.test_hidup. Tidak butuh internet."""
import sys
import time

from v10.tests.test_pusat import db
from v10.pusat import alerts, hidup, hp, komando, periksa

kirim = []
alerts.send = lambda t, *a, **k: kirim.append(t)


def bersih():
    kirim.clear()
    db.x("DELETE FROM events WHERE kind='sistem'")
    db.set_meta("napas", "")


def kejadian(label):
    return db.q("SELECT * FROM events WHERE label=?", label)


def uji_mati_lama():
    bersih()
    t = time.time() - 3 * 3600 - 120
    hidup.breathe(t, True, False, 6, t - 1800)
    hidup.started(True)
    assert len(kirim) == 1 and "3 jam 2 menit" in kirim[0] and "baterai terakhir 6%" in kirim[0], kirim
    e = kejadian("Laptop CCTV mati")
    assert len(e) == 1 and abs(e[0]["start"] - t) < 1 and e[0]["end"] - e[0]["start"] > 10000 and e[0]["level"] == "normal"


def uji_sebentar():
    bersih()
    hidup.breathe(time.time() - 40, True, True, 100)
    hidup.started(False)
    assert not kirim, "pembaruan biasa tidak dikabarkan"
    hidup.started(True)
    assert len(kirim) == 1 and "kurang dari 5 menit" in kirim[0] and not kejadian("Laptop CCTV mati")


def uji_catatan_tidak_ada_atau_jam_mundur():
    for isi in ("", "rusak", "[]", '{"at": %f}' % (time.time() + 9999)):
        bersih()
        db.set_meta("napas", isi)
        hidup.started(False)
        assert not kirim
        hidup.started(True)
        assert len(kirim) == 1 and "berhenti mendadak" in kirim[0], (isi, kirim)


def uji_sebab():
    t = time.time() - 9000
    assert "dimulai ulang" in hidup.why({"at": t, "ac": True}, t + 100) and "belum pasti" in hidup.why({"at": t, "ac": None}, t - 100) and "belum pasti" in hidup.why({"at": t}, None)
    assert [hidup.span(x) for x in (5, 600, 3600, 90000)] == ["1 menit", "10 menit", "1 jam 0 menit", "1 hari 1 jam"]


def uji_tidur():
    bersih()
    w = komando.Watch()
    t = w.last
    w.tick(t + 3600, True, True, True, True, True, True, 90)
    assert not kirim, "jam yang dibetulkan bukan tidur"
    w.mono -= 3600
    w.tick(t + 7200, True, True, True, True, True, True, 90)
    assert len(kirim) == 1 and "tertidur 1 jam" in kirim[0] and len(kejadian("Laptop CCTV tertidur")) == 1
    assert hidup.last()["at"] == t + 7200


def uji_internet():
    for cam, camw, kata in ((True, True, "penyedia internet"), (False, True, "router mati"), (False, False, None)):
        bersih()
        w = komando.Watch()
        t = w.last
        for n in range(1, 22):
            w.tick(t + n * 15, cam, camw, True, True, n > 19, True, 90)
        assert len(kirim) == 1 and "tersambung lagi" in kirim[0] and (kata in kirim[0] if kata else "\n" not in kirim[0]), kirim


def uji_penjaga():
    hp._guard.clear()
    assert periksa.watchers()[0] is None and "/aplikasi" in periksa.watchers()[1]
    hp._guard["a"] = time.time()
    hp._guard["b"] = time.time() - 5000
    assert periksa.watchers()[0] is None and "1 HP" in periksa.watchers()[1]
    db.audit("fathur", "siapkan kamera tanpa laptop")
    assert periksa.watchers()[0] is True


if __name__ == "__main__":
    for n, f in [(n, f) for n, f in list(globals().items()) if n.startswith("uji_")]:
        f()
        print("ok", n)
    sys.exit(0)
