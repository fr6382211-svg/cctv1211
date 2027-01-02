"""Laporan aktivitas: setiap tindakan pengguna di aplikasi beserta hasilnya dikirim ke Telegram.

Dicatat di satu pintu yang dilewati semua permintaan, jadi alamat baru yang lupa didaftarkan pun tetap terlapor.
Isi password, kode masuk, dan token tidak pernah ikut: hanya disebut bahwa isinya disembunyikan."""
from __future__ import annotations

import json
import pathlib
import queue
import re
import threading
import time
import uuid

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from . import alerts, auth
from .core import BY_KEY, TMP, cfg, log, mask
from .store import db

HIDDEN = "(disembunyikan)"
SECRET = re.compile(r"pass|sandi|token|secret|code|kode|key|webhook|rtsp|qr|sdp|^data$", re.I)
WORDS = {"name": "nama", "user": "pengguna", "host": "alamat", "role": "peran", "note": "catatan", "word": "benda", "owner": "pemilik", "cm": "tinggi", "state": "keadaan", "who": "petugas", "value": "isi",
         "mode": "mode", "direction": "arah", "home": "posisi utama", "starred": "simpan selamanya", "q": "pertanyaan", "password": "password", "code": "kode"}
EXT = {"image/jpeg": ("foto.jpg", "photo"), "application/pdf": ("laporan.pdf", "document"), "application/zip": ("berkas.zip", "document"), "video/mp4": ("video.mp4", "video")}
AGAIN = 600            # tontonan yang sama tidak dilaporkan ulang dalam 10 menit (pemutar meminta potongannya berkali-kali)
GUESSES = 30           # percobaan masuk yang dilaporkan per jam, supaya orang luar tidak bisa membanjiri chat
MAX_FILE = 20_000_000

_inbox: queue.Queue = queue.Queue(maxsize=2000)
_seen: dict[tuple, float] = {}
_guess: list[float] = []
_lock = threading.Lock()


# --------------------------------------------------------------------------- menerjemahkan
def say(v) -> str:
    if isinstance(v, bool):
        return "ya" if v else "tidak"
    if isinstance(v, (dict, list)):
        return f"{len(v)} isian"
    return str(v).strip()[:300] or "(kosong)"


def fields(d: dict) -> str:
    return ", ".join(f"{WORDS.get(k, k)}: {HIDDEN if SECRET.search(k) else say(v)}" for k, v in d.items())


def settings(d: dict, _=None) -> str:
    out = []
    for k, v in d.items():
        f = BY_KEY.get(k)
        out.append(f"{f.label if f else k}: {HIDDEN if (f and f.kind == 'secret') or (not f and SECRET.search(k)) else say(v)}")
    return "\n".join(out)


def _settings_now() -> dict:
    return {k: getattr(cfg, k) for k in BY_KEY}


def event_name(eid: str) -> str:
    e = db.one("SELECT label,who,start FROM events WHERE id=?", eid)
    return f"{e['who'] or e['label']}, {time.strftime('%d/%m %H:%M', time.localtime(e['start']))}" if e else eid


def row_name(table: str, n: str) -> str:
    r = db.one(f"SELECT name FROM {table} WHERE id=?", n)
    return r["name"] if r else n


def rec_name(n: str) -> str:
    m = re.search(r"(\d{4})-(\d\d)-(\d\d)[_ T](\d\d)[-.:](\d\d)", n)
    return f"{m[3]}/{m[2]} jam {m[4]}.{m[5]}" if m else n[:60]


def device_name(did: str) -> str:
    r = db.one("SELECT name,device FROM sessions WHERE substr(hash,1,16)=?", did)
    return f"{r['name']}, {via_of(r['device'], '')}" if r else did


def result(d, status: int) -> str:
    """Jawaban server dalam satu kalimat."""
    if not isinstance(d, dict):
        return "berhasil" if status < 400 else f"gagal ({status})"
    if status >= 400:
        x = d.get("detail")
        return "gagal: " + (mask(x) if isinstance(x, str) else f"data tidak valid ({status})")
    for k in ("message", "answer", "text"):
        if isinstance(d.get(k), str) and d[k].strip():
            return ("belum berhasil: " if d.get("ok") is False else "") + mask(d[k])[:1500]
    return "belum berhasil" if d.get("ok") is False else "berhasil"


def r_siren(d, st):
    d = d.get("siren", d) if isinstance(d, dict) else d
    return result(d, st) if st >= 400 else "sirine menyala" if d.get("active") else "sirine mati"


