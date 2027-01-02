"""Uji versi 33: periksa diri, pemulihan per bagian, pemeriksaan sambungan sebelum pembaruan, putaran yang mengikuti orang, dan berkas kejadian.
Jalankan: python -m v10.tests.test_tahap4. Tidak butuh internet."""
import io
import json
import pathlib
import sys
import threading
import time
import zipfile

from v10.tests.test_pusat import H, app, cfg, db, login
from v10.pusat import alerts, app as aplikasi, berkas, camera, core, drive, komando, pagi, periksa, pulih, supervisor, updater, vault
from v10.pusat.detect import detector
from v10.pusat.record import recorder

import numpy as np  # noqa: E402


class Ganti:
    """Ganti beberapa fungsi sementara, lalu kembalikan."""

    def __init__(self, *isi):
        self.isi = isi

    def __enter__(self):
        self.asli = [(o, n, o.__dict__.get(n, self)) for o, n, _ in self.isi]
        for o, n, v in self.isi:
            setattr(o, n, v)

    def __exit__(self, *a):
        for o, n, v in reversed(self.asli):
            delattr(o, n) if v is self else setattr(o, n, v)


def uji_denyut():
    p = pulih.Pulse()
    p.beat -= 500
    assert p.silent(time.time()) > 499 and not p.is_set() and p.silent(time.time()) < 1
    t = threading.Thread(target=p.wait, args=(5,))
    t.start()
    time.sleep(.1)
    assert p.silent(time.time() + 9999) == 0, "sedang menunggu giliran bukan macet"
    p.set()
    t.join(1)
    assert not t.is_alive() and p.is_set()


def uji_nyalakan_satu_bagian():
    jalan, lepas = [], threading.Event()

    def kerja(nama, ev):
        jalan.append((nama, ev))
        if len(jalan) == 2:
            lepas.wait(20)      # macet: tidak menengok tanda berhenti
        while not ev.wait(.02):
            pass
    try:
        aplikasi.service("uji-a", kerja, "a", aplikasi.stop)
        time.sleep(.1)
        aplikasi.service("uji-b", kerja, "b", aplikasi.stop)
        time.sleep(.1)
        a, b = aplikasi._threads["uji-a"], aplikasi._threads["uji-b"]
        b.join = lambda t: None
        assert aplikasi.restart_part("uji-b") and not aplikasi.restart_part("tidak ada")
        time.sleep(.1)
        assert [n for n, _ in jalan] == ["a", "b", "b"] and a.is_alive() and jalan[1][1].is_set() and not jalan[2][1].is_set() and not aplikasi.stop.is_set()
        del b.join
        lepas.set()
        b.join(2)
        assert not b.is_alive(), "yang lama berhenti begitu lepas dari macetnya"
    finally:
        for n in ("uji-a", "uji-b"):
            aplikasi.pulses.pop(n).set()
            aplikasi._parts.pop(n)


