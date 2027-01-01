"""Uji versi 31: ketelitian, ciri orang, gerak-gerik, suara, paket, pintu, dan pencarian.
Jalankan: python -m v10.tests.test_tahap2. Model besar diganti tiruan, jadi tidak butuh internet."""
import math
import sys
import time
import types

from v10.tests.test_pusat import H, _adegan, app, cfg, db, login
from v10.pusat import alerts, benda, camera, cari, catat, ciri, detect, gerak, ketelitian, komando, pintu, plates, suara

import numpy as np  # noqa: E402

pesan: list = []
alerts.send = lambda text, file="", kind="", level="normal", buttons=None, only="", card=None: pesan.append((text, level, buttons or []))
catat._clip = lambda *a: None
POLOS = np.full((720, 1280, 3), 110, np.uint8)


def segera(f, *a):
    """Pengganti antrean di belakang layar: langsung dijalankan."""
    f(*a)


def badan(x=.5, kaki=.8, tinggi=.4, hidung=0.0, condong=0.0, tangan=None, yakin=.9, lutut=None):
    """Titik tubuh buatan, tinggi dalam bagian gambar. condong dalam derajat."""
    w, atas = tinggi * .1, kaki - tinggi
    pinggul, bahu = atas + tinggi * .52, atas + tinggi * .2
    geser = math.tan(math.radians(condong)) * (pinggul - bahu) * 9 / 16
    p = [(x + geser + hidung * 2 * w, atas + tinggi * .08)] + [(x + geser, atas + tinggi * .07)] * 4
    p += [(x + geser - w, bahu), (x + geser + w, bahu), (x - w, bahu + .05), (x + w, bahu + .05)]
    p += [tangan, tangan] if tangan else [(x - w, pinggul), (x + w, pinggul)]
    p += [(x - w * .7, pinggul), (x + w * .7, pinggul), (x - w * .7, lutut or kaki - tinggi * .25), (x + w * .7, lutut or kaki - tinggi * .25), (x - w * .7, kaki), (x + w * .7, kaki)]
    return {"p": p, "c": [yakin] * 17, "box": (x - w * 1.3, atas, x + w * 1.3, kaki)}


def deret(f, sec, langkah=.5, t0=100.0):
    return [{**f(i * langkah), "t": t0 + i * langkah} for i in range(int(sec / langkah) + 1)]


def orang(skel, path=None):
    return types.SimpleNamespace(skel=skel, path=path or [(s["t"], (s["box"][0] + s["box"][2]) / 2, s["box"][3]) for s in skel[::2]])


def uji_gerak_gerik():
    pagar, mobil = (.42, .3, .5, .7), (.55, .5, .8, .82)
    diam, jalan = orang(deret(lambda t: badan(), 10)), orang(deret(lambda t: badan(.2 + t * .05), 10))
    jauh = orang(deret(lambda t: badan(.5, .9 - t * .04, .5 - t * .04), 7))
    assert gerak.find(diam, [diam], [], [], True) == [] and gerak.find(jalan, [jalan], [pagar], [mobil], True) == [] and gerak.find(jauh, [jauh], [], [], True) == [], "orang biasa tidak boleh dituduh"
    naik = orang(deret(lambda t: badan(.5, .9 - min(t, 5) * .05, .4, tangan=(.5, .9 - min(t, 5) * .05 - .42)), 6))
    assert gerak.find(naik, [naik], [], [], True) == ["memanjat"] and gerak.find(naik, [naik], [], [], False) == []
    noleh = orang(deret(lambda t: badan(hidung=.5 if int(t) % 3 == 0 else -.5 if int(t) % 3 == 1 else 0), 11))
    assert gerak.find(noleh, [noleh], [], [], True) == ["menoleh berkali-kali"]
    pegang = orang(deret(lambda t: badan(.52, tangan=(.46, .5)), 4))
    assert gerak.find(pegang, [pegang], [pagar], [], True) == ["memegang pintu atau pagar"]
    gagang = orang(deret(lambda t: badan(.52, tangan=(.6, .6)), 4))
    assert gerak.find(gagang, [gagang], [], [mobil], True) == ["memegang kendaraan"]
    intip = orang(deret(lambda t: badan(.44, condong=30), 5))
    assert "mengintip" in gerak.find(intip, [intip], [pagar], [], True) and "mengintip" not in gerak.find(intip, [intip], [], [], True)
    umpet = orang(deret(lambda t: badan(.53) if t < 4 else badan(.53, lutut=.8 - .4 * .46), 14))
    assert "bersembunyi" in gerak.find(umpet, [umpet], [], [mobil], True) and gerak.find(umpet, [umpet], [], [], True) == []


