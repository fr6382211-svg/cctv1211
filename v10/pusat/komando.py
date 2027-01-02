"""Pusat komando rumah: penanganan kejadian dari peringatan sampai selesai, giliran jaga, kesehatan sistem, dan angka kinerja.

Pendeteksi hanya memberi dugaan. Kejadian yang perlu perhatian menjadi satu berkas penanganan yang diperiksa orang:
baru -> ditangani -> selesai, atau baru -> palsu. Setiap langkah dicatat beserta waktu dan pelakunya."""
from __future__ import annotations

import hashlib
import json
import re
import socket
import threading
import time

from . import alerts, hidup, ketelitian
from .core import WINDOWS, cfg, log
from .record import media_path
from .store import db

URGENCY = ("Informasi", "Rendah", "Sedang", "Tinggi", "Kritis")
STATUS = {"baru": "Belum diperiksa", "ditangani": "Sedang ditangani", "selesai": "Selesai", "palsu": "Alarm palsu", "lewat": "Tidak diperiksa", "pulih": "Pulih sendiri"}
OPEN = ("baru", "ditangani")
TYPES = {
    "darurat": ("Keadaan darurat", ("Pastikan semua orang di rumah aman", "Hubungi 112 atau kontak darurat", "Lihat siaran langsung", "Kunci bukti", "Matikan sirine setelah aman")),
    "kriminal": ("Dugaan gangguan keamanan", ("Lihat siaran langsung dan klip", "Jangan mendatangi sendirian", "Hubungi Pak RT, satpam, atau polisi 110 bila benar", "Nyalakan lampu atau sirine bila perlu", "Kunci bukti untuk laporan")),
    "api": ("Indikasi api", ("Lihat siaran langsung untuk memastikan", "Keluarkan semua orang dari rumah", "Hubungi pemadam 113 atau 112", "Matikan listrik dan gas hanya bila aman")),
    "pertolongan": ("Orang butuh pertolongan", ("Lihat siaran langsung", "Panggil orang itu lewat speaker kamera", "Datangi atau minta orang terdekat datang", "Hubungi ambulans 119 bila tidak merespons")),
    "lalu lintas": ("Kendaraan", ("Lihat foto dan plat", "Hubungi pemilik kendaraan", "Catat bila berulang")),
    "barang": ("Barang tertinggal", ("Lihat foto dan siapa yang meninggalkan", "Jangan disentuh bila mencurigakan", "Kembalikan atau simpan")),
    "bencana": ("Cuaca dan bencana", ("Baca keterangan resmi BMKG", "Amankan barang dan jalur keluar", "Pastikan keluarga aman")),
    "listrik": ("Listrik", ("Periksa meteran dan token listrik", "Pastikan charger laptop server terpasang")),
    "jaringan": ("Internet", ("Periksa lampu router", "Nyalakan ulang router", "Hubungi penyedia internet bila lama")),
    "perangkat": ("Kamera dan perangkat", ("Periksa listrik dan kabel kamera", "Periksa Wi-Fi kamera", "Lihat apakah lensa tertutup atau kotor")),
    "umum": ("Perlu dilihat", ("Lihat foto dan klip", "Tandai benar atau alarm palsu")),
}
DARURAT = (("Darurat terpadu", "112"), ("Polisi", "110"), ("Pemadam kebakaran", "113"), ("Ambulans", "119"), ("SAR", "115"))
# Sasaran awal untuk satu rumah, bukan standar resmi. Arah: 1 = makin besar makin baik, -1 = makin kecil makin baik.
TARGET = {"up": ("Laptop CCTV menyala", "%", 99, 1), "cam": ("Kamera tersambung", "%", 98, 1), "rec": ("Rekaman berjalan", "%", 98, 1), "net": ("Internet tersambung", "%", 97, 1),
          "verify": ("Waktu memeriksa peringatan", "menit", 10, -1), "checked": ("Peringatan yang diperiksa", "%", 90, 1), "false": ("Alarm palsu", "%", 20, -1), "close": ("Waktu sampai selesai", "menit", 60, -1)}
