"""Uji versi 32: cari dengan kalimat, alasan peringatan, kabar pagi, peta ramai, Discord, dan laporan.
Jalankan: python -m v10.tests.test_tahap3. Tidak butuh internet."""
import json
import sys
import time
import types

from v10.tests.test_pusat import H, app, cfg, db, login
from v10.pusat import ai, alasan, alerts, camera, cari, catat, core, kalimat, pagi, ramai, report, store, vault

import numpy as np  # noqa: E402

SABTU = time.mktime((2027, 1, 2, 6, 30, 0, 0, 0, -1))


def _event(jam_lalu=0.0, kind="orang", label="Orang", level="normal", reasons=(), at=0, **kw):
    eid = db.add_event(kind, label, level, list(reasons), start=at or time.time() - jam_lalu * 3600)
    if kw:
        db.set_event(eid, **kw)
    return eid


def uji_kalimat_waktu():
    def jendela(q):
        p = kalimat.parse(q, SABTU)
        f = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t))
        return f"{f(p['start'])} {f(p['end'])}"
    for q, mau in {"motor merah kemarin sore": "01/01 15:00 01/01 18:30", "siapa yang datang semalam?": "01/01 18:00 02/01 06:00", "3 hari lalu jam 14 sampai 16": "30/12 14:00 30/12 16:00",
                   "hari senin malam": "28/12 18:00 29/12 04:00", "orang tidak dikenal minggu lalu": "21/12 00:00 28/12 00:00", "tanggal 31 desember jam 8 malam": "31/12 20:00 31/12 21:00",
                   "kucing hari minggu": "27/12 00:00 28/12 00:00", "jam 1 sampai 3 dini hari kemarin": "01/01 01:00 01/01 03:00", "1/1/2027 siang": "01/01 11:00 01/01 15:00", "pagi ini": "02/01 05:00 02/01 11:00",
                   "bulan lalu": "01/12 00:00 01/01 00:00", "jam 22 sampai 2 kemarin": "01/01 22:00 02/01 02:00"}.items():
        assert jendela(q) == mau, (q, jendela(q))
    p = kalimat.parse("orang asing setelah jam 20", SABTU)
    assert p["hours"] == [20, 24] and p["stranger"] and p["kind"] == "orang" and not p["start"]
    assert kalimat.parse("plat B 1234 XY", SABTU)["plate"] == "B1234XY" and kalimat.parse("b1234xy kemarin", SABTU)["plate"] == "B1234XY"
    t = lambda h: time.mktime((2027, 1, 1, h, 0, 0, 0, 0, -1))
    assert kalimat.matches_hour(t(23), [18, 28]) and kalimat.matches_hour(t(2), [18, 28]) and not kalimat.matches_hour(t(12), [18, 28])
    for aneh in ("", "?!", "jam 99", "tanggal 45", "tanggal 31 februari", "0 hari lalu", "((((", "jam jam jam", "a" * 160):
        kalimat.parse(aneh, SABTU)


def uji_cari_kalimat():
    db.x("DELETE FROM events")
    kini = time.time()
    a = _event(at=kini - 1800, kind="kendaraan", label="Motor", profile={"activity": "", "color": "merah"}, plate="B 1234 XY")
    b = _event(at=kini - 3000, kind="kendaraan", label="Mobil", profile={"color": "merah"})
    c = _event(at=kini - 2400, label="Orang, Motor", profile={"activity": "berdiri", "top": "merah", "score": 10})
    d = _event(at=kini - 9 * 86400, kind="kendaraan", label="Motor", profile={"color": "merah"})
    e = _event(at=kini - 600, level="bahaya", reasons=["orang jatuh"], who="Budi")
    f = _event(at=kini - 500, level="waspada", reasons=["jam rawan"])
    g = lambda q, **k: [x["id"] for x in cari.find(q, **k)[0]]
    assert g("motor merah 2 jam terakhir") == [a] and g("motor merah") == [a, d] and g("mobil merah") == [b] and g("plat b1234xy") == [a]
    assert set(g("orang tidak dikenal")) == {c, f} and g("kejadian bahaya") == [e] and set(g("kejadian penting")) == {e, f} and g("Budi jatuh") == [e]
    assert g("") == [] and g("yang") == [] and g("motor ungu") == []
    assert "motor" in cari.find("motor merah 2 jam terakhir")[1] and "2 jam terakhir" in cari.find("motor merah 2 jam terakhir")[1]
    asli, tanya = (ai.ready, ai.ask), []
    try:
        ai.ready, ai.ask = lambda: True, lambda p, *x, **k: tanya.append(p) or 'Ini: {"waktu":"2 jam terakhir","kata":"motor"}'
        assert set(g("ada roda dua nggak barusan", smart=True)) == {a, c} and "Budi" not in tanya[0] and len(tanya) == 1, "AI hanya menerima kalimatnya"
        assert g("motor merah", smart=True) == [a, d] and len(tanya) == 1, "AI tidak ditanya bila aturan biasa sudah cukup"
        for rusak in ("", "maaf", "{rusak", '{"waktu":5,"kata":null}', '["x"]'):
            ai.ask = lambda *x, rusak=rusak, **k: rusak
            assert g("roda dua ungu", smart=True) == []
    finally:
        ai.ready, ai.ask = asli
    login(app)
    r = app.get("/api/search", params={"q": "motor merah 2 jam terakhir"}).json()
    assert [x["id"] for x in r["items"]] == [a] and "motor" in r["meant"]