def uji_gerak_dua_orang():
    a = [(t, .1 + t * .04, .7) for t in range(16)]
    b = [(t, .1 + (t - 3) * .04, .71) for t in range(3, 16)]
    lawan = [(t, .8 - t * .04, .7) for t in range(16)]
    assert gerak.following(a, b) and not gerak.following(b, a) and not gerak.following(a, lawan)
    assert not gerak.following([(t, x, .7) for t, x, _ in a], [(t, x, .7) for t, x, _ in a]), "berjalan berdampingan bukan mengikuti"
    pukul = lambda x: deret(lambda t: badan(x, tangan=(x + (.09 if int(t * 2) % 2 else -.03), .55)), 5)
    p, q, tenang = orang(pukul(.48)), orang(pukul(.54)), orang(deret(lambda t: badan(.54), 5))
    assert "berkelahi" in gerak.find(p, [p, q], [], [], True) and "berkelahi" not in gerak.find(p, [p, tenang], [], [], True)
    jauh = orang(pukul(.9))
    assert "berkelahi" not in gerak.find(p, [p, jauh], [], [], True)


def uji_gerak_masuk_kejadian():
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal"})
    t = detect.Track("orang", "Orang", (.4, .3, .5, .8), .9, 1000)
    d = detect.Detector()
    t.gestures = {"memanjat": 1000}
    assert d._judge(t, 1001) == ("waspada", ["diduga memanjat"])
    t.who = "Budi"
    assert d._judge(t, 1001) == ("normal", []), "keluarga yang memanjat tidak dilaporkan"
    t.who, t.visit = "", 3
    t.gestures = {"menoleh berkali-kali": 1000}
    lv, why = d._judge(t, 1001)
    assert lv == "waspada" and "pakaian mirip muncul berkali-kali hari ini" in why


def uji_tinggi():
    tilt, kamera = math.radians(18), 290.0

    def kotak(cm, jarak):
        y = lambda naik: .5 + ciri.FOCAL * math.tan(math.atan((kamera - naik) / jarak) - tilt)
        return (.45, y(cm), .55, y(0))
    titik = [{"cm": 170, "head": b[1], "foot": b[3]} for b in (kotak(170, 420), kotak(170, 800))]
    cal = ciri.solve(titik)
    assert abs(cal["cam"] - kamera) < 12, cal
    for cm, jarak in ((150, 500), (182, 650), (168, 900)):
        assert abs(ciri.height_of(kotak(cm, jarak), cal) - cm) < 4, (cm, ciri.height_of(kotak(cm, jarak), cal))
    assert ciri.height_of((.4, 0, .5, .7), cal) == 0, "kepala terpotong"
    assert ciri.height_range([170] * 4) == [] and ciri.height_range([150, 190, 160, 185, 140, 178]) == []
    lo, hi = ciri.height_range([168, 170, 171, 169, 170, 172])
    assert lo < 168 and hi > 172 and hi - lo < 14
    for salah in (titik[:1], [titik[0], titik[0]], [titik[0], {**titik[1], "head": titik[1]["head"] - .3}]):
        try:
            ciri.solve(salah)
            raise AssertionError("harus ditolak")
        except ValueError:
            pass