def uji_pemulihan():
    kirim, baiki, mati = [], [], []
    sakit = {"rekam": "rekaman tidak bertambah"}
    p = {n: pulih.Pulse() for n in ("rekam", "deteksi", "laporan")}
    pulih.state.clear()
    pulih._fixed.clear()
    db.set_meta("pulih_server", "")
    t = 1_900_000_000.0
    for x in p.values():
        x.beat = t
    import os
    lama = os.environ.get("SATPAM_SUPERVISED")
    os.environ["SATPAM_SUPERVISED"] = "1"
    try:
        with Ganti((alerts, "send", lambda s, *a, **k: kirim.append(s)), (pulih, "fix", lambda n, w: baiki.append(n)), (pulih, "trouble", lambda n, now: sakit.get(n, "")), (aplikasi, "shutdown", mati.append)):
            def maju(detik):
                nonlocal t
                for _ in range(detik // 15):
                    t += 15
                    for x in p.values():
                        x.beat = t
                    pulih.step(t, p, t - 9999)
            maju(120)
            assert not baiki, "gangguan sesaat dibiarkan dulu"
            maju(60)
            assert baiki == ["rekam"] and not kirim, "hanya bagian yang macet"
            sakit.clear()
            maju(60)
            assert "rekam" not in pulih.state and "Rekaman sempat macet" in kirim[0] and pulih.report()["last"][0]["part"] == "Rekaman"
            sakit["rekam"] = "macet"
            maju(3600)
            assert any("belum pulih" in s for s in kirim) and len([s for s in kirim if "belum pulih" in s]) == 1 and mati == [10], (kirim, mati)
            maju(3600)
            assert mati == [10], "server tidak dimulai ulang berkali-kali"
            sakit.clear()
            maju(60)
            p["laporan"].beat = t - 4000
            baiki.clear()
            pulih.step(t, {"laporan": p["laporan"]}, t - 9999)
            assert baiki == ["laporan"], "yang diam terlalu lama dinyalakan lagi"
            baiki.clear()
            pulih.state.clear()
            pulih.step(t, {"laporan": p["laporan"]}, t - 10)
            assert not baiki, "yang baru menyala belum dinilai"
    finally:
        os.environ.pop("SATPAM_SUPERVISED") if lama is None else None
        pulih.state.clear()


def uji_gejala():
    kini = time.time()
    with Ganti((camera.reader, "online", lambda: True), (detector, "model", object()), (detector, "_seen_at", kini - 300), (camera.ptz, "_until", 0.0), (recorder, "wanted", lambda: True), (recorder, "running", False), (recorder, "error", "")):
        assert pulih.trouble("deteksi", kini) and pulih.trouble("rekam", kini)
        detector._seen_at = kini
        recorder.running = True
        assert not pulih.trouble("deteksi", kini) and not pulih.trouble("rekam", kini)
    with Ganti((camera.reader, "online", lambda: False), (detector, "model", object()), (detector, "_seen_at", 0.0)):
        assert not pulih.trouble("deteksi", kini), "kamera mati bukan salah deteksi"
    for n in pulih.PARTS:
        pulih.trouble(n, kini)


def uji_periksa_diri():
    putar, tg = [], []
    semula = dict(cfg._v)
    cfg.update({"rtsp_url": "rtsp://a:b@10.0.0.9:554/x", "telegram_token": "1:uji", "telegram_chat": "42", "discord_webhook": "https://discord.test/hook", "siren_camera": True, "mode": "normal"})
    class Pemutar:
        ts, seq, frame = time.time(), 5, (np.random.rand(72, 128, 3) * 255).astype("uint8")
    def tele(m, **k):
        tg.append(m)
        return {"ok": True}
    try:
        with Ganti((camera.reader, "online", lambda: True), (camera.reader, "wait", lambda s, t=5: s + 1), (camera.reader, "frame", Pemutar.frame), (camera.hub, "info", lambda: {"video": "h264", "audio": True, "speaker": True, "viewers": 0}),
                   (periksa, "call", lambda c, **k: type("R", (), {"stderr": b"x max_volume: -31.2 dB"})()), (periksa, "recording", lambda: (True, "ok")), (camera.hub, "play", lambda u: (putar.append(camera._sounds[u.split("/")[-1][:-4]]), (True, "Diputar"))[1]),
                   (camera.hub, "hush", lambda: None), (alerts, "tg", tele), (alerts, "http", lambda *a, **k: b"{}"), (periksa, "CHECKS", tuple((n, (lambda: (True, "ok")) if n in ("Rekaman", "Deteksi", "Google Drive") else f) for n, f in periksa.CHECKS))):
            r = periksa.run()
        hasil = {x["name"]: x for x in r["rows"]}
        assert r["bad"] == 0, r
        assert len(hasil) == 12 and "tanpa bunyi" in hasil["Sirine"]["text"] and sorted(tg) == ["getChat", "getMe"]
        import wave
        w = wave.open(io.BytesIO(putar[0]))
        assert set(w.readframes(w.getnframes())) == {0}, "uji sirine benar-benar hening"
        assert "semua sehat" in periksa.text(r) and "sirine diuji tanpa bunyi" in periksa.line() and periksa.line() in pagi.text()
        # yang gagal dipulihkan dulu, lalu dicoba sekali lagi
        coba, baiki = [], []
        def rekam():
            coba.append(1)
            return (False, "macet") if len(coba) == 1 else (True, "jalan")
        with Ganti((periksa, "CHECKS", (("Rekaman", rekam), ("Telegram", lambda: 1 / 0), ("Sirine", lambda: (None, "x")))), (pulih, "fix", lambda n, w: baiki.append(n)), (periksa.time, "sleep", lambda s: None)):
            r = periksa.run(repair=True)
        assert baiki == ["rekam"] and r["bad"] == 1 and "(setelah dipulihkan)" in periksa.text(r) and "Telegram" in periksa.line()
        # kegagalan yang umum dijelaskan
        with Ganti((alerts, "tg", lambda *a, **k: (_ for _ in ()).throw(OSError("putus https://api.telegram.org/bot1:uji/getMe")))):
            ok, t = periksa.telegram()
            assert ok is False and "1:uji" not in t
        with Ganti((camera.reader, "online", lambda: True), (camera.reader, "wait", lambda s, t=5: s + 1), (camera.reader, "frame", np.zeros((9, 9, 3), "uint8"))):
            assert periksa.camera_()[0] is False
        cfg.update({"mode": "privasi"})
        assert periksa.sound()[0] is None and periksa.detection()[0] is None and periksa.recording()[0] is None
        cfg.update({"mode": "normal"})
        periksa._lock.acquire()
        try:
            periksa.run()
            raise AssertionError("dua pemeriksaan sekaligus")
        except RuntimeError:
            pass
        finally:
            periksa._lock.release()
        login(app)
        assert app.get("/api/check").json()["last"]["rows"]
    finally:
        cfg.update({k: semula.get(k, core.BY_KEY[k].default) for k in ("rtsp_url", "telegram_token", "telegram_chat", "discord_webhook", "siren_camera")})


def uji_drive_periksa():
    isi, hapus = {}, []
    def naik(p, path, size, md5, stop):
        isi["x"] = p.read_bytes()
        return "x"
    with Ganti((drive, "ready", lambda: True), (drive, "upload", naik), (drive, "open_file", lambda f: io.BytesIO(isi[f])), (drive, "delete", hapus.append)):
        assert periksa.drive_()[0] and hapus == ["x"]
        with Ganti((drive, "open_file", lambda f: io.BytesIO(b"lain"))):
            assert periksa.drive_()[0] is False and hapus == ["x", "x"], "file uji selalu dihapus"
    assert not list(core.TMP.glob("periksa-*"))


def uji_sambungan_pembaruan():
    akar = pathlib.Path(__file__).resolve().parents[2]
    with Ganti((updater, "_links_of", lambda r: {"kamera": True, "Telegram": False}), (periksa, "links", lambda: {"kamera": True, "Telegram": True})):
        try:
            updater._check_links(akar)
            raise AssertionError("versi yang memutus Telegram diterima")
        except OSError as e:
            assert "Telegram" in str(e) and "kamera" not in str(e)
        with Ganti((periksa, "links", lambda: {"kamera": True, "Telegram": False})):
            updater._check_links(akar)       # internet mati: bukan salah versi baru
    with Ganti((updater, "_links_of", lambda r: None)):
        updater._check_links(akar)           # versi lama tidak mengenal pemeriksaan ini
    semula = cfg.rtsp_url
    cfg.update({"rtsp_url": "rtsp://a:b@127.0.0.1:9/x"})
    try:
        got = updater._links_of(akar)        # sungguhan, di proses terpisah
        assert got and got["kamera"] is False, got
        assert not list(core.DATA.glob("uji-*")), "salinan pengaturan dihapus lagi"
    finally:
        cfg.update({"rtsp_url": semula})


def uji_putaran_ikut_orang():
    def coba(lihat, usil=None, rumah=True):
        p, arah, t = camera.Ptz(), [], {"now": time.time()}
        db.x("DELETE FROM presets")
        if rumah:
            db.x("INSERT INTO presets(name,token,home) VALUES('Utama','1',1)")
        def perintah(n, isi=""):
            if n == "SetPreset":
                raise RuntimeError("tidak bisa")
            arah.append(n)
            return ""
        def gerak(d, s=None):
            arah.append((d, round(s, 2)))
            p.at = "lain"
            if usil and len([a for a in arah if isinstance(a, tuple)]) == usil:
                p.turns += 1
        class Jam:
            def __getattr__(self, n):
                return getattr(time, n)
            def time(self):
                return t["now"]
            def sleep(self, s):
                t["now"] += s
        def tengok():
            t["now"] += 1
            return lihat.pop(0) if lihat else None
        p._cmd, p.move = perintah, gerak
        with Ganti((camera, "time", Jam())):
            hasil = p.patrol(tengok, 30)
        return p, hasil, arah
    cfg.update({"patrol_turn": 2.0})
    p, (ok, _), arah = coba([])
    assert ok and arah == [("kiri", 1.0)] * 2 + [("kanan", 1.0)] * 4 + ["GotoPreset"] and not p.followed and p.at == "utama"
    p, (ok, _), arah = coba([None, .5, .9, .6, .5])
    assert ok and p.followed and arah[:2] == [("kiri", 1.0)] * 2 and arah[2][0] == "kanan" and arah[2][1] < 1 and arah[-1] == "GotoPreset" and len(arah) == 4, arah
    p, (ok, _), arah = coba([.9] + [.95] * 99)
    assert ok and arah[-1] == "GotoPreset" and len(arah) < 9, "tidak berputar terus mengejar orang"
    p, (ok, kenapa), arah = coba([], usil=2)
    assert not ok and "digerakkan orang" in kenapa and arah == [("kiri", 1.0)] * 2, "orang yang menggerakkan kamera didahulukan"
    p, (ok, _), arah = coba([.9, .9, .5], rumah=False)
    geser = sum(s if d == "kanan" else -s for d, s in arah)
    assert ok and abs(geser) < .05, ("tanpa posisi tersimpan, kamera kembali ke tempat semula", arah)
    db.x("DELETE FROM presets")
    cfg.update({"patrol_turn": core.BY_KEY["patrol_turn"].default})


def uji_letak_orang():
    from v10.pusat.detect import Track
    lama = detector.tracker.tracks
    try:
        nanti = time.time() + 5
        detector.tracker.tracks = [Track("orang", "Orang", (.1, .2, .2, .5), .9, nanti), Track("orang", "Orang", (.6, .1, .9, .9), .9, nanti), Track("kendaraan", "Mobil", (0, 0, 1, 1), .9, nanti)]
        with Ganti((detector, "_seen_at", nanti)):
            assert abs(detector.spot() - .75) < .001
            detector.tracker.tracks = []
            assert detector.spot() is None
    finally:
        detector.tracker.tracks, detector._want = lama, 0.0


def uji_berkas():
    from PIL import Image
    eid = db.add_event("orang", "Orang", "bahaya", ["masuk zona bahaya", "jam rawan"])
    foto, klip = core.MEDIA / "uji" / f"{eid}.jpg", core.MEDIA / "uji" / f"{eid}.mp4"
    foto.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1280, 720), "#345").save(foto)
    klip.write_bytes(b"klip" * 5000)
    db.set_event(eid, photo=f"uji/{eid}.jpg", clip=f"uji/{eid}.mp4", note="Catatan " + "panjang sekali " * 300, end=time.time())
    komando.act(eid, "benar", "Budi")
    komando.act(eid, "kunci", "Budi")
    for n in range(60):
        komando.act(eid, "catatan", "Budi", f"langkah {n} " + "x" * (200 if n == 3 else 5) + " 🙂")
    login(app)
    r = app.get(f"/api/incidents/{eid}/file")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and r.content.count(b"/Type /Page\n") + r.content.count(b"/Type /Page ") >= 2, r.headers
    r = app.get(f"/api/incidents/{eid}/file?kind=zip")
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["berkas.pdf", "foto.jpg", "klip.mp4", "sha256.txt"] and z.read("klip.mp4") == klip.read_bytes()
    import hashlib
    assert hashlib.sha256(klip.read_bytes()).hexdigest() in z.read("sha256.txt").decode()
    klip.unlink()
    foto.write_bytes(b"bukan foto")
    assert berkas.pdf(eid).is_file(), "berkas tetap jadi walau foto rusak dan klip hilang"
    assert app.get("/api/incidents/tidak-ada/file").status_code in (400, 404, 409, 422)