BORN = time.time()
_lock = threading.RLock()
state = {"power": None, "battery": None, "net": None}


# --------------------------------------------------------------------------- berkas kejadian
def classify(e: dict) -> tuple[str, int]:
    """Jenis dan tingkat urgensi 0 sampai 4, dari tingkat kejadian dan alasannya."""
    why, label = set(e["reasons"]), e["label"]
    base = {"normal": 0, "waspada": 2, "bahaya": 3}.get(e["level"], 0)
    if e["kind"] == "darurat":
        return "darurat", 4
    if e["kind"] == "api":
        return "api", 4
    if e["kind"] == "sistem":
        kind = "jaringan" if "Internet" in label else "listrik" if "Listrik" in label or "Baterai" in label else "bencana" if why & {"gempa", "cuaca", "tsunami"} else "perangkat"
        return kind, 4 if "tsunami" in why else 1 if label == "Internet terputus" else base
    if e["kind"] == "suara":
        return ("kriminal" if label in ("Kaca pecah", "Teriakan") else "umum"), base
    if e["kind"] in ("pintu", "paket"):
        return "barang" if e["kind"] == "paket" else "umum", base
    if "orang jatuh" in why:
        return "pertolongan", 4
    if why & {"saat siaga", "masuk zona bahaya"} or any("membawa" in w for w in why) or any("berpindah" in w for w in why):
        return "kriminal", 4 if "saat siaga" in why and base == 3 else base
    if e["kind"] == "kendaraan":
        return "lalu lintas", base
    if e["kind"] == "barang":
        return "barang", base
    if base == 0 and e["kind"] == "orang" and not e["who"]:
        return "umum", 1
    return ("kriminal" if e["kind"] == "orang" and base >= 2 else "umum"), base


def _load(r: dict | None) -> dict | None:
    if r:
        for k in ("steps", "log", "evidence"):
            r[k] = json.loads(r[k])
    return r


def _save(i: dict):
    db.x("UPDATE incidents SET type=?,urgency=?,status=?,verified=?,closed=?,officer=?,result=?,steps=?,log=?,evidence=?,nudged=? WHERE id=?", i["type"], i["urgency"], i["status"], i["verified"], i["closed"],
         i["officer"], i["result"], *(json.dumps(i[k], ensure_ascii=False) for k in ("steps", "log", "evidence")), i["nudged"], i["id"])


def ensure(eid: str) -> dict:
    """Berkas untuk satu kejadian, dibuat bila belum ada."""
    with _lock:
        i = _load(db.one("SELECT * FROM incidents WHERE id=?", eid))
        if i:
            return i
        e = db.event(eid)
        if not e:
            raise ValueError("Kejadian itu sudah tidak ada")
        kind, urg = classify(e)
        db.x("INSERT INTO incidents(id,opened,type,urgency,log) VALUES(?,?,?,?,?)", eid, e["start"], kind, urg,
             json.dumps([[e["start"], "sistem", "Terdeteksi: " + e["label"] + (f" ({', '.join(e['reasons'])})" if e["reasons"] else "")]], ensure_ascii=False))
        return _load(db.one("SELECT * FROM incidents WHERE id=?", eid))


def view(i: dict) -> dict:
    e = db.event(i["id"])
    title, steps = TYPES.get(i["type"], TYPES["umum"])
    return {**i, "event": e, "type_label": title, "urgency_label": URGENCY[i["urgency"]], "status_label": STATUS[i["status"]], "sop": [{"text": s, "done": n in i["steps"]} for n, s in enumerate(steps)],
            "locked": bool(i["evidence"])}