def uji_ukur_dari_hp():
    d, r = detect.detector, camera.reader
    semula = d.model, r.ts, r.frame, d._marks, dict(vars(camera.ptz))
    d.model, r.ts, r.frame, d._marks = object(), time.time() + 60, POLOS.copy(), []
    db.set_meta("arah_kamera", "utama")
    kotak = [(.45, .3, .55, .62)]

    def lihat(sec=.01):
        d.tracker.tracks = [detect.Track("orang", "Orang", tuple(v + n * 1e-4 for v in b), .9, time.time()) for n, b in enumerate(kotak)]
        kotak[0] = tuple(v + 1e-5 for v in kotak[0])
    asli = detect.time
    detect.time = types.SimpleNamespace(**{**vars(asli), "sleep": lihat})
    try:
        assert "Tempat pertama" in d.measure(170, .01)
        kotak[:] = [(.4, .28, .6, .93)]
        assert "Selesai" in d.measure(170, .01) and ciri.calibration()["at"] == "utama"
        kotak.append((.1, .3, .2, .6))
        for cm, kata in ((170, "lebih dari satu"), (20, "antara")):
            try:
                d.measure(cm, .01)
                raise AssertionError(kata)
            except ValueError as e:
                assert kata in str(e), e
        db.set_meta("arah_kamera", "lain")
        try:
            d.measure(170, .01)
            raise AssertionError
        except ValueError as e:
            assert "posisi utama" in str(e)
    finally:
        detect.time = asli
        d.model, r.ts, r.frame, d._marks = semula[:4]
        d.tracker.tracks = []
        db.set_meta("arah_kamera", "")
        db.set_meta("ukur_tinggi", "")


def uji_umur_hanya_bila_jelas():
    assert ciri.age_group([[.9, .05, .03, .02]] * 2) == "", "dua gambar belum cukup"
    assert ciri.age_group([[.1, .1, .7, .1]] * 3) == "dewasa" and ciri.age_group([[.05, .4, .5, .05]] * 5) == ""


def uji_pakaian():
    garis = np.full((120, 80, 3), 200, np.uint8)
    for y in range(0, 120, 12):
        garis[y:y + 6] = 30
    acak = np.random.default_rng(1).integers(0, 255, (12, 8, 3), np.uint8).repeat(10, 0).repeat(10, 1)
    assert ciri.pattern(garis) == "bergaris" and ciri.pattern(np.full((120, 80, 3), 90, np.uint8)) == "polos" and ciri.pattern(acak) == "bermotif"
    temuan = [("hat", .8, (20, 0, 80, 40)), ("helmet", .9, (0, 300, 60, 380)), ("glasses", .7, (30, 40, 70, 50)), ("jacket", .3, (0, 50, 100, 200))]
    assert ciri.worn(temuan, (400, 100)) == ("topi", ["kacamata"]), "helm di dekat kaki bukan dipakai"
    f, b = POLOS.copy(), badan(.5, .9, .8)
    f[200:500, 560:720] = (160, 30, 30)
    for i, x in ((7, .38), (8, .62), (9, .38), (10, .62)):   # lengan terbuka ke samping
        b["p"][i] = (x, .36 if i < 9 else .55)
    for x in (.38, .62):
        f[250:420, int(x * 1280) - 22:int(x * 1280) + 22] = (110, 150, 205)   # warna kulit
    assert ciri.sleeves(f, b["p"], b["c"]) == "pendek"
    f[:] = (160, 30, 30)
    assert ciri.sleeves(f, b["p"], b["c"]) == "panjang"


def uji_bolak_balik():
    merah, biru, hitam = (ciri.signature(np.full((80, 60, 3), c, np.uint8)) for c in ((30, 30, 200), (200, 40, 30), (15, 15, 15)))
    db.x("DELETE FROM visits")
    t = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1))
    assert [ciri.visit(f"e{n}", merah, hitam, t + s) for n, s in enumerate((0, 60, 600, 1200))] == [1, 1, 2, 3]
    assert ciri.visit("x", biru, hitam, t + 1300) == 1 and ciri.visit("y", merah, biru, t + 1300) == 1
    assert ciri.visit("z", merah, hitam, t + 86400) == 1, "hari baru mulai dari satu"
    db.x("DELETE FROM visits")