def r_analyze(d, st):
    return result(d, st) if st >= 400 else "\n".join("• " + " ".join(x for x in (i.get("label"), i.get("plate"), i.get("text")) if x) for i in d.get("items", [])[:12]) or "tidak ada orang, kendaraan, atau hewan"


def r_search(d, st):
    return result(d, st) if st >= 400 else f"{len(d.get('items', []))} kejadian ditemukan" + (f" ({d['meant']})" if isinstance(d.get("meant"), str) and d["meant"] else "")


def r_login(d, st):
    return result(d, st) if st >= 400 else f"masuk sebagai {d.get('role', '?')}"


def r_scan(d, st):
    return result(d, st) if st >= 400 else f"{len(d.get('hosts', []))} alamat ditemukan"


def r_check(d, st):
    if st >= 400 or not isinstance(d.get("rows"), list):
        return result(d, st)
    bad = [f"{i.get('name')} ({i.get('text')})" for i in d["rows"] if i.get("ok") is False]
    return "yang bermasalah: " + ", ".join(bad) if bad else "semua bagian sehat"


# Jenis laporan dari aplikasi sendiri, untuk yang tidak lewat perintah ke server.
TOLD = {"halaman": "Membuka halaman", "bagian": "Membuka bagian", "kejadian": "Melihat kejadian", "tampilan": "Mengganti tampilan", "suara": "Mengatur suara siaran", "senyap": "Menyenyapkan HP ini", "simpan": "Menyimpan file ke HP",
        "aplikasi": "Aplikasi Android", "kunci": "Kunci aplikasi", "alarm": "Alarm di HP", "sirine": "Sirine dari aplikasi", "ubin": "Tombol cepat Android", "bagikan": "Membagikan dari HP"}