def act(eid: str, what: str, who: str, value: str = "") -> dict:
    """Satu langkah penanganan oleh orang: benar, palsu, ambil, serahkan, langkah, catatan, selesai, buka, kunci, lepas."""
    with _lock:
        i, now = ensure(eid), time.time()
        note = ""
        if what in ("benar", "ambil", "serahkan"):
            if i["status"] not in OPEN:
                raise ValueError("Kejadian ini sudah ditutup. Buka lagi dulu.")
            i["verified"] = i["verified"] or now
            i["status"] = "ditangani"
            i["officer"] = (value.strip()[:40] or who) if what == "serahkan" else who if what == "ambil" else i["officer"] or who
            note = {"benar": "Diperiksa: benar terjadi", "ambil": "Diambil alih", "serahkan": f"Ditugaskan ke {i['officer']}"}[what]
        elif what == "palsu":
            i.update(verified=i["verified"] or now, status="palsu", closed=now)
            note = "Diperiksa: alarm palsu"
        elif what == "selesai":
            i.update(verified=i["verified"] or now, status="selesai", closed=now, result=value.strip()[:400], officer=i["officer"] or who)
            note = "Selesai" + (f": {i['result']}" if i["result"] else "")
        elif what == "buka":
            i.update(status="ditangani", closed=None, officer=i["officer"] or who)
            note = "Dibuka lagi"
        elif what == "langkah":
            steps = TYPES.get(i["type"], TYPES["umum"])[1]
            n = int(value) if value.isdigit() else -1
            if not 0 <= n < len(steps):
                raise ValueError("Langkah tidak dikenal")
            on = n not in i["steps"]
            i["steps"] = sorted({*i["steps"], n}) if on else [x for x in i["steps"] if x != n]
            note = f"{'Sudah' if on else 'Batal'}: {steps[n]}"
        elif what == "catatan":
            if not value.strip():
                raise ValueError("Catatan masih kosong")
            note = "Catatan: " + value.strip()[:400]
        elif what == "kunci":
            i["evidence"] = _hashes(eid)
            if not i["evidence"]:
                raise ValueError("Foto dan klipnya belum ada")
            db.set_event(eid, starred=1)
            note = "Bukti dikunci"
        elif what == "lepas":
            i["evidence"] = {}
            db.set_event(eid, starred=0)
            note = "Kunci bukti dilepas"
        else:
            raise ValueError("Langkah tidak dikenal")
        if what in ("benar", "palsu", "buka"):
            ketelitian.rate(eid, {"benar": True, "palsu": False, "buka": None}[what], who)
        i["log"].append([now, who, note])
        i["log"] = i["log"][-100:]
        _save(i)
    db.audit(who, "kejadian: " + note[:80], eid)
    return view(i)


def _hashes(eid: str) -> dict:
    e, out = db.event(eid) or {}, {}
    for k in ("photo", "clip"):
        p = media_path(e.get(k, ""), strict=True)
        if p:
            h = hashlib.sha256()
            with p.open("rb") as fh:
                while block := fh.read(1 << 20):
                    h.update(block)
            out[k] = h.hexdigest()
    return out


def check_evidence(eid: str) -> tuple[bool, str]:
    i = ensure(eid)
    if not i["evidence"]:
        return False, "Bukti belum dikunci"
    now = _hashes(eid)
    bad = [{"photo": "foto", "clip": "klip"}[k] for k, v in i["evidence"].items() if now.get(k) != v]
    return (False, "Berubah atau hilang sejak dikunci: " + ", ".join(bad)) if bad else (True, "Bukti utuh, sama persis seperti saat dikunci")


def incidents(scope: str = "buka", limit: int = 50) -> list[dict]:
    where = "status IN ('baru','ditangani')" if scope == "buka" else "status NOT IN ('baru','ditangani')"
    rows = db.q(f"SELECT * FROM incidents WHERE {where} ORDER BY {'urgency DESC, opened DESC' if scope == 'buka' else 'opened DESC'} LIMIT ?", max(1, min(200, limit)))
    return [v for v in (view(_load(r)) for r in rows) if v["event"]]