def uji_wajah_dua_gambar():
    t, ev = detect.Track("orang", "Orang", (.4, .3, .5, .8), .9, 1000), {"who": ""}
    lihat = lambda *a: detect.Detector._name(t, *a, ev, 1000)
    lihat("dikenal", "Budi")
    assert t.who == "" and t.maybe == "Budi", "satu gambar baru dugaan"
    lihat("asing", "")
    lihat("dikenal", "Budi")
    assert t.who == ev["who"] == "Budi" and not t.maybe
    t2 = detect.Track("orang", "Orang", (.4, .3, .5, .8), .9, 1000)
    for st, n in (("asing", ""), ("dikenal", "Ani"), ("asing", ""), ("asing", ""), ("dikenal", "Budi")):
        detect.Detector._name(t2, st, n, None, 1000)
    assert t2.who == ""


def uji_plat_terbanyak():
    assert plates.vote(["B 1234 XYZ", "B 1284 XYZ", "B 1234 XYZ"]) == ("B 1234 XYZ", True)
    assert plates.vote(["B 1234 XYZ"]) == ("B 1234 XYZ", False) and plates.vote([]) == ("", False)
    assert plates.vote(["B 1234 XYZ", "B 1234 XYC", "B 1284 XYZ"])[0] == "B 1234 XYZ"


def uji_periksa_dua_kali():
    """Temuan yang ditolak model kedua tidak menjadi kejadian; yang disetujui tetap jalan."""
    class Kedua:
        ada = False

        def predict(self, img, **k):
            h, w = img.shape[:2]
            kotak = [types.SimpleNamespace(xyxy=np.array([[w * .28, h * .06, w * .72, h * .94]]))] if self.ada else []
            return [types.SimpleNamespace(boxes=kotak)]
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal", "double_check": True})

    def putar(ada, yakin=.6):
        d, buka = detect.Detector(), []
        d.second, d._twice, d._identify = Kedua(), types.SimpleNamespace(submit=segera), lambda *a: None
        d.second.ada = ada
        d._open = lambda *a: buka.append(a[0])
        for i in range(10):
            d._tracks(POLOS, d.tracker.update([("orang", "Orang", (.4, .3, .5, .7), yakin)], 5e9 + i / 5), 5e9 + i / 5)
        return len(buka), len(d._boxes)
    db.x("DELETE FROM ratings")
    assert putar(False) == (0, 0)
    assert putar(True)[0] and putar(False, .9)[0], "yang sangat yakin tidak perlu ditahan"
    d = detect.Detector()
    d.second, d._twice, d._identify, buka = Kedua(), types.SimpleNamespace(submit=lambda *a: None), lambda *a: None, []
    d._open = lambda *a: buka.append(a[0])
    for i in range(20):
        d._tracks(POLOS, d.tracker.update([("orang", "Orang", (.4, .3, .5, .7), .6)], 5e9 + i / 5), 5e9 + i / 5)
    assert buka, "pemeriksa yang macet tidak boleh menahan peringatan"


def uji_alarm_salah_ditahan():
    f = POLOS.copy()
    f[250:500, 540:640] = np.random.default_rng(3).integers(0, 255, (10, 4, 3), np.uint8).repeat(25, 0).repeat(25, 1)
    kotak = (.42, .34, .5, .7)
    db.x("DELETE FROM ratings")
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal"})

    def muncul(gambar, mode="normal"):
        cfg.update({"mode": mode, "siren_auto": False})
        d, buka = detect.Detector(), []
        d._identify, d._open = lambda *a: None, lambda *a: buka.append(1)
        for i in range(8):
            d._tracks(gambar, d.tracker.update([("orang", "Orang", kotak, .9)], 6e9 + i / 5), 6e9 + i / 5)
        cfg.update({"mode": "normal"})
        return bool(buka)
    assert muncul(f)
    eid = db.add_event("orang", "Orang", "waspada")
    ketelitian.remember(eid, "orang", "Orang", kotak, ketelitian.look(f, kotak))
    i = komando.act(eid, "palsu", "uji")
    assert i["status"] == "palsu" and db.one("SELECT ok FROM ratings WHERE id=?", eid)["ok"] == 0
    assert not muncul(f), "yang mirip di tempat yang sama ditahan"
    assert muncul(f, "siaga"), "saat siaga satu penilaian belum cukup untuk menahan"
    lain = POLOS.copy()
    lain[250:500, 540:640] = np.random.default_rng(9).integers(0, 255, (10, 4, 3), np.uint8).repeat(25, 0).repeat(25, 1)
    assert muncul(lain), "orang sungguhan di tempat yang sama tetap dilaporkan"
    komando.act(eid, "buka", "uji")
    assert muncul(f), "penilaian yang dibatalkan tidak berlaku lagi"