def uji_catatan_gagal():
    from v10.pusat import diagnosa
    kirim = []
    cfg.update({"telegram_token": "123456:" + "z" * 30, "telegram_chat": "42"})
    (core.DATA / "pengawas.log").write_text("2027-01-02 07:16:00,1 ERROR Versi 5d6ade3 gagal, kembali ke versi sebelumnya\n")
    (core.DATA / "server.log").write_text("2027-01-02 07:00:00,1 INFO jauh\n2027-01-02 07:15:30,1 ERROR Gagal memulai\nTraceback baris lanjutan\nValueError: " + cfg.telegram_token + "\n2027-01-02 07:20:00,1 INFO sesudah\n")
    (core.DATA / "server-keluaran.log").write_text("Satpam 33.0 menyala\nFatal Python error: uji\nSatpam 32.0 menyala\n")
    for p in (diagnosa.TOLD, diagnosa.TRY):
        p.unlink(missing_ok=True)
    try:
        with Ganti((alerts, "tg", lambda m, **k: kirim.append(k))):
            supervisor.save_state(current="e" * 64, good="f" * 64, bad=["5d6ade3" + "0" * 57])
            diagnosa.early().join(30)
            isi = kirim[0]["file"][2].decode()
            assert "5d6ade3" in kirim[0]["caption"] and "Fatal Python error" in isi and "Traceback baris lanjutan" in isi and "z" * 20 not in isi, isi
            diagnosa.early().join(30)        # versi ini sendiri gagal sekali
            assert len(kirim) == 2 and "dicoba lagi" in kirim[1]["caption"]
            supervisor.save_state(good="e" * 64)
            diagnosa.TOLD.write_text(json.dumps({"key": "5d6ade3" + "0" * 57}))
            assert diagnosa.early() is None and diagnosa.early() is None, "versi yang sehat tidak mengirim apa pun"
    finally:
        supervisor.save_state(current="", good="", bad=[], baseline="", previous="")
        cfg.update({"telegram_token": "", "telegram_chat": ""})


