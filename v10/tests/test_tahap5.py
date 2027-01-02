"""Uji versi 34: laporan semua aktivitas ke Telegram dan pintu khusus aplikasi Android.
Jalankan: python -m v10.tests.test_tahap5. Tidak butuh internet."""
import hashlib
import hmac
import io
import json
import re
import sys
import threading
import time

from fastapi.testclient import TestClient

from v10.tests.test_pusat import H, app, cfg, console, db, login
from v10.tests.test_tahap4 import Ganti
from v10.pusat import aktivitas, alerts, auth, bot as b, camera, hp, server
from v10.pusat.siren import siren

HP = "Mozilla/5.0 (Linux; Android 14; 2201117TG Build/UKQ1; wv) AppleWebKit/537.36 Chrome/140 CCTVSatpamApp/1.0 (Xiaomi 2201117TG)"
cfg.update({"telegram_token": "123456789:" + "a" * 35, "telegram_chat": "77,88"})


def kosongkan():
    aktivitas.drain()
    db.x("DELETE FROM activity")
    db.x("DELETE FROM outbox")
    aktivitas._seen.clear()
    aktivitas._guess.clear()


def catatan() -> list[dict]:
    aktivitas.drain()
    return db.q("SELECT * FROM activity ORDER BY id")


def satu() -> dict:
    r = catatan()
    assert len(r) == 1, r
    db.x("DELETE FROM activity")
    return r[0]


def uji_semua_alamat_terlapor():
    """Alamat baru yang mengubah sesuatu tidak bisa lolos dari laporan tanpa sengaja."""
    diam = {"/api/activity", "/api/auth/refresh"}
    n = 0
    for a in (server.build(), server.build_console()):
        for r in a.routes:
            for m in (getattr(r, "methods", None) or set()) - {"GET", "HEAD", "OPTIONS"}:
                p = re.sub(r"\{\w+(:path)?\}", "1", r.path)
                got = aktivitas.rule_for(m, p, {})
                assert bool(got) != (p in diam), (m, p)
                assert not got or got[0] and not got[0].startswith(m), f"belum ada kalimatnya: {m} {p}"
                n += 1
    assert n > 50
    assert aktivitas.rule_for("POST", "/api/alamat-baru", {})[0] == "POST /api/alamat-baru", "yang belum dikenal tetap dilaporkan"
    for p in ("state", "events", "today", "me", "live/boxes", "app/feed", "app/hello", "faces/1.jpg", "media/x/photo"):
        assert aktivitas.rule_for("GET", "/api/" + p, {}) is None, p


def uji_masukan_dan_hasil():
    login(app)
    kosongkan()
    app.post("/api/mode", json={"mode": "siaga"}, headers={**H, "user-agent": HP})
    r = satu()
    assert (r["who"], r["via"], r["title"], r["given"], r["got"]) == ("admin", "aplikasi Android, Xiaomi 2201117TG", "Ganti mode", "siaga", "mode sekarang siaga"), r
    app.post("/api/mode", json={"mode": "ngawur"}, headers=H)
    assert satu()["got"].startswith("gagal")
    app.post("/api/mode", json={"mode": "normal"}, headers=H)
    satu()
    app.post("/api/settings", json={"loiter_seconds": 33, "crowd": cfg.crowd, "fonnte_token": "RAHASIA-FONNTE"}, headers=H)
    r = satu()
    assert "20 → 33" in r["given"] and "Ramai" not in r["given"] and "RAHASIA" not in str(r) and "Token Fonnte (WhatsApp): diganti (disembunyikan)" in r["given"], r
    app.post("/api/settings", json={"confidence": 9}, headers=H)
    assert "gagal" in satu()["got"]
    app.post("/api/settings", json={"loiter_seconds": 20, "fonnte_token": ""}, headers=H)
    kosongkan()
    eid = db.add_event("orang", "Orang", "waspada")
    app.delete(f"/api/events/{eid}", headers=H)
    assert satu()["given"].startswith("Orang, "), "nama yang dihapus harus tetap disebut"
    app.get("/api/search?q=motor merah", headers=H)
    app.get("/api/search?q=motor merah&before=5", headers=H)
    r = satu()
    assert r["given"] == "motor merah" and "kejadian ditemukan" in r["got"]
    app.get("/api/recordings?day=2027-01-01")
    assert "0 rekaman" in satu()["got"]