def emergency(who: str, note: str = "") -> dict:
    """Tombol darurat: sirine, foto, pesan ke semua tujuan, dan berkas kritis dengan bukti."""
    from . import camera
    from .core import MEDIA, atomic_write
    from .siren import siren
    eid = db.add_event("darurat", "Tombol darurat", "bahaya", [note[:120]] if note else [])
    siren.start(f"Tombol darurat ditekan {who}", who)
    photo = ""
    try:
        raw = camera.hub.photo() if cfg.mode != "privasi" else b""
        if raw:
            photo = f"{time.strftime('%Y-%m')}/{eid}.jpg"
            atomic_write(MEDIA / photo, raw)
            db.set_event(eid, photo=photo)
    except Exception:
        log.exception("Foto darurat gagal")
    ensure(eid)
    alerts.send(f"🆘 DARURAT · {time.strftime('%d/%m %H:%M:%S')}\nTombol darurat ditekan {who}." + (f"\n{note[:200]}" if note else "") + "\n\n" + contacts_text(), MEDIA / photo if photo else "", "photo" if photo else "", "bahaya",
                [[("🔕 Matikan sirine", "siren:off"), ("✅ Saya tangani", f"inc:ambil:{eid}")]])
    threading.Timer(25, _late_clip, (eid, time.time())).start()
    return view(ensure(eid))


def _late_clip(eid: str, at: float):
    from .core import MEDIA
    from .record import recorder
    try:
        rel = f"{time.strftime('%Y-%m', time.localtime(at))}/{eid}.mp4"
        if cfg.mode != "privasi" and recorder.clip(at - 20, at + 20, MEDIA / rel):
            db.set_event(eid, clip=rel)
            act(eid, "kunci", "sistem")
    except Exception:
        log.exception("Klip darurat gagal")


def contacts() -> list[dict]:
    own = []
    for part in re.split(r"[,;\n]", cfg.contacts):
        m = re.match(r"\s*(.*?)[\s:]*(\+?\d[\d\s-]{2,})\s*$", part)
        if m:
            own.append({"name": m[1].strip() or "Kontak", "number": re.sub(r"[\s-]", "", m[2]), "own": True})
    return own + [{"name": n, "number": t, "own": False} for n, t in DARURAT]


def contacts_text() -> str:
    return "☎️ " + "\n☎️ ".join(f"{c['name']}: {c['number']}" for c in contacts())


# --------------------------------------------------------------------------- giliran jaga
def on_duty() -> dict | None:
    return db.one("SELECT * FROM duty WHERE end IS NULL ORDER BY id DESC LIMIT 1")


def start_duty(who: str) -> dict:
    who = who.strip()[:40]
    if not who:
        raise ValueError("Isi nama yang berjaga")
    with _lock:
        d = on_duty()
        if d and d["who"] == who:
            return d
        if d:
            end_duty("Diganti " + who)
        db.x("INSERT INTO duty(who,start) VALUES(?,?)", who, time.time())
    db.audit(who, "mulai jaga")
    return on_duty()


def end_duty(note: str = "") -> str:
    """Tutup giliran jaga dan susun serah terima dari catatan, bukan dari ingatan."""
    with _lock:
        d = on_duty()
        if not d:
            raise ValueError("Tidak ada yang sedang berjaga")
        now = time.time()
        text = handover(d, now, note)
        db.x("UPDATE duty SET end=?, note=? WHERE id=?", now, text, d["id"])
    db.audit(d["who"], "selesai jaga")
    return text


def handover(d: dict, now: float, note: str = "") -> str:
    rows = db.q("SELECT status,count(*) n FROM incidents WHERE opened>=? GROUP BY status", d["start"])
    left = [i for i in incidents("buka") if i["urgency"] >= 2]
    hm = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t))
    lines = [f"📝 Serah terima jaga {d['who']}", f"{hm(d['start'])} sampai {hm(now)}", "Kejadian: " + (", ".join(f"{STATUS[r['status']].lower()} {r['n']}" for r in rows) or "tidak ada")]
    lines += ["Belum selesai:"] + [f"- {i['event']['label']} {hm(i['opened'])} ({i['urgency_label']})" for i in left[:8]] if left else ["Tidak ada yang tertinggal."]
    return "\n".join(lines + ([f"Catatan: {note.strip()[:300]}"] if note.strip() else []))