def uji_disk_hampir_penuh():
    """Rekaman yang belum ada di Drive tidak dibuang hanya karena sisa disk di bawah batas."""
    import collections
    import shutil
    from v10.pusat import record
    kirim, du, sisa = [], collections.namedtuple("DU", "total used free"), {"gb": 4.0}
    db.x("DELETE FROM recordings")
    db.set_meta("ingat_disk", "0")
    for i in range(6):
        db.x("INSERT INTO recordings(name,start,seconds,bytes,drive) VALUES(?,?,60,1000,?)", f"2027-01-02_07-0{i}-00.mp4", 1000.0 + i, int(i < 2))
    ada = lambda: [r["name"][14:16] for r in db.q("SELECT name FROM recordings ORDER BY start")]
    with Ganti((shutil, "disk_usage", lambda p: du(256 * 2 ** 30, 0, int(sisa["gb"] * 2 ** 30))), (vault, "on", lambda: True), (alerts, "send", lambda s, *a, **k: kirim.append(s))):
        recorder.clean_disk()
        assert ada() == ["02", "03", "04", "05"] and len(kirim) == 1 and "Disk laptop: sisa" in kirim[0], (ada(), kirim)
        recorder.clean_disk()
        assert len(kirim) == 1, "cukup sekali sehari"
        sisa["gb"] = 1.0
        recorder.clean_disk()
        assert ada() == ["04", "05"], "disk genting: yang paling lama dilepas"
    db.x("DELETE FROM recordings")