def uji_nilai_ketelitian():
    db.x("DELETE FROM ratings")
    assert ketelitian.score()["pct"] is None and "belum ada" in ketelitian.text()
    ids = [db.add_event("orang", "Orang", "normal") for _ in range(4)]
    for n, e in enumerate(ids):
        ketelitian.remember(e, "orang", "Orang", (.1, .1, .2, .4), [])
        ketelitian.rate(e, n != 0, "uji")
    s = ketelitian.score()
    assert (s["rated"], s["pct"]) == (4, 75) and "75%" in ketelitian.text()
    login(app)
    assert app.post(f"/api/events/{ids[0]}/rate", json={"ok": True}, headers=H).json()["pct"] == 100
    assert app.post("/api/events/tidak-ada/rate", json={"ok": True}, headers=H).status_code == 404
    assert app.get("/api/accuracy").json()["extras"]["Ukur tinggi"] == "belum diukur"


def uji_benda_jauh():
    d = detect.Detector()
    cfg.update({"zoom_far": True, "zones": []})
    lihat = []
    d.predict = lambda part: lihat.append(part.shape) or [("orang", "Orang", (.4, .3, .6, .8), .7), ("orang", "Orang", (.0, .3, .1, .8), .7)]
    d._regions, d._motion_last = [{"box": [.8, .2, .84, .28]}], 100
    got = d._closer(POLOS, [], 100)
    assert lihat == [(240, 426, 3)] and len(got) == 1, "yang terpotong tepi pembesaran tidak dipakai"
    b = got[0][2]
    assert abs(b[0] - (.82 - 1 / 6 + .4 / 3)) < .01 and b[3] - b[1] < .17
    assert d._closer(POLOS, [], 100.5) == [] and len(lihat) == 1, "paling sering sekali sedetik"
    d._slow = .9
    assert d._closer(POLOS, [], 105) == [], "laptop lambat tidak dibebani"


def uji_suara():
    t = suara.Ear()
    nilai = np.zeros(521)
    t.scores = lambda x: nilai
    keras = np.full(suara.WINDOW, .1, np.float32)
    dengar = lambda n, t0: [t.hear(keras, t0 + i * .5) for i in range(n)]
    assert dengar(4, 100) == [""] * 4
    nilai[11] = .9
    assert dengar(4, 200) == ["", "Teriakan", "", ""], "sekali lapor, tidak berulang"
    nilai[:] = 0
    dengar(6, 300)
    nilai[437] = .6
    assert dengar(1, 400) == ["Kaca pecah"]
    suara.siren.active_asli = None
    pesan.clear()
    cfg.update({"mode": "siaga"})
    t.report("Kaca pecah", time.time())
    cfg.update({"mode": "normal"})
    e = db.events(1, kind="suara")[0]
    assert e["level"] == "bahaya" and pesan[0][1] == "bahaya" and komando.classify(e) == ("kriminal", 3)
    t.muted = 1e12
    nilai[11] = 1
    assert dengar(6, 9000) == [""] * 6, "suara sirine sendiri tidak dihitung"