# (metode, pola alamat, judul, masukan, hasil, pilihan). Yang pertama cocok dipakai.
#   masukan: fungsi(isi, potongan alamat, pertanyaan alamat), dijalankan sebelum perintahnya supaya nama yang akan dihapus masih ada.
#   pilihan: diam = tidak dilaporkan, sekali = tontonan, file = hasilnya dilampirkan, kirim = yang dikirim HP dilampirkan, masuk = boleh tanpa sesi
RULES = [(m, re.compile(p + r"$"), t, i, o, set(opt.split())) for m, p, t, i, o, opt in (
    ("POST", "/api/activity", "", None, None, "diam"),               # dicatat sendiri di hp.py
    ("POST", "/api/auth/refresh", "", None, None, "diam"),           # perpanjangan sesi otomatis APK lama
    ("POST", "/api/(?:login|auth/login)", "Masuk dengan password", lambda d, m, q: f"nama: {say(d.get('name') or d.get('email') or d.get('username') or '')}, password: {HIDDEN}", r_login, "masuk"),
    ("POST", "/api/pair", "Masuk dengan kode sekali pakai", lambda d, m, q: f"kode: {HIDDEN}", r_login, "masuk"),
    ("POST", "/api/telegram", "Masuk lewat tombol Telegram", None, r_login, "masuk"),
    ("POST", "/api/logout", "Keluar dari aplikasi", None, None, ""),
    ("POST", "/api/mode", "Ganti mode", lambda d, m, q: say(d.get("mode", "")), lambda d, st: result(d, st) if st >= 400 else f"mode sekarang {d['mode']}", ""),
    ("POST", "/api/siren", "Sirine", lambda d, m, q: "nyalakan" if d.get("on") else "matikan", r_siren, ""),
    ("POST", "/api/siren/trigger", "Sirine", lambda d, m, q: "nyalakan", r_siren, ""),
    ("POST", "/api/siren/stop", "Sirine", lambda d, m, q: "matikan", r_siren, ""),
    ("POST", "/api/(?:camera/)?light", "Lampu kamera", lambda d, m, q: "nyalakan" if d.get("on") else "matikan", None, ""),
    ("POST", "/api/move", "Gerakkan kamera", lambda d, m, q: say(d.get("to", "")), None, ""),
    ("POST", "/api/ptz/move", "Gerakkan kamera", lambda d, m, q: say(d.get("direction", "")), None, ""),
    ("POST", "/api/ptz/(stop|home)", "Gerakkan kamera", lambda d, m, q: {"stop": "berhenti", "home": "posisi utama"}[m[1]], None, ""),
    ("POST", "/api/ptz/presets/goto", "Arahkan kamera ke posisi", lambda d, m, q: say(d.get("name") or d.get("id") or ""), None, ""),
    ("POST", "/api/presets", "Simpan posisi kamera", lambda d, m, q: fields(d), None, ""),
    ("POST", r"/api/presets/(\d+)/go", "Arahkan kamera ke posisi", lambda d, m, q: row_name("presets", m[1]), None, ""),
    ("DELETE", r"/api/presets/(\d+)", "Hapus posisi kamera", lambda d, m, q: row_name("presets", m[1]), None, ""),
    ("POST", "/api/(?:talk|audio/talk-clip)", "Bicara lewat speaker kamera", lambda d, m, q: "rekaman suara terlampir", None, "kirim"),
    ("POST", "/api/analyze", "Analisa gambar sekarang", None, r_analyze, "file"),
    ("POST", "/api/find", "Cari benda di gambar", lambda d, m, q: say(d.get("word", "")), None, "file"),
    ("POST", "/api/sweep", "Putaran 180°", None, None, ""),
    ("POST", "/api/clip", "Merekam video 10 detik", None, None, "file"),
    ("POST", "/api/app/bekal", "Menyiapkan kamera tanpa laptop di HP", None, lambda d, st: result(d, st) if st >= 400 else "alamat kamera dan bot Telegram disimpan di HP itu", ""),
    ("POST", "/api/flash", "Timelapse hari ini", None, None, "file"),
    ("GET", r"/api/live\.(?:mjpeg|mp4)", "Menonton siaran langsung", None, lambda d, st: result(d, st) if st >= 400 else "siaran dibuka", "sekali siaran"),
    ("POST", "/api/(?:live/webrtc|webrtc/offer)", "Menonton siaran langsung", None, lambda d, st: result(d, st) if st >= 400 else "siaran dibuka", "sekali siaran"),
    ("GET", r"/api/live\.jpg", "Simpan foto kamera", None, None, "file simpan"),
    ("PATCH", "/api/events/([^/]+)", "Ubah kejadian", lambda d, m, q: event_name(m[1]) + "\n" + fields(d), lambda d, st: result(None if st < 400 else d, st), ""),
    ("DELETE", "/api/events/([^/]+)", "Hapus kejadian", lambda d, m, q: event_name(m[1]), None, ""),
    ("POST", "/api/events/([^/]+)/rate", "Menilai kejadian", lambda d, m, q: f"{event_name(m[1])}: {'benar' if d.get('ok') else 'salah'}", lambda d, st: result(None if st < 400 else d, st), ""),
    ("GET", "/api/search", "Mencari kejadian", lambda d, m, q: say(q.get("q", "")), r_search, "sekali"),
    ("GET", "/api/events", "Menyaring kejadian", lambda d, m, q: q.get("level") or q.get("kind") or "", lambda d, st: result(None, st), "sekali saring"),
    ("GET", "/api/media/([^/]+)/clip", "Memutar klip", lambda d, m, q: event_name(m[1]), lambda d, st: result(d, st) if st >= 400 else "klip dikirim ke HP", "sekali"),
    ("GET", "/api/media/([^/]+)/photo", "Mengunduh foto", lambda d, m, q: event_name(m[1]), lambda d, st: result(d, st) if st >= 400 else "foto dikirim ke HP", "sekali unduh"),
    ("GET", r"/api/media/klip/([^/]+)\.mp4", "Memutar klip", lambda d, m, q: event_name(m[1]), None, "sekali"),
    ("GET", r"/api/recordings/(.+\.mp4)", "Memutar rekaman", lambda d, m, q: rec_name(m[1]), lambda d, st: result(d, st) if st >= 400 else "rekaman dikirim ke HP", "sekali"),
    ("GET", "/api/recordings", "Membuka garis waktu", lambda d, m, q: q.get("day") or "hari terbaru", lambda d, st: result(d, st) if st >= 400 else f"{len(d.get('items', []))} rekaman, {len(d.get('events', []))} kejadian" if isinstance(d, dict) else "berhasil", "sekali"),
    ("GET", "/api/stats", "Membuka wawasan", lambda d, m, q: f"{q.get('days', '7')} hari", lambda d, st: result(None, st), "sekali"),
    ("GET", "/api/heat", "Membuka peta ramai", lambda d, m, q: f"{q.get('days', '7')} hari", lambda d, st: result(None, st), "sekali"),
    ("GET", "/api/incidents/([^/]+)/file", "Mengunduh berkas kejadian", lambda d, m, q: f"{event_name(m[1])} ({q.get('kind', 'pdf')})", None, "file"),
    ("GET", "/api/incidents/([^/]+)/evidence", "Memeriksa keaslian bukti", lambda d, m, q: event_name(m[1]), None, ""),
    ("POST", "/api/incidents/([^/]+)", "Menangani kejadian", lambda d, m, q: f"{event_name(m[1])}: {say(d.get('do', ''))}" + (f", {say(d['value'])}" if d.get("value") else ""), lambda d, st: result(None if st < 400 else d, st), ""),
    ("GET", "/api/incidents/([^/]+)", "Membuka penanganan kejadian", lambda d, m, q: event_name(m[1]), lambda d, st: result(None if st < 400 else d, st), "sekali"),
    ("POST", "/api/emergency", "Tombol darurat", lambda d, m, q: fields(d), lambda d, st: result(None if st < 400 else d, st), ""),
    ("POST", "/api/duty", "Giliran jaga", lambda d, m, q: ("mulai" if d.get("on") else "selesai") + "".join(f", {WORDS[k]}: {say(d[k])}" for k in ("who", "note") if d.get(k)), None, ""),
    ("POST", "/api/measure", "Ukur tinggi orang", lambda d, m, q: fields(d), None, ""),
    ("POST", r"/api/doors/(\d+)", "Simpan keadaan pintu", lambda d, m, q: f"pintu {int(m[1]) + 1}: {say(d.get('state', ''))}", None, ""),
    ("POST", "/api/check", "Periksa diri", None, r_check, ""),
    ("POST", "/api/report/(.+)", "Membuat laporan", lambda d, m, q: m[1], None, "file"),
    ("POST", "/api/report", "Membuat laporan", lambda d, m, q: "hari ini", None, "file"),
    ("POST", "/api/faces", "Simpan wajah", lambda d, m, q: f"nama: {say(q.get('name', ''))}", None, "kirim"),
    ("DELETE", r"/api/faces/(\d+)", "Hapus wajah", lambda d, m, q: row_name("faces", m[1]), None, ""),
    ("POST", "/api/plates/(.+)", "Ubah pemilik plat", lambda d, m, q: f"{m[1]}: {say(d.get('owner', ''))}", None, ""),
    ("POST", "/api/settings", "Ubah pengaturan", None, lambda d, st: result(d, st) if st >= 400 else "disimpan" if d.get("changed") else "tidak ada yang berubah", "atur"),
    ("POST", "/api/privacy(?:/toggle)?", "Mode privasi", lambda d, m, q: fields(d) or "ganti", lambda d, st: result(d, st) if st >= 400 else f"mode sekarang {cfg.mode}", ""),
    ("POST", "/api/alarm(?:/toggle)?", "Mode siaga", lambda d, m, q: fields(d) or "ganti", lambda d, st: result(d, st) if st >= 400 else f"mode sekarang {cfg.mode}", ""),
    ("POST", "/api/camera/scan", "Cari kamera di Wi-Fi", None, r_scan, ""),
    ("POST", "/api/camera/connect", "Sambungkan kamera", lambda d, m, q: fields(d), None, ""),
    ("POST", "/api/camera/hunt", "Sambungkan ulang kamera", None, None, ""),
    ("POST", "/api/test/notify", "Kirim pesan percobaan", None, None, ""),
    ("POST", "/api/ask", "Bertanya ke AI", lambda d, m, q: say(d.get("q", "")), None, ""),
    ("POST", "/api/update", "Periksa pembaruan", None, None, ""),
    ("POST", "/api/autostart", "Menyala sebelum login Windows", None, None, ""),
    ("POST", "/api/restart", "Mulai ulang", lambda d, m, q: "laptop" if d.get("what") == "laptop" else "aplikasi CCTV", None, ""),
    ("GET", "/api/users", "Melihat daftar akun", None, lambda d, st: result(None, st), "sekali"),
    ("GET", "/api/people", "Melihat daftar wajah dan plat", None, lambda d, st: result(None, st), "sekali"),
    ("POST", "/api/users", "Simpan akun", lambda d, m, q: fields(d), None, ""),
    ("DELETE", "/api/users/([^/]+)", "Hapus akun", lambda d, m, q: m[1], None, ""),
    ("POST", "/api/users/([^/]+)/2fa", "Verifikasi dua langkah", lambda d, m, q: f"{m[1]}: {'matikan' if d.get('off') else 'nyalakan' if d.get('code') else 'mulai'}", None, ""),
    ("DELETE", "/api/devices/([^/]+)", "Keluarkan perangkat", lambda d, m, q: device_name(m[1]), None, ""),
    ("POST", "/api/invite", "Hubungkan HP lain", lambda d, m, q: fields(d), lambda d, st: result(d, st) if st >= 400 else "kode sekali pakai dibuat", ""),
    ("POST", "/api/qr", "Layar laptop: kode untuk HP baru", None, lambda d, st: result(d, st) if st >= 400 else "kode sekali pakai dibuat", ""),
    ("POST", "/api/do/(.+)", "Layar laptop", lambda d, m, q: {"restart": "mulai ulang aplikasi", "reboot": "mulai ulang laptop", "siren-off": "matikan sirine", "autostart": "menyala sebelum login"}.get(m[1], m[1]), None, ""),
)]