def uji_jatuh_sekali_belum_gagal():
    s, hasil = supervisor.Supervisor(), []
    sha = "a" * 64
    def jalan(x, root):
        hasil.append(x)
        return "stop" if len(hasil) > 2 or x != sha else "crash"
    s.run_once = jalan
    s.stop = type("E", (), {"is_set": lambda self: False, "wait": lambda self, t: False})()
    with Ganti((supervisor, "choose", lambda: (supervisor.load_state()["current"], core.HOME))):
        supervisor.save_state(current=sha, good="", bad=[])
        s.loop()
    assert hasil == [sha, sha, ""] and supervisor.load_state()["failed"] == sha, hasil
    supervisor.save_state(current="", good="", bad=[], failed="", previous="")


def uji_file_kosong_tidak_menahan_kiriman():
    """Kejadian di laptop 02/01: satu file kosong peninggalan sistem lama membuat semua file sesudahnya tidak pernah terkirim."""
    import os
    d = core.OLD_DATA / "foto"
    d.mkdir(parents=True, exist_ok=True)
    nama, kirim = ["uji-a.jpg", "uji-b.jpg", "uji-c.jpg"], []
    for n, isi in zip(nama, (b"", b"rusak", b"bagus")):
        (d / n).write_bytes(isi)
        os.utime(d / n, (time.time() - 9000,) * 2)
    def upload(p, where, size, md5, stop):
        if p.name == "uji-b.jpg":
            raise drive.DriveError("lain", "file berubah saat dikirim")
        kirim.append(p.name)
        return "id-" + p.name
    daftar = lambda: [(d / n, "lama/foto/" + n, "kejadian") for n in nama if (d / n).is_file()]
    with Ganti((vault, "local_files", daftar), (drive, "find", lambda *a: []), (drive, "upload", upload)):
        vault.sync(threading.Event())
        assert kirim == ["uji-c.jpg"] and vault.state["skipped"] == 2 and not vault.state["waiting"], (kirim, vault.state)
        vault.sync(threading.Event())
        assert vault.state["skipped"] == 2 and not vault.state["waiting"]
        assert (d / "uji-a.jpg").is_file() and (d / "uji-b.jpg").is_file(), "yang belum ada di Drive tidak dihapus"
        vault._rest.clear()
        with Ganti((drive, "upload", lambda *a: (_ for _ in ()).throw(drive.DriveError("internet", "putus")))):
            try:
                vault.sync(threading.Event())
                raise AssertionError("internet putus harus menghentikan kiriman")
            except drive.DriveError as e:
                assert e.why == "internet" and not vault._rest
    assert vault.state["empty"]["lama/foto"][0] == 1
    for n in nama:
        (d / n).unlink(missing_ok=True)
    db.x("DELETE FROM vault WHERE path LIKE 'lama/foto/uji-%'")
    vault.state.update(skipped=0, streak=0)