def uji_paket():
    sebelum, sesudah = POLOS.copy(), POLOS.copy()
    sesudah[500:600, 600:720] = (60, 110, 160)
    kardus = ("cardboard box", .8, (600, 500, 720, 600))
    asli = benda.eyes.see
    isi = {id(sebelum): [], id(sesudah): [kardus]}
    benda.eyes.see = lambda img, *a: isi[id(img)]
    try:
        assert benda.packages(sebelum, sesudah, [(.5, .8)]) == ([(kardus[2], True)], [])
        assert benda.packages(sesudah, sebelum, [(.5, .8)]) == ([], [(kardus[2], True)])
        assert benda.packages(sebelum, sesudah, [(.05, .8)]) == ([], []), "orangnya tidak pernah mendekat"
        sama = sebelum.copy()
        isi[id(sama)] = [kardus]
        assert benda.packages(sebelum, sama, []) == ([], []), "model berganti pendapat, gambarnya sama"
        isi[id(sesudah)] = [("rocket", .6, kardus[2]), ("person", .9, kardus[2])]
        assert benda.packages(sebelum, sesudah, []) == ([(kardus[2], False)], []), "namanya meleset, barangnya tetap ketahuan"
        assert benda.packages(sebelum, sesudah, [], [(.45, .65, .6, .9)]) == ([], []), "pintu yang dibuka bukan barang"
        isi[id(sesudah)] = [kardus]
        d = detect.Detector()
        siap, benda.eyes.ready = benda.eyes.ready, lambda: True
        pesan.clear()
        try:
            ev = {"calm": (0, sesudah, 3, False), "feet": [(.5, .8)], "who": "", "start": time.time(), "seen": time.time()}
            d._packages(ev, sebelum, 3, False)
            assert pesan and "Paket diambil" in pesan[0][0] and pesan[0][1] == "waspada"
            pesan.clear()
            d._packages({**ev, "calm": (0, sebelum, 3, False)}, sesudah, 3, False)
            assert "Paket ditaruh" in pesan[0][0] and pesan[0][1] == "normal"
            pesan.clear()
            d._packages(ev, sebelum, 4, False)
            assert not pesan, "kamera bergeser di tengah kejadian"
        finally:
            benda.eyes.ready = siap
    finally:
        benda.eyes.see = asli


def uji_cari_benda():
    assert "bicycle" in benda.translate("sepeda") and "umbrella" in benda.translate("cari payungku") and benda.translate("zzz") == []
    assert benda.translate("tong sampah") != benda.translate("sampah")
    nama, lihat = {"umbrella", "car"}, []
    asli = benda.eyes.see, benda.eyes.names
    benda.eyes.names = lambda: nama
    benda.eyes.see = lambda img, conf=.2, size=640: lihat.append(img.shape) or ([("umbrella", .6, (10, 10, 90, 90))] if img.shape[0] < 720 and len(lihat) == 2 else [("car", .9, (600, 300, 800, 500))])
    try:
        d = benda.find(POLOS, "mobil")
        assert [x["where"] for x in d["items"]] == ["tengah"] and len(lihat) == 1
        lihat.clear()
        d = benda.find(POLOS, "payung")
        assert len(lihat) == 5 and d["items"][0]["where"] == "kiri atas" and "1 terlihat" in benda.found_text(d)
        try:
            benda.find(POLOS, "dinosaurus")
            raise AssertionError
        except ValueError as e:
            assert "dinosaurus" in str(e)
    finally:
        benda.eyes.see, benda.eyes.names = asli


def _pagar(buka=False, terang=1.0, derau=0):
    f = np.full((720, 1280, 3), 120, np.uint8)
    f[200:600, 400:700] = 150
    if buka:
        f[200:600, 400:430] = 40
        f[260:600, 430:700] = 90
        f[420:430, 430:700] = 30
    else:
        for x in range(400, 700, 30):
            f[200:600, x:x + 8] = 40
    g = f * terang + np.random.default_rng(derau).normal(0, 6, f.shape)
    return np.clip(g, 0, 255).astype(np.uint8)