def uji_alasan():
    e = db.event(_event(level="waspada", reasons=["jam rawan", "terbuka 12 menit"], sure=87, twice=1, profile={"activity": "berdiri", "top": "merah", "score": 50}))
    x = e["explain"]
    assert x["sure"] == "Sangat yakin, 87%, sudah diperiksa dua kali" and "jam rawan" in x["why"][0] and x["why"][1] == "Terbuka 12 menit" and "baju merah" in x["seen"]
    assert alasan.certainty({"sure": 0}) == "" and alasan.explain({"label": "Paket ditaruh"})["seen"] == "Paket ditaruh terlihat"
    from v10.pusat import detect
    ev = {**e, "owner": ""}
    teks = detect.Detector.caption(None, ev)
    assert "Sangat yakin" in teks and "Kenapa penting:\n• " in teks and "50/100" in teks, teks
    from v10.pusat.profile import POINTS
    assert not [r for r in POINTS if r not in alasan.WHY], "setiap alasan punya penjelasan"


def uji_database_lama():
    """Database dari versi sebelumnya mendapat kolom baru tanpa kehilangan isi."""
    import sqlite3
    p = core.DATA / "lama-uji.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE events(id TEXT PRIMARY KEY, start REAL NOT NULL, end REAL, kind TEXT NOT NULL, label TEXT NOT NULL, level TEXT NOT NULL DEFAULT 'normal', reasons TEXT NOT NULL DEFAULT '[]', who TEXT NOT NULL DEFAULT '', plate TEXT NOT NULL DEFAULT '', photo TEXT NOT NULL DEFAULT '', clip TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', starred INTEGER NOT NULL DEFAULT 0, profile TEXT NOT NULL DEFAULT '')")
    con.execute("INSERT INTO events(id,start,kind,label) VALUES('x',1,'orang','Orang')")
    con.commit()
    con.close()
    s = store.Store(p)
    assert s.event("x")["sure"] == 0 and s.event("x")["explain"]["why"] == []
    s.set_event("x", sure=70, twice=1)
    assert s.event("x")["sure"] == 70


def uji_peta_ramai():
    db.x("DELETE FROM heat")
    t = types.SimpleNamespace(box=(.7, .4, .8, .9), kind="orang", cells=set())
    for _ in range(50):
        ramai.mark(t, time.time())
    for x in (.1, .2, .3):
        t.box = (x, .4, x + .1, .9)
        ramai.mark(t, time.time())
    diam = types.SimpleNamespace(box=(.7, .4, .8, .9), kind="kendaraan", cells=set())
    ramai.mark(diam, time.time())
    g = ramai.cells(time.time() - 86400, time.time())
    assert sum(g) == 5 and max(g) == 2, "orang yang diam di satu tempat hanya dihitung sekali"
    assert sum(ramai.cells(time.time() - 86400, time.time(), kind="orang")) == 4 and ramai.place([0] * (ramai.W * ramai.H)) == ""
    h = time.localtime().tm_hour
    assert sum(ramai.cells(time.time(), time.time(), h, h + 1)) == 5 and sum(ramai.cells(time.time(), time.time(), (h + 1) % 24, h)) == 0
    pinggir = types.SimpleNamespace(box=(-.2, -.1, 1.9, 1.5), kind="orang", cells=set())
    ramai.mark(pinggir, time.time())
    assert ramai.picture(g, np.full((360, 640, 3), 90, np.uint8)).shape == (720, 1280, 3) and ramai.jpeg(7)[:2] == b"\xff\xd8" and "Paling sering" in ramai.text(7)
    login(app)
    d = app.get("/api/heat?days=7").json()
    assert d["total"] == 6 and len(d["hours"]) == 24 and len(d["days"]) == 7
    assert app.get("/api/heat.jpg?days=7&start=18&end=5").headers["content-type"] == "image/jpeg"
    assert app.get("/api/heat?days=99999&start=-5&end=900").status_code == 200
    db.x("INSERT INTO heat VALUES('2020-01-01',1,'orang',1,1)")
    ramai.tidy()
    assert not db.one("SELECT 1 FROM heat WHERE day='2020-01-01'")