COPY = re.compile(r"/api/(?:me|state|today|recordings|stats|command|accuracy|app/info|events|media/[^/]+/(?:photo|clip))")


def rule_for(method: str, path: str, query: dict):
    for m, rx, title, inp, out, opt in RULES:
        hit = rx.match(path) if m == method else None
        if not hit:
            continue
        if "diam" in opt or ("unduh" in opt and not query.get("dl")) or ("simpan" in opt and not query.get("simpan")) or ("saring" in opt and (query.get("before") or not (query.get("kind") or query.get("level")))):
            return None
        if "sekali" in opt and query.get("dl"):
            title, opt = title.replace("Memutar", "Mengunduh"), opt | {"unduhan"}
        return title, hit, inp, out, opt
    # Perintah yang belum punya kalimat sendiri tetap dilaporkan apa adanya.
    return (f"{method} {path}"[:80], None, lambda d, m, q: fields(d), None, set()) if method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/") else None


def via_of(agent: str, how: str) -> str:
    """Aplikasi dan HP yang dipakai, dari pengenal yang dikirim HP."""
    agent = agent or ""
    own = re.search(r"CCTVSatpamApp/[\d.]+ \(([^)]+)\)", agent)
    m = own or re.search(r"Android [\d.]+; ([^;)]+?)(?: Build/[^;)]*)?(?:; wv)?[;)]", agent)
    phone = m[1].strip() if m and m[1].strip() not in ("K", "wv") else "iPhone" if "iPhone" in agent else "Windows" if "Windows" in agent else "Android" if "Android" in agent else ""
    kind = "aplikasi Android" if "CCTVSatpamApp" in agent else "Telegram" if agent.startswith("Telegram") else "APK lama" if how == "bearer" else "browser"
    return kind + (f", {phone[:40]}" if phone else "")


