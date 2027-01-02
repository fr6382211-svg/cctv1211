"""Kamera: satu koneksi lewat go2rtc, pembaca gambar, pencari kamera di jaringan, gerak (ONVIF), lampu, dan speaker."""
from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import io
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile
from xml.sax.saxutils import escape, unescape

from .core import DATA, HOME, NO_WINDOW, TMP, WINDOWS, atomic_write, blur_zones, cfg, find_tool, log, mask, run
from .store import db

STREAM = "kamera"
RTC_PORT = int(os.getenv("SATPAM_RTC_PORT") or 8555)
API_PORT = int(os.getenv("SATPAM_GO2RTC_API") or 1984)
RTSP_PORT = int(os.getenv("SATPAM_GO2RTC_RTSP") or 8554)
PATHS = ("/h264_stream", "/h264/ch1/main/av_stream", "/Streaming/Channels/101", "/live", "/stream1")
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # alamat lokal jangan lewat proxy


def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return ""


def split_rtsp(url: str) -> dict | None:
    try:
        u = urllib.parse.urlsplit(url or "")
        if u.scheme not in ("rtsp", "rtsps") or not u.hostname:
            return None
        return {"host": u.hostname, "port": u.port or 554, "user": urllib.parse.unquote(u.username or ""),
                "password": urllib.parse.unquote(u.password or ""), "path": (u.path or "/") + (f"?{u.query}" if u.query else "")}
    except ValueError:
        return None


def make_rtsp(host: str, password: str, user: str = "admin", port: int = 554, path: str = PATHS[0]) -> str:
    q = lambda s: urllib.parse.quote(s, safe="")
    return f"rtsp://{q(user)}:{q(password)}@{host}:{port}{path}"


def tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe(url: str, timeout: float = 3) -> tuple[bool, str]:
    """Tanya kamera langsung (RTSP DESCRIBE) apakah alamat dan passwordnya benar."""
    i = split_rtsp(url)
    if not i:
        return False, "Alamat RTSP tidak valid"
    uri = f"rtsp://{i['host']}:{i['port']}{i['path']}"
    md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
    try:
        with socket.create_connection((i["host"], i["port"]), timeout=timeout) as s:
            s.settimeout(timeout)
            auth = ""
            for seq in (1, 2):
                s.sendall(f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: {seq}\r\nAccept: application/sdp\r\n{auth}\r\n".encode())
                head = s.recv(4096).decode("latin-1")
                m = re.match(r"RTSP/1\.\d (\d+)", head)
                code = int(m[1]) if m else 0
                if code == 200:
                    return True, "OK"
                if code != 401 or seq == 2:
                    return False, {401: "Password kamera salah", 404: "Alamat gambar tidak dikenal kamera"}.get(code, f"Kamera menjawab kode {code}")
                realm, nonce = re.search(r'realm="([^"]*)"', head), re.search(r'nonce="([^"]*)"', head)
                if realm and nonce:
                    ha1 = md5(f"{i['user']}:{realm[1]}:{i['password']}")
                    resp = md5(f"{ha1}:{nonce[1]}:{md5('DESCRIBE:' + uri)}")
                    auth = f'Authorization: Digest username="{i["user"]}", realm="{realm[1]}", nonce="{nonce[1]}", uri="{uri}", response="{resp}"\r\n'
                else:
                    auth = "Authorization: Basic " + base64.b64encode(f"{i['user']}:{i['password']}".encode()).decode() + "\r\n"
    except OSError as e:
        return False, f"Kamera tidak menjawab ({e.__class__.__name__})"
    return False, "Kamera tidak menjawab"


def scan_lan(port: int = 554, near: str = "") -> list[str]:
    """Cari semua perangkat di jaringan rumah yang membuka port video."""
    me = lan_ip()
    nets = []
    for h in (near, me):
        m = re.match(r"(10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\..*", h or "")
        if m and h.rsplit(".", 1)[0] not in nets:
            nets.append(h.rsplit(".", 1)[0])
    hosts = [f"{n}.{i}" for n in nets for i in range(1, 255) if f"{n}.{i}" != me]
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        return [h for h, ok in zip(hosts, ex.map(lambda h: tcp_open(h, port, 0.6), hosts)) if ok]


def mac_of(ip: str) -> str:
    try:
        out = run(["arp", "-a", ip] if WINDOWS else ["arp", "-n", ip], timeout=5).stdout.decode(errors="ignore")
        m = re.search(r"([0-9a-fA-F]{2}[-:]){5}[0-9a-fA-F]{2}", out)
        return m[0].replace("-", ":").upper() if m else ""
    except Exception:
        return ""


def download_release(repo: str, asset: str, want_exe: str) -> str:
    """Unduh program bantu dari rilis resmi GitHub dan cocokkan sidik SHA-256 yang diumumkan GitHub."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers={"User-Agent": "satpam"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rel = json.load(r)
    a = next(x for x in rel["assets"] if x["name"] == asset)
    with urllib.request.urlopen(urllib.request.Request(a["browser_download_url"], headers={"User-Agent": "satpam"}), timeout=180) as r:
        raw = r.read()
    digest = str(a.get("digest") or "")
    if len(raw) != a["size"] or (digest.startswith("sha256:") and hashlib.sha256(raw).hexdigest() != digest[7:]):
        raise OSError(f"Unduhan {asset} rusak")
    if asset.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(next(n for n in z.namelist() if n.lower().endswith(".exe")))
    atomic_write(DATA / want_exe, raw)
    log.info("%s terpasang", want_exe)
    return str(DATA / want_exe)


class Hub:
    """go2rtc: satu-satunya yang membuka koneksi ke kamera. API-nya dikunci password acak."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.password = secrets.token_urlsafe(18)
        self._lock = threading.RLock()
        self._cache = (0.0, {})
        self._retry = 0.0
        self.error = ""

    @property
    def rtsp(self) -> str:
        return f"rtsp://satpam:{self.password}@127.0.0.1:{RTSP_PORT}/{STREAM}"

    def _call(self, path: str, method="GET", data: bytes | None = None, timeout=6, **q):
        url = f"http://127.0.0.1:{API_PORT}/api/{path}" + (f"?{urllib.parse.urlencode(q)}" if q else "")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Basic " + base64.b64encode(f"satpam:{self.password}".encode()).decode())
        if path == "webrtc":
            req.add_header("Content-Type", "application/sdp")
        with _direct.open(req, timeout=timeout) as r:
            return r.read()

    def up(self) -> bool:
        return bool(self.proc and self.proc.poll() is None and tcp_open("127.0.0.1", API_PORT, 1))

    def start(self) -> bool:
        with self._lock:
            if self.proc and self.proc.poll() is None:
                return True
            exe = find_tool("go2rtc")
            if not exe and WINDOWS and time.time() > self._retry:
                self._retry = time.time() + 300
                try:
                    exe = download_release("AlexxIT/go2rtc", "go2rtc_win64.zip", "go2rtc.exe")
                except Exception as e:
                    self.error = f"go2rtc belum bisa diunduh: {e}"
            if not exe:
                self.error = self.error or "go2rtc belum terpasang"
                return False
            ff, ip, src = find_tool("ffmpeg"), lan_ip(), cfg.rtsp_url
            j = json.dumps
            conf = [
                "api:", f'  listen: "127.0.0.1:{API_PORT}"', "  username: satpam", f"  password: {j(self.password)}", "  local_auth: true",
                "rtsp:", f'  listen: "127.0.0.1:{RTSP_PORT}"', "  username: satpam", f"  password: {j(self.password)}",
                "webrtc:", f'  listen: ":{RTC_PORT}"', "  candidates:", *([f'    - "{ip}:{RTC_PORT}"'] if ip else []), f'    - "stun:{RTC_PORT}"',
                "log:", "  level: warn", "ffmpeg:", *([f"  bin: {j(ff.replace(chr(92), '/'))}"] if ff else []),
                '  suara: "-c:a libopus -ar 48000 -ac 1 -b:a 48k -application voip -af highpass=f=120,lowpass=f=7000,afftdn=nf=-25,alimiter=limit=0.95"',
                "streams:",
                *([f"  {STREAM}:", f"    - {j(src)}", *([f'    - "ffmpeg:{STREAM}#audio=suara"'] if ff else [])] if src else ["  {}"]),
            ]
            path = DATA / "go2rtc.yaml"
            atomic_write(path, "\n".join(conf).encode())
            self.proc = subprocess.Popen([exe, "-config", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
            for _ in range(40):
                if self.proc.poll() is not None:
                    self.error = "go2rtc berhenti saat dinyalakan (port mungkin dipakai program lain)"
                    return False
                if tcp_open("127.0.0.1", API_PORT, 0.3):
                    self.error = ""
                    return True
                time.sleep(0.2)
            return False

    def stop(self):
        with self._lock:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(5)
            self.proc = None

    def restart(self):
        with self._lock:
            self.stop()
            self._cache = (0.0, {})
            self.start()

    def info(self) -> dict:
        """Codec gambar/suara dan apakah kamera punya speaker."""
        if time.time() - self._cache[0] > 4:
            d = {"video": "", "audio": False, "speaker": False, "viewers": 0}
            try:
                s = json.loads(self._call("streams", timeout=3)).get(STREAM) or {}
                for p in s.get("producers") or []:
                    for m in p.get("medias") or []:
                        m = str(m).lower()
                        if m.startswith("video") and not d["video"]:
                            d["video"] = "h265" if "h265" in m or "hevc" in m else "h264" if "h264" in m else m[:40]
                        if m.startswith("audio"):
                            d["audio"] |= "recvonly" in m
                            d["speaker"] |= "sendonly" in m
                d["viewers"] = len(s.get("consumers") or [])
            except Exception:
                pass
            self._cache = (time.time(), d)
        return self._cache[1]

    def photo(self) -> bytes:
        if any(z["type"] == "samar" for z in cfg.zones):
            return reader.jpeg()
        try:
            return self._call("frame.jpeg", src=STREAM, timeout=8)
        except Exception:
            return reader.jpeg()

    def webrtc(self, offer: str) -> str:
        return self._call("webrtc", "POST", offer.encode(), timeout=12, src=STREAM).decode()

    def mp4(self, audio: bool):
        """Siaran fMP4 tanpa akhir untuk HP di luar rumah, yang tidak bisa disambungi WebRTC."""
        q = urllib.parse.urlencode({"src": STREAM, "video": "h264", **({"audio": "opus"} if audio else {})})
        req = urllib.request.Request(f"http://127.0.0.1:{API_PORT}/api/stream.mp4?{q}")
        req.add_header("Authorization", "Basic " + base64.b64encode(f"satpam:{self.password}".encode()).decode())
        return _direct.open(req, timeout=15)

    def play(self, url: str) -> tuple[bool, str]:
        """Putar suara di speaker kamera. url harus alamat lokal tanpa spasi."""
        err = ""
        for codec in ("pcmu", "pcma", "aac"):
            try:
                self._call("streams", "POST", b"", timeout=10, dst=STREAM, src=f"ffmpeg:{url}#audio={codec}#input=file")
                return True, "Diputar di speaker kamera"
            except urllib.error.HTTPError as e:
                err = e.read().decode(errors="ignore")[:120] or str(e)
            except Exception as e:
                err = str(e)[:120]
        return False, f"Speaker kamera menolak: {mask(err)}"

    def hush(self):
        try:
            self._call("streams", "POST", b"", timeout=4, dst=STREAM, src="")
        except Exception:
            pass


class Reader:
    """Mengubah video menjadi gambar untuk pendeteksi. Dibaca lewat ffmpeg terpisah supaya macetnya kamera
    tidak pernah ikut memacetkan server."""
    W, H, FPS = 1280, 720, 8

    def __init__(self):
        self.frame = None
        self.ts = 0.0
        self.seq = 0
        self.cond = threading.Condition()
        self.proc: subprocess.Popen | None = None
        self.error = ""
        self._jpeg = (0, b"")
        self._jl = threading.Lock()

    def online(self) -> bool:
        return abs(time.time() - self.ts) < 12      # abs: jam laptop yang dimundurkan tidak boleh membuat kamera mati tampak hidup

    def jpeg(self, max_w: int = 0) -> bytes:
        import cv2
        with self._jl:
            if self.frame is None:
                return b""
            if self._jpeg[0] != self.seq or max_w:
                f = blur_zones(self.frame)
                if max_w and max_w < self.W:
                    f = cv2.resize(f, (max_w, max_w * self.H // self.W))
                b = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 78])[1].tobytes()
                if max_w:
                    return b
                self._jpeg = (self.seq, b)
            return self._jpeg[1]

    def wait(self, seq: int, timeout: float = 5) -> int:
        with self.cond:
            self.cond.wait_for(lambda: self.seq != seq, timeout)
            return self.seq

    def loop(self, stop: threading.Event):
        import numpy as np
        size = self.W * self.H * 3
        pause = 2.0
        while not stop.is_set():
            ff = find_tool("ffmpeg")
            if not ff or not cfg.rtsp_url or not hub.up():
                self.error = "ffmpeg belum terpasang" if not ff else "Kamera belum diatur" if not cfg.rtsp_url else "Mesin video belum menyala"
                stop.wait(3)
                continue
            vf = f"fps={self.FPS},scale={self.W}:{self.H}:force_original_aspect_ratio=decrease,pad={self.W}:{self.H}:(ow-iw)/2:(oh-ih)/2"
            p = self.proc = subprocess.Popen(
                [ff, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay", "-rtsp_transport", "tcp", "-i", hub.rtsp, "-an", "-vf", vf,
                 "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW, bufsize=size)
            threading.Thread(target=self._errors, args=(p,), daemon=True).start()
            began, fresh = time.time(), [time.monotonic()]      # bukan jam dinding, yang bisa dibetulkan mundur

            def guard(p=p, fresh=fresh):  # pembacaan pipa bisa menunggu selamanya; penjaga ini yang memutusnya
                while p.poll() is None and not stop.is_set():
                    if time.monotonic() - fresh[0] > 20:
                        p.kill()
                        return
                    time.sleep(1)
                if stop.is_set() and p.poll() is None:
                    p.kill()
            threading.Thread(target=guard, daemon=True).start()
            while True:
                buf = p.stdout.read(size)
                if len(buf) < size:
                    break
                with self.cond:
                    self.frame = np.frombuffer(buf, np.uint8).reshape(self.H, self.W, 3)
                    self.ts, fresh[0] = time.time(), time.monotonic()
                    self.seq += 1
                    self.error = ""
                    self.cond.notify_all()
            p.kill()
            p.wait()
            pause = 2.0 if time.time() - began > 30 else min(20, pause * 1.6)
            stop.wait(pause)

    def _errors(self, p):
        for line in p.stderr:
            if line.strip():
                self.error = mask(line.decode(errors="ignore").strip())[:200]


class Keeper:
    """Penjaga sambungan: menyalakan lagi go2rtc, dan mencari kamera bila alamat IP-nya berubah."""

    def __init__(self):
        self.state = "memulai"
        self.detail = ""
        self.lost_since = 0.0
        self._busy = threading.Lock()
        self._misses = 0
        self.ip, self._seen_ip = "", ""

    def sick(self) -> bool:
        """Mesin video dimulai ulang bila mati, atau lima kali berturut-turut tidak menjawab. Sekali telat di laptop lambat itu biasa."""
        if hub.up():
            self._misses = 0
            return False
        self._misses += 1
        if hub.proc and hub.proc.poll() is None and self._misses < 5:
            return False
        self._misses = 0
        return True

    def moved(self, now_ip: str) -> bool:
        """Alamat laptop berubah dan sudah tetap. Alamat yang berganti sesaat tidak memutus siaran dan rekaman."""
        steady, self._seen_ip = now_ip and now_ip == self._seen_ip, now_ip
        if not steady or now_ip == self.ip:
            return False
        self.ip = now_ip
        return True

    def loop(self, stop: threading.Event):
        from . import alerts
        self.ip = lan_ip()
        told, next_hunt, wait, closed = False, 0.0, 30, cfg.mode == "privasi"
        while not stop.wait(3):
            if (cfg.mode == "privasi") != closed:
                closed = not closed
                if closed:
                    hub.restart()  # putuskan HP yang masih menonton siaran langsung
            if not cfg.rtsp_url:
                self.state = "belum diatur"
                continue
            if self.sick():
                hub.restart()
            if self.moved(lan_ip()):
                hub.restart()  # alamat laptop berubah: siaran langsung perlu alamat baru
            if reader.online():
                if told:
                    menit = max(1, round((time.time() - self.lost_since) / 60))
                    alerts.send("✅ Kamera tersambung lagi setelah " + f"{menit} menit.")
                    db.add_event("sistem", "Kamera tersambung lagi")
                self.state, self.detail, self.lost_since, told, wait, next_hunt = "tersambung", "", 0.0, False, 30, 0.0
                if not db.meta("cam_mac"):
                    i = split_rtsp(cfg.rtsp_url)
                    db.set_meta("cam_mac", mac_of(i["host"]) or "-" if i else "-")
                continue
            self.lost_since = self.lost_since or time.time()
            self.state = "terputus"
            gone = time.time() - self.lost_since
            if gone > 90 and not told:
                told = True
                alerts.send("⚠️ Kamera terputus. Saya terus mencoba menyambung dan mencari alamat barunya.", level="waspada")
                db.add_event("sistem", "Kamera terputus", "waspada")
            if gone > 20 and time.time() > next_hunt:
                self.hunt()
                next_hunt, wait = time.time() + wait, min(600, wait * 2)

    def hunt(self) -> tuple[bool, str]:
        if not self._busy.acquire(blocking=False):
            return False, "Pencarian sedang berjalan"
        try:
            i = split_rtsp(cfg.rtsp_url)
            if not i:
                return False, "Alamat kamera belum diisi"
            ok, why = probe(cfg.rtsp_url)
            if ok:
                hub.restart()
                self.detail = "Kamera menjawab, sambungan dimulai ulang"
                return True, self.detail
            self.detail = why
            if why == "Password kamera salah":
                return False, why
            mac = db.meta("cam_mac")
            hosts = [h for h in scan_lan(i["port"], i["host"]) if h != i["host"]]
            hosts.sort(key=lambda h: mac_of(h) != mac)  # kamera yang dikenal dicoba lebih dulu
            for h in hosts:
                url = make_rtsp(h, i["password"], i["user"], i["port"], i["path"])
                if probe(url)[0]:
                    cfg.update({"rtsp_url": url})
                    self.detail = f"Kamera ditemukan di alamat baru {h}"
                    log.info(self.detail)
                    return True, self.detail
            return False, why
        finally:
            self._busy.release()


# --------------------------------------------------------------------------- gerak kamera (ONVIF)
class Ptz:
    PORTS = (80, 8000, 8080, 8899, 2020, 5000)
    DIRS = {"kiri": (-1, 0, 0), "kanan": (1, 0, 0), "atas": (0, 1, 0), "bawah": (0, -1, 0), "dekat": (0, 0, 1), "jauh": (0, 0, -1)}

    def __init__(self):
        self._ep: dict = {}
        self._move = threading.Lock()
        self._halt = threading.Event()
        self._until = 0.0
        self.followed = 0.0   # lama mengikuti orang pada putaran terakhir
        self.turns = 0        # bertambah tiap kamera bergerak: gambar sebelum dan sesudahnya tidak bisa dibandingkan

    @property
    def at(self) -> str:
        """Arah kamera: utama, p<nomor posisi>, atau lain. Gerakan dari aplikasi EZVIZ tidak terlihat di sini."""
        return db.meta("arah_kamera") or "utama"

    @at.setter
    def at(self, v: str):
        self.turns += 1
        db.set_meta("arah_kamera", v)

    @property
    def moving(self) -> bool:
        return time.time() < self._until

    def _hold(self, sec: float):
        self._until = max(self._until, time.time() + sec)

    @staticmethod
    def _soap(url, body, user, password, timeout=4) -> str:
        nonce, now = os.urandom(16), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        dig = base64.b64encode(hashlib.sha1(nonce + (now + password).encode()).digest()).decode()
        ns = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
        xml = ('<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
               'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
               f'xmlns:tt="http://www.onvif.org/ver10/schema"><s:Header><Security s:mustUnderstand="1" xmlns="{ns}wssecurity-secext-1.0.xsd">'
               f'<UsernameToken><Username>{escape(user)}</Username><Password Type="{ns}username-token-profile-1.0#PasswordDigest">{dig}</Password>'
               f'<Nonce EncodingType="{ns}soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce>'
               f'<Created xmlns="{ns}wssecurity-utility-1.0.xsd">{now}</Created></UsernameToken></Security></s:Header><s:Body>{body}</s:Body></s:Envelope>')
        req = urllib.request.Request(url, xml.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
        with _direct.open(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")

    def _endpoint(self) -> dict:
        i = split_rtsp(cfg.rtsp_url)
        if not i:
            raise RuntimeError("Kamera belum diatur")
        sig = (i["host"], i["user"], i["password"])
        if self._ep.get("sig") == sig and time.time() - self._ep["at"] < (900 if self._ep.get("url") else 30):
            if not self._ep.get("url"):
                raise RuntimeError(self._ep["error"])
            return self._ep
        err = "ONVIF kamera belum aktif. Nyalakan di aplikasi EZVIZ bila tersedia."
        for port in self.PORTS:
            if not tcp_open(i["host"], port, 0.6):
                continue
            for media, ptzp in (("media_service", "ptz_service"), ("Media", "PTZ")):
                try:
                    x = self._soap(f"http://{i['host']}:{port}/onvif/{media}", "<trt:GetProfiles/>", i["user"], i["password"])
                    m = re.search(r'Profiles\b[^>]*\btoken="([^"]+)"', x)
                    if m:
                        self._ep = {"sig": sig, "at": time.time(), "url": f"http://{i['host']}:{port}/onvif/{ptzp}", "profile": escape(unescape(m[1])), "u": i["user"], "p": i["password"]}
                        return self._ep
                except urllib.error.HTTPError as e:
                    err = "Password ONVIF ditolak kamera" if e.code in (400, 401) else err
                except Exception:
                    pass
        self._ep = {"sig": sig, "at": time.time(), "url": "", "error": err}
        raise RuntimeError(err)

    def _cmd(self, name: str, inner: str = "") -> str:
        ep = self._endpoint()
        try:
            return self._soap(ep["url"], f"<tptz:{name}><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken>{inner}</tptz:{name}>", ep["u"], ep["p"])
        except Exception as e:
            self._ep = {}
            raise RuntimeError(f"Kamera menolak perintah gerak ({e.__class__.__name__})") from e

    def _stop_cmd(self):
        self._cmd("Stop", "<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom>")

    def stop(self):
        self._halt.set()
        self.turns += 1       # putaran otomatis yang sedang berjalan ikut berhenti
        self._stop_cmd()

    def move(self, direction: str, seconds: float | None = None):
        if direction not in self.DIRS:
            raise RuntimeError("Arah tidak dikenal")
        if not self._move.acquire(timeout=6):
            raise RuntimeError("Kamera masih bergerak")
        try:
            self._halt.clear()
            sec = min(8.0, max(0.1, seconds or cfg.ptz_step))
            x, y, z = (v * cfg.ptz_speed for v in self.DIRS[direction])
            self._hold(sec + 4)
            self.at = "lain"
            vel = f'<tt:Zoom x="{z:.2f}"/>' if z else f'<tt:PanTilt x="{x:.2f}" y="{y:.2f}"/>'
            self._cmd("ContinuousMove", f"<tptz:Velocity>{vel}</tptz:Velocity>")
            try:
                self._halt.wait(sec)
            finally:
                for attempt in range(3):  # jangan sampai kamera berputar terus karena satu paket hilang
                    try:
                        self._stop_cmd()
                        break
                    except RuntimeError:
                        if attempt == 2:
                            raise
            self._hold(3)
        finally:
            self._move.release()

    def save(self, name: str, home: bool = False) -> dict:
        name = re.sub(r"[<>&\"']", "", name).strip()[:32]
        if not name:
            raise RuntimeError("Nama posisi kosong")
        old = db.one("SELECT * FROM presets WHERE name=?", name)
        x = self._cmd("SetPreset", f"<tptz:PresetName>{name}</tptz:PresetName>" + (f"<tptz:PresetToken>{escape(old['token'])}</tptz:PresetToken>" if old else ""))
        m = re.search(r"PresetToken[^>]*>([^<]+)<", x)
        tok = unescape(m[1].strip()) if m else (old or {}).get("token", "")
        if not tok:
            raise RuntimeError("Kamera tidak menyimpan posisi ini")
        if home:
            db.x("UPDATE presets SET home=0")
        db.x("INSERT INTO presets(name,token,home) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET token=excluded.token, home=max(home,excluded.home)", name, tok, int(home))
        p = db.one("SELECT * FROM presets WHERE name=?", name)
        self.at = "utama" if p["home"] else f"p{p['id']}"
        return p

    def goto(self, pid: int | None = None) -> dict:
        p = db.one("SELECT * FROM presets WHERE id=?", pid) if pid else db.one("SELECT * FROM presets WHERE home=1")
        if not p:
            raise RuntimeError("Posisi belum disimpan")
        self._hold(8)
        self._cmd("GotoPreset", f"<tptz:PresetToken>{escape(p['token'])}</tptz:PresetToken>")
        self.at = "utama" if p["home"] else f"p{p['id']}"
        return p

    def remove(self, pid: int):
        p = db.one("SELECT * FROM presets WHERE id=?", pid)
        if p:
            try:
                self._cmd("RemovePreset", f"<tptz:PresetToken>{escape(p['token'])}</tptz:PresetToken>")
            except RuntimeError:
                pass
            db.x("DELETE FROM presets WHERE id=?", pid)

    def patrol(self, look=None, follow: float = 60) -> tuple[bool, str]:
        """Sapu kiri, kanan, lalu kembali ke posisi utama. Tanpa posisi utama, tempat semula ditandai dulu di kamera.
        look: mengembalikan letak mendatar orang di gambar (0 sampai 1) atau None. Bila ada orang, kamera berhenti dan mengikutinya."""
        t, token, was, net, mine = cfg.patrol_turn, "", self.at, 0.0, 0
        self.followed = 0.0
        home = db.one("SELECT 1 FROM presets WHERE home=1")

        def go(side: str, sec: float):
            nonlocal net, mine
            if self.turns != mine:      # orang menggerakkan kamera dari aplikasi: putaran mengalah
                raise InterruptedError
            sec = min(8.0, max(0.1, sec))
            mine += 1
            self.move(side, sec)
            net += sec if side == "kanan" else -sec

        def settle():
            while self.moving:
                time.sleep(.1)

        def chase():
            began, lost, bad, before = time.time(), 0, 0, None
            while time.time() - began < follow and lost < 2:
                settle()
                x = look()
                if self.turns != mine:
                    raise InterruptedError
                if x is None:
                    lost += 1
                    continue
                lost, self.followed = 0, max(1.0, time.time() - began)
                off = x - .5
                if before is not None:
                    bad = bad + 1 if off * before > 0 and abs(off) > abs(before) + .05 else 0
                    before = None
                side = "kanan" if off > 0 else "kiri"
                if abs(off) > .18 and bad < 2 and abs(net + (t if off > 0 else -t) * .4) < t * 1.6:
                    before = off
                    go(side, max(.15, t * abs(off) * .8))
                else:
                    time.sleep(.5)

        try:
            if not home:
                old = db.meta("posisi_semula")
                try:
                    x = self._cmd("SetPreset", "<tptz:PresetName>semula</tptz:PresetName>" + (f"<tptz:PresetToken>{escape(old)}</tptz:PresetToken>" if old else ""))
                    m = re.search(r"PresetToken[^>]*>([^<]+)<", x)
                    token = unescape(m[1].strip()) if m else old
                    db.set_meta("posisi_semula", token)
                except RuntimeError:
                    db.set_meta("posisi_semula", "")
            mine = self.turns
            if look:
                for side in ("kiri", "kiri", "kanan", "kanan", "kanan", "kanan"):
                    go(side, t / 2)
                    settle()
                    if not self.followed and look() is not None:
                        chase()
                        if self.followed:
                            break     # sesudah mengikuti orang, kamera pulang dulu
            else:
                for side, sec in (("kiri", t), ("kanan", t * 2)):
                    go(side, sec)
                    time.sleep(1.5)
            if self.turns != mine:
                raise InterruptedError
            if home:
                self.goto()
                time.sleep(4)
            elif token:
                self._hold(8)
                self._cmd("GotoPreset", f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>")
                time.sleep(4)
                self.at = was
            else:
                if abs(net) > .05:
                    self.move("kiri" if net > 0 else "kanan", abs(net))
                time.sleep(1.5)
                self.at = was
            return True, "Putaran selesai"
        except InterruptedError:
            return False, "Putaran dihentikan karena kamera digerakkan orang"
        except Exception as e:
            if not isinstance(e, RuntimeError):
                log.exception("Putaran kamera gagal")
            for attempt in range(3) if net else ():      # gagal di tengah jalan: jangan tinggalkan kamera menghadap ke samping
                try:
                    if home:
                        self.goto()
                    elif token:
                        self._cmd("GotoPreset", f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>")
                        self.at = was
                    else:
                        self.move("kiri" if net > 0 else "kanan", abs(net))
                        self.at = was
                    break
                except Exception:
                    time.sleep(2)
            return False, str(e) if isinstance(e, RuntimeError) else "Putaran gagal di tengah jalan"


# --------------------------------------------------------------------------- lampu
class Ezviz:
    """Akun EZVIZ (opsional, paket pyezvizapi) untuk lampu kamera."""

    def __init__(self):
        self._c = None
        self._sig = None
        self._lock = threading.Lock()
        self._block = 0.0

    def quiet(self) -> tuple[bool, str]:
        """Matikan bunyi TIT bawaan kamera saat ia mendeteksi gerakan. Login dan nomor serinya dipinjam dari perintah lampu."""
        def go(c, serial, switches):
            done = False
            fn = getattr(c, "alarm_sound", None)
            if callable(fn):
                try:
                    fn(serial, 0, 0)
                    done = True
                except Exception:
                    pass
            for name in ("SOUND", "ALARM_SOUND"):
                sw = getattr(switches, name, None)
                if sw is not None and not done:
                    try:
                        c.switch_status(serial, sw.value, 0)
                        done = True
                    except Exception:
                        pass
            return done, "Bunyi TIT kamera dimatikan" if done else "Kamera ini tidak bisa disenyapkan lewat akun EZVIZ"
        return self._with(go)

    def light(self, on: bool) -> tuple[bool, str]:
        def go(c, serial, switches):
            err = "Kamera ini tidak punya lampu"
            for name in ("ALARM_LIGHT", "LIGHT"):
                sw = getattr(switches, name, None)
                if sw is None:
                    continue
                try:
                    c.switch_status(serial, sw.value, int(on))
                    return True, "Lampu " + ("menyala" if on else "mati")
                except Exception as e:
                    err = str(e)[:100]
            return False, err
        return self._with(go)

    def _with(self, go) -> tuple[bool, str]:
        if not (cfg.ezviz_account and cfg.ezviz_password):
            return False, "Akun EZVIZ belum diisi"
        with self._lock:
            if time.time() < self._block:
                return False, "EZVIZ menolak login, dicoba lagi nanti"
            try:
                from pyezvizapi import EzvizClient
                from pyezvizapi.constants import DeviceSwitchType
            except ImportError:
                return False, "Paket EZVIZ belum terpasang"
            sig = (cfg.ezviz_account, cfg.ezviz_password, cfg.ezviz_region)
            try:
                if self._c is None or self._sig != sig:
                    c = EzvizClient(cfg.ezviz_account, cfg.ezviz_password, cfg.ezviz_region)
                    c.login()
                    self._c, self._sig = c, sig
                serial = cfg.ezviz_serial.upper() or next(iter(self._c.load_devices() or {}), "")
                if not serial:
                    return False, "Tidak ada kamera di akun EZVIZ"
                return go(self._c, serial, DeviceSwitchType)
            except Exception as e:
                self._c = None
                self._block = time.time() + 120  # login berulang bisa mengunci akun
                if "mfa" in type(e).__name__.lower() or "verification" in str(e).lower():
                    return False, "EZVIZ meminta kode verifikasi. Matikan verifikasi dua langkah di aplikasi EZVIZ."
                return False, f"EZVIZ: {str(e)[:100]}"


def light(on: bool) -> tuple[bool, str]:
    ok, msg = ezviz.light(on)
    i = split_rtsp(cfg.rtsp_url)
    if ok or not i:
        return ok, msg
    body = (f'<SupplementLight><supplementLightMode>{"colorVuWhiteLight" if on else "close"}</supplementLightMode>'
            f'<whiteLightBrightness>{100 if on else 0}</whiteLightBrightness></SupplementLight>').encode()
    for port in (80, 8080):
        if not tcp_open(i["host"], port):
            continue
        pw = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        base = f"http://{i['host']}:{port}"
        pw.add_password(None, base, i["user"], i["password"])
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPDigestAuthHandler(pw))
        for path in ("/ISAPI/Image/channels/1/supplementLight", "/ISAPI/System/Video/inputs/channels/1/supplementLight"):
            try:
                with op.open(urllib.request.Request(base + path, body, {"Content-Type": "application/xml"}, method="PUT"), timeout=4):
                    return True, "Lampu " + ("menyala" if on else "mati")
            except Exception:
                continue
    return False, msg


# --------------------------------------------------------------------------- suara ke kamera
_sounds: dict[str, bytes] = {}


def sound(key: str) -> bytes | None:
    return _sounds.get(key)


def publish_sound(raw: bytes) -> str:
    key = secrets.token_urlsafe(16)
    if len(_sounds) > 8:
        _sounds.pop(next(iter(_sounds)))
    _sounds[key] = raw
    from .server import console_port
    return f"http://127.0.0.1:{console_port()}/suara/{key}.wav"


def to_wav(raw: bytes, max_sec: int = 30) -> bytes:
    """Ubah rekaman apa pun (webm, ogg, mp3) menjadi WAV 8 kHz yang dipahami kamera."""
    ff = find_tool("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg belum terpasang")
    src, dst = TMP / f"bicara-{secrets.token_hex(6)}", TMP / f"bicara-{secrets.token_hex(6)}.wav"
    try:
        src.write_bytes(raw)
        r = run([ff, "-y", "-loglevel", "error", "-i", src, "-t", max_sec, "-vn", "-af", "highpass=f=150,volume=1.8,alimiter=limit=0.95",
                 "-ar", 8000, "-ac", 1, "-c:a", "pcm_s16le", dst], timeout=40)
        if r.returncode or not dst.is_file() or dst.stat().st_size < 1000:
            raise RuntimeError("Suara tidak bisa dibaca")
        return dst.read_bytes()
    finally:
        src.unlink(missing_ok=True)
        dst.unlink(missing_ok=True)


def siren_wav(seconds: int) -> bytes:
    """Suara sirine: memakai siren_custom.mp3 milikmu bila ada, kalau tidak dibuat sendiri."""
    import numpy as np
    pcm = b""
    custom = HOME / "v10" / "backend" / "assets" / "siren_custom.mp3"
    if custom.is_file():
        try:
            with wave.open(io.BytesIO(to_wav(custom.read_bytes(), 60))) as w:
                pcm = w.readframes(w.getnframes())
        except Exception as e:
            log.warning("Sirine buatan dipakai: %s", e)
    if not pcm:
        t = np.arange(8000 * 2) / 8000
        f = 900 + 500 * np.sin(2 * np.pi * 0.5 * t * 2)
        pcm = (np.sign(np.sin(2 * np.pi * np.cumsum(f) / 8000)) * 26000).astype("<i2").tobytes()
    need = seconds * 16000
    pcm = (pcm * (need // len(pcm) + 1))[:need]
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(pcm)
    return out.getvalue()


hub, reader, keeper, ptz, ezviz = Hub(), Reader(), Keeper(), Ptz(), Ezviz()