def uji_isi_disk_dan_video_lama():
    from v10.pusat import bot, diagnosa
    import shutil
    d = core.OLD_DATA / "sweep180"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "putar_20261201.mp4").open("wb") as f:
        f.truncate(60_000_000)
    with (d / "aneh.txt").open("wb") as f:
        f.write(b"x")
    try:
        assert "Video putaran sistem lama: 0,1 GB" in diagnosa.usage_text()
        got = [(k, j) for _, k, j in vault.local_files() if "sweep180" in k]
        assert got == [("lama/sweep180/putar_20261201.mp4", "putaran")] and vault.local(got[0][0]) and not vault.local("lama/models/x.onnx"), got
        vault.state["empty"] = {"lama/foto": [7, 0, 86400 * 30]}
        vault.state["skipped"] = 9
        with Ganti((vault, "on", lambda: True)):
            s = bot.drive_text()
        assert "7 file di data/foto" in s and "dicoba lagi: 2 file" in s, s
    finally:
        vault.state.update(empty={}, skipped=0)
        shutil.rmtree(d)


def uji_timelapse_lama():
    """Gambar hanya dihapus sesudah videonya lengkap dan terbukti sama di Drive."""
    import cv2
    import shutil
    from v10.pusat import lama
    from v10.tests.test_pusat import _gudang
    d, stop = _gudang(), threading.Event()
    hari = lama.BASE / "2026-12-01"
    shutil.rmtree(lama.BASE, ignore_errors=True)
    hari.mkdir(parents=True)
    (lama.BASE / time.strftime("%Y-%m-%d")).mkdir()
    for i in range(40):
        g = np.full((90, 160, 3), 40, np.uint8)
        g[:, i * 4:i * 4 + 4] = 255
        cv2.imwrite(str(hari / f"00-{i:02d}-00.jpg"), g)
    (hari / "00-50-00.jpg").write_bytes(b"")
    lama._failed.clear()
    video = lama.BASE / "hari-2026-12-01.mp4"
    try:
        assert lama.step() == "buat" and video.is_file()
        assert lama.step() == "tunggu" and len(list(hari.glob("*.jpg"))) == 41, "belum di Drive: tidak ada yang dihapus"
        import os
        os.utime(video, (time.time() - 9000,) * 2)
        with Ganti((drive, "upload", lambda *a: (_ for _ in ()).throw(drive.DriveError("internet", "putus")))):
            try:
                vault.sync(stop)
            except drive.DriveError:
                pass
        assert lama.step() == "tunggu"
        vault.sync(stop)
        assert not video.exists() and any("hari-2026-12-01" in x for x in d.paths()), d.paths()
        cv2.imwrite(str(hari / "01-00-00.jpg"), g)
        assert not lama.safe(hari, lama._frames(hari)), "ada gambar yang belum masuk video"
        (hari / "01-00-00.jpg").unlink()
        assert lama.step() == "hapus" and not hari.exists()
        assert lama.step() == "selesai"
        # gambar rusak: video tidak lengkap, jadi dibiarkan
        hari.mkdir()
        for i in range(5):
            cv2.imwrite(str(hari / f"00-{i:02d}-00.jpg"), g)
        (hari / "00-03-00.jpg").write_bytes(b"bukan gambar")
        assert len(lama._frames(hari)) == 4
        (hari / "00-03-00.jpg").write_bytes(b"\xff\xd8" + b"x" * 200 + b"\xff\xd9")      # tampak utuh, isinya rusak
        assert lama.step() == "selesai" and len(list(hari.glob("*.jpg"))) == 5 and not video.exists()
    finally:
        shutil.rmtree(lama.BASE, ignore_errors=True)
        lama._failed.clear()
        drive.forget()