# --------------------------------------------------------------------------- mencatat
def clean(s: str) -> str:
    return re.sub(r"(#kode=)[\w-]+", r"\1***", mask(s))      # tautan masuk sekali pakai tidak ikut tersebar


def add(who: str, via: str, title: str, given: str = "", got: str = "", file: tuple | None = None, at: float = 0):
    """file: (nama, jenis, isi)."""
    try:
        _inbox.put_nowait((at or time.time(), who[:60], via[:80], title[:120], clean(given)[:900], clean(got)[:1600], file))
    except queue.Full:
        log.warning("Laporan aktivitas penuh, satu dilewati: %s", title)


def _watched(key: tuple) -> bool:
    now = time.time()
    with _lock:
        for k in [k for k, t in _seen.items() if now - t > AGAIN]:
            del _seen[k]
        old = key in _seen
        _seen[key] = now
    return old


def _may_guess() -> bool:
    now = time.time()
    with _lock:
        _guess[:] = [t for t in _guess if now - t < 3600]
        _guess.append(now)
        return len(_guess) <= GUESSES


def _changes(before: dict, d: dict) -> str:
    """Pengaturan lama dan baru, hanya yang benar-benar berubah. Halaman Atur mengirim satu kelompok sekaligus."""
    out = []
    for k in d:
        f = BY_KEY.get(k)
        if not f or before.get(k) == getattr(cfg, k):
            continue
        out.append(f"{f.label}: " + (f"diganti {HIDDEN}" if f.kind == "secret" else f"{say(before[k])} → {say(getattr(cfg, k))}"))
    return "\n".join(out) or ", ".join(BY_KEY[k].label for k in d if k in BY_KEY)[:300]