def uji_rahasia_tidak_ikut():
    kosongkan()
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    login(c, pw="tebakan-rahasia")
    login(c)
    c.post("/api/users", json={"name": "tamu", "password": "sandi-tamu-9", "role": "penonton"}, headers=H)
    c.post("/api/users/tamu/2fa", json={}, headers=H)
    c.post("/api/invite", json={"role": "penonton"}, headers=H)
    kode = auth.new_code("penonton")
    TestClient(server.build(), base_url="http://127.0.0.1:18000").post("/api/pair", json={"code": kode}, headers=H)
    c.post("/api/auth/login", json={"email": "admin", "password": "uji-coba-123"})
    c.post("/api/logout", headers=H)
    rows = catatan()
    semua = json.dumps(rows, ensure_ascii=False)
    for x in ("tebakan-rahasia", "uji-coba-123", "sandi-tamu-9", kode, "#kode=", "otpauth", "<svg", *c.cookies.values()):
        assert x not in semua, x
    t = [r["title"] for r in rows]
    assert t == ["Masuk dengan password"] * 2 + ["Simpan akun", "Verifikasi dua langkah", "Hubungkan HP lain", "Masuk dengan kode sekali pakai", "Masuk dengan password", "Keluar dari aplikasi"], t
    assert "salah" in rows[0]["got"] and "127.0.0.1" not in rows[0]["who"] and "alamat" in rows[0]["via"]
    assert "gagal" in rows[0]["got"] and rows[1]["got"] == "masuk sebagai admin" and rows[7]["who"] == "admin"


def uji_orang_luar_tidak_membanjiri():
    kosongkan()
    c = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    c.post("/api/siren", json={"on": True}, headers=H)
    c.get("/api/search?q=x")
    c.post("/api/activity", json={"what": "halaman", "value": "x"}, headers=H)
    assert not catatan(), "tanpa sesi tidak ada yang terjadi"
    for _ in range(aktivitas.GUESSES + 15):
        login(c, pw="salah")
    assert len(catatan()) == aktivitas.GUESSES
    auth._fails.clear()
    kosongkan()


def uji_file_dan_suara():
    login(app)
    kosongkan()
    gambar = b"\xff\xd8" + b"x" * 500
    orang = {"at": 1, "items": [{"label": "Orang", "text": "baju merah", "kind": "orang", "score": 10}]}
    with Ganti((server.detector, "analyze", lambda: {**orang, "photo": gambar}), (camera, "to_wav", lambda raw: raw), (camera, "publish_sound", lambda w: "x"), (camera.hub, "play", lambda u: (True, "Suara diputar"))):
        app.post("/api/analyze", headers=H)
        app.post("/api/talk", content=b"\x00\x00\x00\x18ftypmp42" + b"s" * 900, headers=H)
    a, s = catatan()
    import pathlib
    assert a["got"] == "• Orang baju merah" and a["kind"] == "photo" and pathlib.Path(a["file"]).read_bytes() == gambar
    assert s["kind"] == "document" and s["file"].endswith("suara.m4a") and s["got"] == "Suara diputar"
    aktivitas.send_waiting()
    out = db.q("SELECT * FROM outbox")
    assert {o["channel"] for o in out} == {"telegram"} and [o["kind"] for o in out] == ["photo", "document"], "hanya ke Telegram"


def uji_siaran_dilaporkan_saat_mulai():
    login(app)
    kosongkan()

    class Aliran:
        n = 0

        def read1(self, _):
            self.n += 1
            if self.n == 2:
                aktivitas.drain()
                Aliran.awal = db.q("SELECT * FROM activity")
            return b"x" * 10 if self.n < 4 else b""

        def close(self):
            pass
    with Ganti((camera.hub, "mp4", lambda audio: Aliran())):
        for _ in range(3):
            assert app.get("/api/live.mp4").content == b"x" * 30
            Aliran.n = 0
    assert Aliran.awal and Aliran.awal[0]["title"] == "Menonton siaran langsung"
    assert len(catatan()) == 1, "pemutar yang menyambung ulang tidak dilaporkan berkali-kali"