def uji_pintu():
    cfg.update({"zones": [{"type": "pintu", "name": "Pagar depan", "points": [[.3, .26], [.56, .26], [.56, .85], [.3, .85]]}], "door_minutes": 5, "night_start": "", "night_end": ""})
    db.set_meta(pintu.META, "")
    d = pintu.Doors()
    assert cfg.zones[0]["name"] == "Pagar depan" and not d.view()[0]["shut"]
    d.save(0, "tutup", _pagar(), False, "utama")
    pesan.clear()
    putar = lambda f, t0, sec, gray=False, busy=(), at="utama": [d.tick(f, gray, list(busy), at, t0 + s) for s in range(0, sec, 2)]
    putar(_pagar(terang=.6, derau=1), 1000, 20)
    assert d.view()[0]["open"] is False, "lebih gelap bukan berarti terbuka"
    putar(_pagar(True, derau=2), 1020, 100, busy=[(.4, .3, .5, .8)])
    assert d.view()[0]["open"] is False, "tertutup orang: belum dinilai"
    putar(_pagar(True, derau=2), 1200, 280)
    assert d.view()[0]["open"] is True and not pesan
    putar(_pagar(True, derau=2), 1480, 60)
    assert len(pesan) == 1 and "Pagar depan terbuka" in pesan[0][0] and pesan[0][1] == "waspada"
    tombol = [b for r in pesan[0][2] for _, b in r if b.startswith("pintu:")][0]
    assert "Tidak diingatkan" in d.hush(tombol[6:])
    putar(_pagar(True, derau=2), 1540, 4000)
    assert len(pesan) == 1
    putar(_pagar(derau=4), 6000, 20)
    assert "tertutup lagi" in pesan[-1][0]
    malam = np.repeat(_pagar(terang=.5, derau=5)[:, :, :1], 3, 2)
    putar(malam, 6022, 20, gray=True)
    assert "tutup-malam" in next(iter(pintu.refs().values())), "contoh malam disimpan sendiri saat pagarnya tertutup"
    n = len(pesan)
    putar(_pagar(True), 7000, 900, at="lain")
    assert len(pesan) == n, "kamera sedang menghadap ke tempat lain"
    for state, at, kata in (("buka", "utama", "sebaliknya"), ("tutup", "lain", "posisi utama")):
        try:
            d.save(0, state, _pagar(), False, at)
            raise AssertionError(kata)
        except ValueError as e:
            assert kata in str(e)
    cfg.update({"zones": []})


def uji_cari_ciri():
    db.x("DELETE FROM events")
    a, b = db.add_event("orang", "Orang", start=time.time() - 50), db.add_event("orang", "Orang", start=time.time() - 40)
    db.set_event(a, profile={"activity": "berjalan", "top": "merah", "pattern": "bergaris", "sleeve": "pendek", "bottom": "hitam", "head": "topi", "height": [164, 172], "age": "dewasa", "score": 10})
    db.set_event(b, profile={"activity": "berdiri", "top": "putih", "bottom": "merah", "score": 10, "others": [{"activity": "berdiri", "top": "hijau", "head": "helm"}]})
    cari_ = lambda q: [e["id"] for e in cari.search(q)]
    assert cari_("orang baju merah") == [a] and cari_("celana merah") == [b] and cari_("lengan pendek pakai topi") == [a] and cari_("helm") == [b] and cari_("baju ungu") == [] and cari_("yang") == [] and set(cari_("orang")) >= {a, b}
    teks = db.event(a)["text"]
    assert teks == "Berjalan, baju merah bergaris lengan pendek, celana hitam, memakai topi, tinggi sekitar 164-172 cm, perkiraan umur dewasa", teks
    login(app)
    assert [e["id"] for e in app.get("/api/search", params={"q": "baju merah"}).json()["items"]] == [a]