def uji_model_kedua_menunggu_memori():
    from v10.pusat import detect, models
    d = detect.Detector()
    d.model, d._slow = object(), .2
    mark = core.DATA / "models" / "yolo26s.sedang-dimuat"
    mark.parent.mkdir(parents=True, exist_ok=True)
    buka, ram = [], {"gb": .8}
    class Henti:
        n = 0
        def is_set(self): return self.n >= 1
        def wait(self, t): self.n += 1
    def coba(boot):
        with Ganti((models, "free_ram", lambda: ram["gb"]), (models, "get", lambda n: True), (aplikasi, "stop", Henti()), (aplikasi, "BOOT", boot), (d, "_open_second", lambda: buka.append(mark.is_file()))):
            d._load_second(d.model)
    coba(0)
    assert not buka and "0,8 GB" in d.second_why
    ram["gb"] = 3
    coba(time.time())
    assert not buka, "server yang baru menyala belum dibebani"
    coba(0)
    assert buka == [True] and not mark.exists()
    mark.touch()          # server mati di tengah pemuatan
    coba(0)
    assert len(buka) == 1 and "macet" in d.second_why
    mark.unlink()


def uji_wa_terputus():
    cfg.update({"telegram_token": "1:a", "telegram_chat": "4", "fonnte_token": "t", "wa_target": "628"})
    db.x("DELETE FROM outbox")
    coba, ev = [], threading.Event()
    def kirim(row):
        coba.append(row["id"])
        raise ValueError("request invalid on disconnected device")
    try:
        with Ganti((alerts, "_deliver", kirim)):
            for i in range(3):
                alerts.send(f"uji {i}", only="wa")
            threading.Thread(target=alerts.worker, args=("wa", ev), daemon=True).start()
            for _ in range(50):
                if not db.one("SELECT 1 FROM outbox WHERE channel='wa'"):
                    break
                time.sleep(.1)
            ev.set()
        pesan = db.q("SELECT text FROM outbox WHERE channel='telegram'")
        assert len(coba) == 1 and len(pesan) == 1 and "fonnte.com" in pesan[0]["text"], (coba, pesan)
    finally:
        ev.set()
        db.x("DELETE FROM outbox")
        cfg.update({"telegram_token": "", "telegram_chat": "", "fonnte_token": "", "wa_target": ""})
        for k in ("wa_putus", "err_wa", "ingat_wa"):
            db.set_meta(k, "")