def uji_kabar_pagi():
    db.x("DELETE FROM events")
    t = time.localtime()
    pagi6 = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 6, 0, 0, 0, 0, -1))
    _event(at=pagi6 - 4 * 3600, level="waspada", reasons=["jam rawan"])
    _event(at=pagi6 - 5 * 3600)
    _event(at=pagi6 - 15 * 3600, label="Orang", who="Kemarin siang")
    teks = pagi.text(pagi6)
    assert teks.startswith("☀️ Selamat pagi") and "orang 2" in teks and "02.00 Orang: jam rawan" in teks and "Kemarin siang" not in teks and "Drive" in teks and "Kamera" in teks, teks
    db.x("DELETE FROM events")
    assert "tidak ada yang lewat" in pagi.text(pagi6)
    kirim, asli = [], alerts.send
    try:
        alerts.send = lambda *a, **k: kirim.append((a, k))
        cfg.update({"morning_brief": True})
        report.send_daily()
        assert kirim[0][0][0].startswith("☀️") and str(kirim[0][0][1]).endswith(".pdf") and len(kirim) == 1, "satu pesan saja"
    finally:
        alerts.send = asli


def uji_discord():
    dulu, asli = cfg.discord_webhook, alerts.http
    kirim = []
    try:
        cfg.update({"discord_webhook": "https://discord.test/hook"})
        alerts.http = lambda url, body=None, headers=None, timeout=25: kirim.append((url, body)) or b"{}"
        foto = core.MEDIA / "uji-d.jpg"
        foto.parent.mkdir(parents=True, exist_ok=True)
        foto.write_bytes(b"\xff\xd8foto")
        e = db.event(_event(level="bahaya", reasons=["masuk zona bahaya"], sure=91, plate="B 1 X", profile={"activity": "berdiri", "score": 80, "others": [{"top": "biru", "who": "Budi"}]}))
        db.x("DELETE FROM outbox")
        alerts.send("teks @everyone", foto, "photo", "bahaya", card=catat.card(e))
        row = db.one("SELECT * FROM outbox WHERE channel='discord'")
        alerts._deliver(row)
        raw = kirim[0][1]
        pesan = json.loads(raw.split(b'name="payload_json"\r\n\r\n')[1].split(b"\r\n--")[0])
        m = pesan["embeds"][0]
        assert m["color"] == alerts.COLORS["bahaya"] and m["image"]["url"] == "attachment://uji-d.jpg" and b'filename="uji-d.jpg"' in raw and pesan["allowed_mentions"] == {"parse": []}
        nama = {f["name"]: f["value"] for f in m["fields"]}
        assert nama["Skor ancaman"] == "80/100" and "zona bahaya" in nama["Kenapa penting"] and nama["Orang 2 (Budi)"] == "Baju biru" and nama["Plat"] == "B 1 X", nama
        alerts._deliver({**row, "text": "Judul\nisi <b>", "kind": "", "file": "", "extra": json.dumps({"buttons": [], "level": "normal"})})
        assert kirim[1][1]["embeds"][0]["title"] == "Judul" and kirim[1][1]["embeds"][0]["description"] == "isi <b>"
        alerts._deliver({**row, "text": "lama", "kind": "", "file": "", "extra": '{"buttons": []}'})   # pesan antrean dari versi sebelumnya
        assert kirim[2][1]["embeds"][0]["title"] == "lama"
    finally:
        alerts.http = asli
        cfg.update({"discord_webhook": dulu})
        db.x("DELETE FROM outbox")