class Recorder:
    """Lapisan paling luar server web: melihat permintaan dan jawabannya tanpa menahan atau mengubahnya."""

    def __init__(self, app, place: str = ""):
        self.app, self.place = app, place

    async def __call__(self, scope, receive, send):
        rule = None
        if scope["type"] == "http":
            r = Request(scope)
            # Aplikasi menyalin data berkala untuk dipakai saat laptop mati. Itu bukan tontonan orang.
            copying = r.method == "GET" and r.headers.get("x-satpam-salinan") == "1" and COPY.fullmatch(r.url.path)
            rule = None if copying else rule_for(r.method, r.url.path, dict(r.query_params))
        if not rule:
            return await self.app(scope, receive, send)
        title, hit, inp, out, opt = rule
        query, given, answer = dict(r.query_params), bytearray(), bytearray()
        info = {"status": 500, "type": "", "told": False}
        who = await run_in_threadpool(self._who, r)
        early = await run_in_threadpool(self._input, inp, {}, hit, query) if r.method == "DELETE" else ""      # namanya ikut terhapus oleh perintah ini
        before = _settings_now() if "atur" in opt else {}
        keep_in = MAX_FILE if "kirim" in opt else 200_000
        keep_out = MAX_FILE if "file" in opt else 400_000

        async def recv():
            m = await receive()
            if m["type"] == "http.request" and len(given) < keep_in:
                given.extend(m.get("body", b""))
            return m

        def note():
            if info["told"]:
                return
            info["told"] = True
            try:
                self._note(rule, who, early, query, bytes(given), bytes(answer), info, before, r)
            except Exception:
                log.exception("Laporan aktivitas gagal dibuat")

        async def snd(m):
            if m["type"] == "http.response.start":
                info["status"] = m["status"]
                info["type"] = next((v.decode("latin1") for k, v in m.get("headers", []) if k.lower() == b"content-type"), "").split(";")[0]
            elif m["type"] == "http.response.body" and len(answer) <= keep_out and ("json" in info["type"] or "file" in opt):
                answer.extend(m.get("body", b""))
            await send(m)
            if m["type"] == "http.response.start" and "sekali" in opt and "json" not in info["type"]:
                await run_in_threadpool(note)      # siaran bisa berjam-jam: dilaporkan saat mulai
        try:
            await self.app(scope, recv, snd)
        finally:
            await run_in_threadpool(note)

    def _who(self, r: Request) -> dict | None:
        from .server import token_of
        if self.place:
            return {"name": "orang di depan laptop", "via": self.place}
        tok, how = token_of(r)
        s = auth.session(tok)
        return {"name": s["name"], "via": "Telegram" if s["device"].startswith("Telegram") else via_of(r.headers.get("user-agent", ""), how)} if s else None

    @staticmethod
    def _input(fn, d, hit, query) -> str:
        try:
            return fn(d, hit, query) if fn else ""
        except Exception:
            return ""

    def _note(self, rule, who, early, query, given, answer, info, before, r):
        title, hit, inp, out, opt = rule
        status = info["status"]
        if self.place and status == 403:
            return      # situs lain yang mencoba menumpang, bukan orang di depan laptop
        load = lambda raw: json.loads(raw) if raw[:1] in (b"{", b"[") else {}
        try:
            d = load(given)
        except ValueError:
            d = {}
        d = d if isinstance(d, dict) else {}
        try:
            a = load(answer) if "json" in info["type"] else None
        except ValueError:
            a = None
        if not who:
            if "masuk" not in opt or (status >= 400 and not _may_guess()):
                return      # permintaan tanpa sesi ditolak server, tidak ada yang terjadi
            from .server import client_ip
            n = (a or {}).get("name") or (a or {}).get("email") or d.get("name") or d.get("email") or "belum dikenal"
            who = {"name": say(n)[:40], "via": f"{via_of(r.headers.get('user-agent', ''), '')}, alamat {client_ip(r)}"}
        if "siaran" in opt and status == 503 and r.url.path.endswith(("webrtc", "offer")):
            return      # halaman langsung mencoba jalur siaran berikutnya, dan yang itu dilaporkan
        if "sekali" in opt and _watched((who["name"], who["via"], "siaran" if "siaran" in opt else title + str(r.url.path) + str(sorted((k, v) for k, v in query.items() if k not in ("before", "access_token", "token"))), status >= 400)):
            return
        text = _changes(before, d) if "atur" in opt and status < 400 else settings(d) if "atur" in opt else early if r.method == "DELETE" else self._input(inp, d, hit, query)
        file = None
        if status < 400 and "file" in opt and 0 < len(answer) <= MAX_FILE:
            if info["type"] in EXT:
                file = (*EXT[info["type"]], answer)
            elif isinstance((a or {}).get("photo"), str) and a["photo"].startswith("data:image/jpeg;base64,"):
                import base64
                file = ("foto.jpg", "photo", base64.b64decode(a["photo"].split(",", 1)[1]))
        elif "kirim" in opt and len(given) > 100:
            file = ("foto.jpg", "photo", given) if given[:2] == b"\xff\xd8" else ("foto.png", "document", given) if given[:4] == b"\x89PNG" else ("suara.m4a", "document", given) if given[4:8] == b"ftyp" else ("suara.webm", "document", given)
        got = out(a if isinstance(a, dict) else {}, status) if out else result(a, status)
        if file and status < 400 and not out and "file" in opt and a is None:
            got = "file terlampir"
        add(who["name"], who["via"], title, text, got, file)