def uji_digabung_dan_diulang():
    kosongkan()
    for arah in ("kiri", "kiri", "kiri", "kanan"):
        aktivitas.add("admin", "browser", "Gerakkan kamera", arah, "berhasil")
    aktivitas.add("ibu", "browser", "Membuka halaman", "Kejadian")
    aktivitas.add("ibu", "browser", "Panjang", "", "z" * 1600)
    aktivitas.add("ibu", "browser", "Panjang", "", "y" * 1600)
    aktivitas.add("ibu", "browser", "Panjang", "", "x" * 1600)
    aktivitas.drain()
    with Ganti((cfg.__class__, "quiet_start", "00:00"), (cfg.__class__, "quiet_end", "23:59")):
        aktivitas.send_waiting()
    t = [o["text"] for o in db.q("SELECT text FROM outbox ORDER BY id")]
    assert "Gerakkan kamera (3 kali)" in t[0] and "Masukan: kanan" in t[0] and t[0].startswith("🧾 admin · browser"), t[0]
    assert t[1].startswith("🧾 ibu") and len(t) == 3 and max(map(len, t)) < 4000
    assert not db.q("SELECT * FROM activity")


def uji_pengirim_berjalan_sendiri():
    kosongkan()
    stop = threading.Event()
    th = threading.Thread(target=aktivitas.loop, args=(stop,))
    th.start()
    try:
        aktivitas.add("admin", "browser", "Membuka halaman", "Beranda")
        t = time.time()
        while not db.q("SELECT 1 FROM outbox") and time.time() - t < 9:
            time.sleep(.2)
        assert 2 < time.time() - t < 8 and "Beranda" in db.one("SELECT text FROM outbox")["text"]
        aktivitas.add("admin", "browser", "Mulai ulang", "aplikasi CCTV")
    finally:
        stop.set()
        th.join(5)
    assert not th.is_alive() and aktivitas._inbox.empty(), "yang terakhir disimpan dulu sebelum berhenti"


def uji_bukti_laptop():
    login(app)
    tok = app.cookies[server.COOKIE]
    h = hashlib.sha256(tok.encode()).hexdigest()
    luar = TestClient(server.build(), base_url="http://127.0.0.1:18000")
    n = "ab" * 16
    d = luar.get(f"/api/app/hello?id={h[:16]}&n={n}").json()
    assert d["app"] == "cctv-satpam" and d["proof"] == hmac.new(h.encode(), n.encode(), hashlib.sha256).hexdigest()
    assert luar.get(f"/api/app/hello?id={'0' * 16}&n={n}").json()["proof"] == ""
    assert luar.get(f"/api/app/hello?id={h[:16]}&n=pendek").json()["proof"] == "" and luar.get("/api/app/hello").json()["proof"] == ""
    assert luar.get("/api/app/info").status_code == luar.get("/api/app/feed").status_code == 401


def uji_alarm_hp():
    login(app)
    db.x("DELETE FROM events")
    t0 = time.time() - 5
    db.add_event("orang", "Orang biasa")
    a = db.add_event("orang", "Orang", "waspada")
    d = app.get(f"/api/app/feed?since={t0}").json()
    assert [e["id"] for e in d["items"]] == [a] and not d["siren"] and d["mode"] == cfg.mode
    kunci = d["items"][0]["key"]
    assert not app.get(f"/api/app/feed?since={t0}&seen={kunci}").json()["items"]
    db.set_event(a, level="bahaya")
    assert app.get(f"/api/app/feed?since={t0}&seen={kunci}").json()["items"][0]["level"] == "bahaya", "naik jadi bahaya harus dikabarkan lagi"
    db.add_event("orang", "Lama", "bahaya", start=time.time() - 7200)
    assert len(app.get("/api/app/feed?since=1").json()["items"]) == 1, "kejadian lama tidak membunyikan alarm"
    kunci = app.get("/api/app/feed?since=1").json()["items"][0]["key"]
    threading.Timer(1, lambda: db.add_event("orang", "Baru", "bahaya")).start()
    t = time.time()
    d = app.get(f"/api/app/feed?since={t0}&seen={kunci}&wait=20").json()
    assert d["items"][0]["title"] == "Baru" and time.time() - t < 5, "harus langsung, tidak menunggu sampai habis"
    semua = ",".join(e["key"] for e in app.get(f"/api/app/feed?since={t0}").json()["items"])
    with Ganti((siren, "active", True)):
        t = time.time()
        assert app.get(f"/api/app/feed?since={t0}&seen={semua}&wait=20").json()["siren"] and time.time() - t < 3