def uji_kartu_tiap_orang():
    from v10.pusat.detect import Detector
    d = Detector()
    ev = {"profile": {}, "cards": {}, "kind": "orang"}
    for n, (baju, skor) in enumerate((("merah", 50), ("biru", 20))):
        t = detect.Track("orang", "Orang", (.1, .1, .2, .5), .9, 1)
        t.profile = {"activity": "berdiri", "top": baju, "score": skor, "level": "waspada"}
        d._keep_profile(ev, t)
    assert ev["profile"]["top"] == "merah" and [o["top"] for o in ev["profile"]["others"]] == ["biru"]
    teks = d.caption({**ev, "level": "waspada", "who": "", "label": "Orang", "start": 0, "reasons": [], "plate": "", "owner": ""})
    assert "Orang 2: Berdiri, baju biru" in teks


def uji_tombol_baru_telegram():
    from v10.pusat import bot as b
    kirim = []
    asli = b.tg, detect.Detector.find_object
    b.tg = lambda m, **k: kirim.append((m, k)) or {}
    detect.Detector.find_object = lambda self, w: {"word": w, "items": [], "photo": b"jpg"}
    cfg.update({"telegram_token": "1:uji", "telegram_chat": "42"})
    eid = db.add_event("orang", "Orang", "normal")
    try:
        def kata(data="", teks=""):
            kirim.clear()
            src = {"message": {"message_id": 7, "chat": {"id": 42}}}
            b.bot.handle({"callback_query": {"id": "1", "data": data, "from": {"first_name": "F"}, **src}} if data else {"message": {"message_id": 1, "chat": {"id": 42}, "from": {"first_name": "F"}, "date": time.time(), "text": teks}})
            return " ".join(str(k.get("text") or k.get("caption") or "") for m, k in kirim if m != "answerCallbackQuery")
        assert "Dicatat benar" in kata(f"nilai:benar:{eid}") and "Dicatat salah" in kata(f"nilai:palsu:{eid}")
        assert "Ketik nama benda" in kata("find:") and "Payung tidak terlihat" in kata(teks="payung")
        assert "Ketik ciri" in kata("who:") and "tidak ada yang cocok" in kata(teks="baju ungu topi")
        assert "ketik tingginya" in kata("tall").lower() and "antara 100" in kata(teks="20 cm")
        assert "Belum ada yang ditandai" in kata(teks="/pintu") and "Periksa dua kali" in kata(teks="/ketelitian")
        assert catat.rating("x", "normal")[0][1] == "nilai:benar:x" and catat.rating("x", "bahaya")[1][1] == "inc:palsu:x"
    finally:
        b.tg, detect.Detector.find_object = asli
        cfg.update({"telegram_token": "", "telegram_chat": ""})


def uji_arah_kamera():
    p = camera.Ptz()
    p._cmd = lambda *a: "<PresetToken>7</PresetToken>"
    n = p.turns
    p.move("kiri", .1)
    assert p.at == "lain" and p.turns > n
    p.save("Depan rumah", True)
    assert p.at == "utama"
    p.move("atas", .1)
    p.goto()
    assert p.at == "utama"
    db.x("DELETE FROM presets WHERE name='Depan rumah'")


def uji_perilaku_lama_tetap():
    """Fitur tambahan tidak boleh mengubah adegan biasa."""
    cfg.update({"zones": [], "night_start": "", "night_end": "", "mode": "normal", "crowd": 3})
    hasil = _adegan(lambda t: [("orang", "Orang", (.05 + t * .05, .3, .13 + t * .05, .7))], 6)
    assert hasil and all(lv == "normal" and not r for _, lv, r in hasil), hasil[-1]


if __name__ == "__main__":
    gagal, mau = 0, sys.argv[1:]
    for name, f in [(n, f) for n, f in globals().items() if n.startswith("uji_") and (not mau or n[4:] in mau)]:
        try:
            f()
            print("  OK  ", name[4:])
        except Exception as e:
            gagal += 1
            import traceback
            print("  GAGAL", name[4:], type(e).__name__, e, [x.lineno for x in traceback.extract_tb(e.__traceback__)][-3:])
    print("SEMUA LOLOS" if not gagal else f"{gagal} GAGAL")
    sys.exit(bool(gagal))