# --------------------------------------------------------------------------- mengirim
def drain(wait: float = 0) -> int:
    """Pindahkan catatan dari memori ke database, supaya tidak hilang bila laptop mati sebelum terkirim."""
    n = 0
    while True:
        try:
            at, who, via, title, given, got, file = _inbox.get(timeout=wait) if wait and not n else _inbox.get_nowait()
        except queue.Empty:
            return n
        path = kind = ""
        if file:
            TMP.mkdir(parents=True, exist_ok=True)
            p = TMP / f"aktivitas-{uuid.uuid4().hex[:8]}-{file[0]}"
            p.write_bytes(file[2])
            path, kind = str(p), file[1]
        db.x("INSERT INTO activity(at,who,via,title,given,got,file,kind) VALUES(?,?,?,?,?,?,?,?)", at, who, via, title, given, got, path, kind)
        n += 1


def lines(r: dict, n: int = 1) -> str:
    out = [f"{time.strftime('%H:%M:%S', time.localtime(r['at']))} {r['title']}" + (f" ({n} kali)" if n > 1 else "")]
    pad = lambda label, v: f"{label}: " + v.replace("\n", "\n   ")
    out += [pad("   Masukan", r["given"])] if r["given"] else []
    out += [pad("   Hasil", r["got"])] if r["got"] else []
    return "\n".join(out)


def send_waiting() -> int:
    """Gabungkan catatan yang menunggu menjadi sesedikit mungkin pesan. Urutannya dijaga."""
    rows = db.q("SELECT * FROM activity ORDER BY id LIMIT 200")
    groups: list[tuple[str, list]] = []
    for r in rows:
        head = f"🧾 {r['who']} · {r['via']}"
        if r["file"]:
            groups.append((head, [[r, 1]]))
            continue
        if not groups or groups[-1][0] != head or groups[-1][1][-1][0]["file"]:
            groups.append((head, []))
        g = groups[-1][1]
        if g and all(g[-1][0][k] == r[k] for k in ("title", "given", "got")):
            g[-1][1] += 1
        else:
            g.append([r, 1])
    for head, items in groups:
        text = head
        for r, n in items:
            part = lines(r, n)
            if len(text) + len(part) > 3400:
                alerts.send(text, only="telegram")
                text = head
            text += "\n" + part
        f = items[0][0]
        if f["file"] and len(text) > 950:      # keterangan foto di Telegram paling panjang 1024 huruf
            alerts.send(text, only="telegram")
            text = head + "\n" + f["title"]
        alerts.send(text, f["file"], f["kind"], only="telegram")
    if rows:
        db.x("DELETE FROM activity WHERE id<=?", rows[-1]["id"])
    return len(rows)


def loop(stop: threading.Event):
    """Ditunggu tiga detik tenang, paling lama sepuluh detik, supaya tekanan beruntun jadi satu pesan."""
    last = time.time()
    while not stop.is_set():
        if drain(wait=1):
            last = time.time()
        r = db.one("SELECT min(at) at, count(*) n, min(id) id FROM activity")
        if r["n"] and (time.time() - last > 3 or time.time() - r["at"] > 10):
            send_waiting()
    drain()