def uji_folder_terbesar():
    import tempfile
    from v10.pusat import diagnosa
    with tempfile.TemporaryDirectory() as td:
        r = pathlib.Path(td)
        for p, mb in (("Users/win10/Videos/a.mp4", 900), ("Users/win10/AppData/Local/Permainan/b.bin", 700), ("hiberfil.sys", 500), ("Kecil/c", 1)):
            (r / p).parent.mkdir(parents=True, exist_ok=True)
            with (r / p).open("wb") as f:
                f.truncate(mb * 1_000_000)
        (r / "Putar").symlink_to(r)
        (r / "Windows/Installer").mkdir(parents=True)
        with (r / "Windows/Installer/x.msi").open("wb") as f:
            f.truncate(800_000_000)
        d = diagnosa.big(r)
        assert d["done"] and [(n, b // 1_000_000) for n, b in d["rows"]] == [("Videos", 900), ("Windows/Installer", 800), ("AppData/Local/Permainan", 700), ("hiberfil.sys", 500)], d
        assert [n for n, _ in d["tops"]][:3] == ["Users", "Windows", "hiberfil.sys"]
        s = diagnosa.big_text(d)
        assert "Users: 1,6 GB" in s and "Windows/Installer: 0,8 GB" in s and s.count("hiberfil") == 1, s
        with Ganti((diagnosa, "HOME", r / "Users/win10/Videos/cctv (2)/cctv")):
            diagnosa.HOME.mkdir(parents=True)
            with (diagnosa.HOME / "data.bin").open("wb") as f:
                f.truncate(5_000_000_000)
            assert diagnosa.big(r)["rows"][0] == ["Videos/a.mp4", 900_000_000], "data CCTV tidak dihitung dua kali"
        habis = diagnosa.big(r, 0)
        assert not habis["done"] and "belum semua" in diagnosa.big_text(habis)
        got, selesai = [], threading.Event()
        with Ganti((diagnosa, "big", lambda: (selesai.wait(5), d)[1])):
            assert diagnosa.scan(got.append) and not diagnosa.scan(got.append)
            selesai.set()
            for _ in range(50):
                if not diagnosa._scanning.locked():
                    break
                time.sleep(.05)
        assert got == [s] and diagnosa.last_scan()["rows"][0][0] == "Videos", got
        diagnosa.SCAN.unlink()


def uji_sehat_saat_catatan_sibuk():
    from fastapi.testclient import TestClient
    from v10.pusat import server
    c = TestClient(server.build_console(), base_url=f"http://127.0.0.1:{server.console_port()}", client=("127.0.0.1", 5))
    lepas, pegang = threading.Event(), threading.Event()
    def kunci():
        with db._lock:
            pegang.set()
            lepas.wait(10)
    threading.Thread(target=kunci, daemon=True).start()
    pegang.wait(2)
    t = time.time()
    try:
        assert c.get("/healthz").json()["ok"] and time.time() - t < 2
    finally:
        lepas.set()


if __name__ == "__main__":
    pilih, gagal = sys.argv[1:], 0
    for nama, f in list(globals().items()):
        if nama.startswith("uji_") and callable(f) and (not pilih or nama[4:] in pilih):
            try:
                f()
                print("  OK  ", nama[4:], flush=True)
            except Exception:
                gagal += 1
                import traceback
                print("  GAGAL", nama[4:], flush=True)
                traceback.print_exc()
    print("SEMUA LOLOS" if not gagal else f"{gagal} GAGAL")
    sys.stdout.flush()
    import os
    os._exit(bool(gagal))