# --------------------------------------------------------------------------- kesehatan dan angka kinerja
def availability(start: float, end: float) -> dict:
    days = [time.strftime("%Y-%m-%d", time.localtime(t)) for t in (start, end - 1)]
    s = db.one("SELECT min(since) f,sum(up) up,sum(cam) cam,sum(camw) camw,sum(rec) rec,sum(recw) recw,sum(net) net,sum(netw) netw FROM health WHERE day>=? AND day<=?", *days)
    first = db.one("SELECT min(since) f FROM health")["f"]
    if not s["up"]:
        return {"up": None, "cam": None, "rec": None, "net": None}
    span = max(1, min(end, time.time()) - max(start, first))   # sebelum sistem ini dipasang tidak dihitung
    pct = lambda a, b: round(min(100, 100 * a / b), 1) if b and b > 60 else None
    return {"up": pct(s["up"], span), "cam": pct(s["cam"], s["camw"]), "rec": pct(s["rec"], s["recw"]), "net": pct(s["net"], s["netw"])}


def kpi(start: float, end: float) -> list[dict]:
    rows = db.q("SELECT status,opened,verified,closed FROM incidents WHERE opened>=? AND opened<? AND urgency>=2 AND type NOT IN ('perangkat','listrik','jaringan','bencana')", start, end)
    seen, ended = [r for r in rows if r["verified"]], [r for r in rows if r["status"] == "selesai"]
    due = [r for r in rows if r["status"] != "baru" or time.time() - r["opened"] > 3600]   # yang baru saja masuk belum dinilai
    mid = lambda v: round(sorted(v)[len(v) // 2] / 60, 1) if v else None
    val = {**availability(start, end), "verify": mid([r["verified"] - r["opened"] for r in seen]), "checked": round(100 * len([r for r in due if r["verified"]]) / len(due)) if due else None,
           "false": round(100 * sum(r["status"] == "palsu" for r in seen) / len(seen)) if seen else None, "close": mid([r["closed"] - r["opened"] for r in ended])}
    return [{"key": k, "label": lab, "unit": u, "target": t, "value": val[k], "ok": None if val[k] is None else (val[k] - t) * way >= 0, "low": way < 0} for k, (lab, u, t, way) in TARGET.items()]


def kpi_line(k: dict) -> str:
    v = "belum ada data" if k["value"] is None else f"{k['value']:g}{'%' if k['unit'] == '%' else ' ' + k['unit']}"
    return f"{k['label']}: {v} (sasaran {'paling lama' if k['low'] and k['unit'] != '%' else 'paling banyak' if k['low'] else 'minimal'} {k['target']}{'%' if k['unit'] == '%' else ' ' + k['unit']})"


def overview(days: int = 7) -> dict:
    from . import cuaca
    now = time.time()
    return {"incidents": incidents("buka", 30), "done": incidents("tutup", 15), "kpi": kpi(now - days * 86400, now), "days": days, "duty": on_duty(), "shifts": db.q("SELECT who,start,end,note FROM duty WHERE end IS NOT NULL ORDER BY id DESC LIMIT 6"),
            "contacts": contacts(), "env": dict(state), "weather": cuaca.state, "city": cfg.city, "counts": {r["what"]: r["n"] for r in db.q("SELECT what,n FROM counts WHERE day=?", time.strftime("%Y-%m-%d"))},
            "people": [r["name"] for r in db.q("SELECT name FROM users UNION SELECT name FROM faces ORDER BY name")]}


def power() -> tuple[bool | None, int | None]:
    """(listrik terhubung, baterai persen). None berarti laptop tidak bisa memberi tahu."""
    if WINDOWS:
        import ctypes

        class S(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("saver", ctypes.c_ubyte), ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
        s = S()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return None, None
        return (None if s.ac == 255 else s.ac == 1), (None if s.pct == 255 or s.flag & 128 else s.pct)
    return None, None


def internet() -> bool:
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("api.telegram.org", 443)):
        try:
            socket.create_connection((host, port), 3).close()
            return True
        except OSError:
            continue
    return False


class Watch:
    """Menghitung waktu hidup dan melaporkan listrik serta internet yang putus."""

    def __init__(self):
        self.last, self.mono = time.time(), time.monotonic()
        self.net_lost = self.ac_lost = 0.0
        self.net_bad = 0
        self.low = self.cam_ok = self.cam_used = False

    def tick(self, now: float, cam: bool, camw: bool, rec: bool, recw: bool, net: bool, ac: bool | None, bat: int | None):
        before, mono = self.last, time.monotonic()
        dt, self.last = now - self.last, now
        if min(dt, mono - self.mono) > hidup.TIDUR:      # kedua jam melompat: bukan sekadar jam laptop yang dibetulkan
            hidup.slept(before, now)
        self.mono = mono
        if not 0 < dt < 120:   # laptop baru bangun dari tidur: waktu tidurnya tidak dihitung hidup
            dt = 0
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        db.x("INSERT OR IGNORE INTO health(day,since) VALUES(?,?)", day, now)
        db.x("UPDATE health SET up=up+?,cam=cam+?,camw=camw+?,rec=rec+?,recw=recw+?,net=net+?,netw=netw+? WHERE day=?", dt, dt * (cam and camw), dt * camw, dt * (rec and recw), dt * recw, dt * net, dt, day)
        state.update(power=ac, battery=bat, net=net)
        self._net(net, now, cam, camw)
        self._power(ac, bat, now)
        hidup.breathe(now, net, ac, bat, self.ac_lost)

    def _net(self, ok: bool, now: float, cam: bool = False, camw: bool = False):
        if not ok:
            self.net_bad += 1
            if self.net_bad == 3:
                self.net_lost = now
                self.cam_ok = self.cam_used = False
                db.add_event("sistem", "Internet terputus", "waspada", start=now)
            elif self.net_bad > 5:      # beberapa putaran kemudian kamera yang ikut mati sudah ketahuan
                self.cam_used |= camw
                self.cam_ok |= cam and camw
        else:
            if self.net_lost:
                db.add_event("sistem", "Internet tersambung lagi", start=now)
                clue = "" if not self.cam_used else "\nKamera tetap tersambung, jadi router menyala dan gangguannya kemungkinan dari penyedia internet. Rekaman di laptop tetap berjalan." if self.cam_ok else "\nKamera ikut terputus, jadi kemungkinan router mati atau kehilangan listrik."
                alerts.send(f"🌐 Internet rumah tersambung lagi setelah {hidup.span(now - self.net_lost)}, putus sejak sekitar {hidup.at(self.net_lost)}.{clue}")
            self.net_bad, self.net_lost = 0, 0.0

    def _power(self, ac: bool | None, bat: int | None, now: float):
        if ac is False and not self.ac_lost:
            self.ac_lost = now
            db.add_event("sistem", "Listrik padam", "waspada", ["laptop memakai baterai"], start=now)
            alerts.send("🔌 Listrik padam atau charger laptop CCTV terlepas." + (f" Baterai {bat}%." if bat is not None else "") + " Kamera dan router ikut mati bila listrik rumah padam.", level="waspada")
        elif ac and self.ac_lost:
            db.add_event("sistem", "Listrik menyala lagi", start=now)
            alerts.send(f"🔌 Listrik menyala lagi setelah {max(1, round((now - self.ac_lost) / 60))} menit.")
            self.ac_lost, self.low = 0.0, False
        if self.ac_lost and bat is not None and bat <= 20 and not self.low:
            self.low = True
            db.add_event("sistem", "Baterai laptop hampir habis", "waspada", start=now)
            alerts.send(f"🪫 Baterai laptop CCTV tinggal {bat}%. CCTV akan mati bila listrik belum kembali.", level="bahaya")


PAIRS = {"Kamera tersambung lagi": ("Kamera terputus",), "Internet tersambung lagi": ("Internet terputus",), "Listrik menyala lagi": ("Listrik padam", "Baterai laptop hampir habis")}


def sync(now: float):
    """Buat berkas untuk kejadian baru, perbarui tingkatnya, tutup yang sudah pulih, dan ingatkan yang belum diperiksa."""
    since = float(db.meta("komando_sejak") or 0)
    if not since:
        since = min(now, BORN)   # kejadian sebelum fitur ini ada tidak ikut menumpuk
        db.set_meta("komando_sejak", str(since))
    for e in db.events(200, level="penting", start=max(since, now - 86400)):
        with _lock:
            i = ensure(e["id"])
            kind, urg = classify(e)
            if i["status"] == "baru" and urg > i["urgency"]:
                i.update(urgency=urg, type=kind)
                i["log"].append([now, "sistem", "Naik menjadi " + URGENCY[urg]])
                _save(i)
            if i["evidence"] and e["clip"] and "clip" not in i["evidence"]:   # klip selesai setelah buktinya dikunci
                i["evidence"] = {**_hashes(e["id"]), **i["evidence"]}
                _save(i)
    for r in db.q("SELECT * FROM incidents WHERE status='baru'"):
        with _lock:
            i, e = _load(db.one("SELECT * FROM incidents WHERE id=?", r["id"])), db.event(r["id"])
            if i["status"] != "baru":
                continue
            if not e:
                db.x("DELETE FROM incidents WHERE id=?", i["id"])
                continue
            fixed = next((good for good, bad in PAIRS.items() if e["label"] in bad), "")
            if fixed and db.one("SELECT 1 FROM events WHERE kind='sistem' AND label=? AND start>?", fixed, e["start"]):
                i.update(status="pulih", closed=now)
                i["log"].append([now, "sistem", fixed])
            elif now - i["opened"] > (3 if i["urgency"] >= 3 else 1) * 86400:
                i.update(status="lewat", closed=now)
                i["log"].append([now, "sistem", "Ditutup karena tidak ada yang memeriksa"])
            elif cfg.escalate_minutes and i["urgency"] >= 3 and i["type"] != "bencana" and i["nudged"] < 2 and now - i["opened"] > cfg.escalate_minutes * 60 * (1 + 2 * i["nudged"]):
                i["nudged"] += 1
                d = on_duty()
                i["log"].append([now, "sistem", f"Diingatkan ke-{i['nudged']}"])
                alerts.send(f"⏰ Belum diperiksa: {e['label']} pukul {time.strftime('%H:%M', time.localtime(e['start']))} ({URGENCY[i['urgency']]})." + (f"\nYang berjaga: {d['who']}." if d else "") +
                            ("\n\n" + contacts_text() if i["nudged"] == 2 else ""), level="bahaya", buttons=[[("✅ Benar", f"inc:benar:{i['id']}"), ("❌ Alarm palsu", f"inc:palsu:{i['id']}")], [("📷 Foto sekarang", "photo"), ("☎️ Kontak", "contacts")]])
            else:
                continue
            _save(i)


def loop(stop: threading.Event):
    from .camera import reader
    from .record import recorder
    w, n = Watch(), 0
    while not stop.wait(5):
        now = time.time()
        sync(now)
        n += 1
        if n % 3 == 0:
            want = bool(cfg.rtsp_url) and cfg.mode != "privasi"
            w.tick(now, reader.online(), want, recorder.running, recorder.wanted(), internet(), *power())