def uji_judul_tebal():
    assert alerts.rich("⚠️ A <x> & B\nisi <i>") == "<b>⚠️ A &lt;x&gt; &amp; B</b>\nisi &lt;i&gt;" and alerts.rich("satu") == "<b>satu</b>" and alerts.rich("") == ""


def uji_laporan_baru():
    db.x("DELETE FROM events")
    kini = time.time()
    for h in (2, 3, 30, 31, 32, 60):
        _event(h, level="waspada" if h % 2 else "normal")
    from PIL import Image  # noqa: F401
    assert report.versus(5, 2, True) == ("naik 3 dari 2", 1) and report.versus(1, 2, False)[1] == 0
    for awal, jenis in ((report._day(kini), ""), (report._day(kini - 6 * 86400), "mingguan"), (report._day(kini - 29 * 86400), "bulanan")):
        pdf, teks = report.build(awal, kini, jenis)
        assert pdf.read_bytes()[:4] == b"%PDF" and teks, jenis
    assert report._font(30, 700).getlength("Laporan") != report._font(30, 300).getlength("Laporan"), "huruf laporan ikut terpasang"


def uji_bot_baru():
    import v10.pusat.bot as b
    kirim, asli = [], b.tg
    b.tg = lambda m, **k: kirim.append((m, k)) or {"result": {"message_id": 5}}
    cfg.update({"telegram_token": "1:uji", "telegram_chat": "42"})
    _event(.1, kind="kendaraan", label="Motor", profile={"color": "merah"})
    try:
        def kata(data="", teks=""):
            kirim.clear()
            src = {"message": {"message_id": 7, "chat": {"id": 42}}}
            b.bot.handle({"callback_query": {"id": "1", "data": data, "from": {"first_name": "F"}, **src}} if data else {"message": {"message_id": 1, "chat": {"id": 42}, "from": {"first_name": "F"}, "date": time.time(), "text": teks}})
            return " ".join(str(k.get("text") or k.get("caption") or "") for m, k in kirim if m != "answerCallbackQuery")
        assert "seperti bicara biasa" in kata("seek:") and "warna merah" in kata(teks="motor merah 2 jam terakhir").lower()
        assert "Motor" in kata(teks="/cari motor merah") and "Tidak ada yang cocok" in kata(teks="/cari gajah")
        assert "Selamat" in kata("brief") and "Peta ramai 30 hari" in kata(teks="/peta 30") and "Peta ramai 7 hari" in kata("heat")
        for g in b.GROUPS:
            for baris in b.group_keys(g):
                for _, d in baris:
                    assert d.startswith(("app:", "http")) or d.partition(":")[0] in b.GROUP_OF or d.partition(":")[0] in ("go", "menu"), d
    finally:
        b.tg = asli
        cfg.update({"telegram_token": "", "telegram_chat": ""})


def uji_beranda():
    login(app)
    d = app.get("/api/today").json()
    assert len(d["hours"]) == 24 and len(d["hot"]) == 24 and d["start"] <= time.time() and "sistem" not in d["counts"]
    r = app.get("/api/recordings").json()
    assert all("photo" in e for e in r["events"])
    for f, jenis in (("huruf.ttf", "font"), ("judul.ttf", "font"), ("app.js", "javascript"), ("style.css", "css")):
        h = app.get("/" + f)
        assert h.status_code == 200 and jenis in h.headers["content-type"], h.headers
    for p in ("heat", "today", "heat.jpg", "search?q=a"):
        import fastapi.testclient as tc
        assert tc.TestClient(app.app).get("/api/" + p).status_code == 401, p


if __name__ == "__main__":
    gagal, mau = 0, sys.argv[1:]
    for name, f in [(n, f) for n, f in globals().items() if n.startswith("uji_") and (not mau or n[4:] in mau)]:
        try:
            f()
            print("  OK  ", name[4:])
        except Exception as e:
            gagal += 1
            import traceback
            print("  GAGAL", name[4:], type(e).__name__, str(e)[:500], [x.lineno for x in traceback.extract_tb(e.__traceback__)][-3:])
    print("SEMUA LOLOS" if not gagal else f"{gagal} GAGAL")
    sys.exit(bool(gagal))