def uji_laporan_dari_hp():
    login(app)
    kosongkan()
    now = time.time()
    r = app.post("/api/activity", json={"items": [{"what": "aplikasi", "value": "dibuka", "at": now}, {"what": "kunci", "value": "buka kunci", "result": "berhasil", "at": now - 900}, {"what": "ngawur", "value": "x"}, {"what": ["x"]}, 7,
                                                  {"what": "halaman", "value": "y" * 999, "at": now + 9999}]}, headers={**H, "user-agent": HP})
    assert r.json()["n"] == 3
    rows = catatan()
    assert [x["title"].split(" (")[0] for x in rows] == ["Aplikasi Android", "Kunci aplikasi", "Membuka halaman"] and len(rows) == 3, "pintu laporannya sendiri tidak ikut dilaporkan"
    assert "dikirim setelah tersambung" in rows[1]["title"] and abs(rows[1]["at"] - now + 900) < 1 and len(rows[2]["given"]) == 200 and rows[2]["at"] <= time.time()


def uji_bot_chat_lain():
    kirim = []
    with Ganti((alerts, "http", lambda url, *a, **k: kirim.append(url) or b'{"ok":true,"result":{"message_id":5}}')):
        kosongkan()
        pesan = lambda chat, t: {"message": {"chat": {"id": chat}, "from": {"first_name": "Ibu"}, "text": t}}
        b.bot.handle(pesan(77, "/kontak"))
        assert not catatan(), "chat utama sudah melihatnya langsung"
        b.bot.handle(pesan(88, "/link"))
        r = satu()
        assert r["who"] == "Ibu" and r["given"] == "/link" and r["got"] and not re.search(r"#kode=[\w-]{6}", r["got"]), r
        b.bot.handle(pesan(88, "/ezviz set akun sandi-ezviz"))
        assert "sandi-ezviz" not in str(satu())
        b.bot.told.clear()
        b.bot.handle(pesan(99, "/sirine"))
        assert satu()["got"] == "ditolak"
        b.bot.handle(pesan(77, "/aplikasi"))
        assert any("sendDocument" in u for u in kirim), "file pemasang harus terkirim"
        kirim.clear()
        db.set_meta("apk_terkirim", "")
        hp.offer_apk()
        hp.offer_apk()
        assert len(kirim) == 1, "sekali saja tiap versi"


def uji_layar_laptop():
    kosongkan()
    kunci = re.search(r"[\w-]{32}", console.get("/").text)[0]
    console.post("/api/qr")
    assert not catatan()
    assert console.post("/api/do/siren-off", headers={"x-kunci": kunci}).status_code == 200
    r = satu()
    assert r["who"] == "orang di depan laptop" and r["given"] == "matikan sirine"


def uji_apk():
    import zipfile
    r = TestClient(server.build(), base_url="http://127.0.0.1:18000").get("/aplikasi.apk")
    assert r.status_code == 200 and "android.package-archive" in r.headers["content-type"]
    n = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "classes.dex" in n and "AndroidManifest.xml" in n
    versi = json.loads((server.WEB.parents[1] / "android" / "versi.json").read_text())
    assert hp.apk() == versi, "APK harus dirakit ulang setiap versinya naik"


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
