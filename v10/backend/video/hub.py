"""Pusat Video go2rtc Single-Connection Hub (CCTV Satpam v10).
SATU-SATUNYA proses yang membuka koneksi RTSP ke kamera EZVIZ!
Perekam 24 jam, Detektor YOLO, dan Live View WebRTC semuanya menarik video dari
127.0.0.1:{GO2RTC_RTSP_PORT} / 127.0.0.1:{GO2RTC_API_PORT} sehingga kamera EZVIZ
tidak pernah kehabisan slot RTSP dan tidak putus-sambung."""
from __future__ import annotations

import io
import json
import pathlib
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from ..settings import BASE_DIR, cfg, find_ffmpeg


def _detect_lan_ip() -> str:
    """Deteksi IP LAN host agar ICE candidate WebRTC go2rtc bisa dijangkau HP di Wi-Fi."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.4)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return ""


class VideoHub:
    def __init__(self, stream_name: str = "cam_main"):
        self.stream_name = stream_name
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._source_url = ""
        self._streams_cache: dict = {}
        self._streams_cache_ts = 0.0
        self._wanted = False

    def find_binary(self) -> str:
        found = shutil.which("go2rtc")
        if found:
            return found
        for p in (BASE_DIR / "go2rtc.exe", BASE_DIR / "go2rtc", cfg.DATA_DIR / "go2rtc.exe"):
            if p.is_file():
                return str(p)
        return ""

    def ensure_binary(self) -> str:
        """Unduh go2rtc.exe otomatis lewat Python (tanpa PowerShell) jika belum ada."""
        exe = self.find_binary()
        if exe:
            return exe
        try:
            url = "https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_win64.zip"
            req = urllib.request.Request(url, headers={"User-Agent": "CCTVSatpam-v10"})
            with urllib.request.urlopen(req, timeout=30.0) as r:
                raw = r.read()
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                exe_names = [n for n in zf.namelist() if n.lower().endswith(".exe")]
                if exe_names:
                    dst = BASE_DIR / "go2rtc.exe"
                    dst.write_bytes(zf.read(exe_names[0]))
                    print("[v10] go2rtc.exe berhasil diunduh otomatis!", flush=True)
                    return str(dst)
        except Exception as e:
            print(f"[v10] go2rtc auto-download dilewati: {e}", flush=True)
        return ""

    def local_rtsp_url(self) -> str:
        """URL RTSP lokal dari go2rtc untuk Perekam & Detektor (0 beban tambahan ke kamera fisik)."""
        return f"rtsp://127.0.0.1:{cfg.GO2RTC_RTSP_PORT}/{self.stream_name}"

    def api_base(self) -> str:
        return f"http://127.0.0.1:{cfg.GO2RTC_API_PORT}"

    def is_api_up(self, timeout: float = 1.0) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", cfg.GO2RTC_API_PORT), timeout=timeout):
                return True
        except OSError:
            return False

    def upstream_reachable(self, timeout: float = 1.5) -> bool:
        """Cek apakah kamera RTSP upstream (fisik) benar-benar membuka port RTSP."""
        src = (self._source_url or cfg.RTSP_URL or "").strip()
        if not src:
            return False
        u = urllib.parse.urlsplit(src)
        if (u.scheme or "").lower() != "rtsp" or not u.hostname:
            return True
        try:
            with socket.create_connection((u.hostname, u.port or 554), timeout=timeout):
                return True
        except OSError:
            return False

    def write_config(self, source_rtsp: str) -> pathlib.Path:
        from ..services import audio as audio_svc

        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        yml_path = cfg.DATA_DIR / "go2rtc_v10.yaml"
        src = (source_rtsp or cfg.RTSP_URL).strip()
        self._source_url = src
        lan_ip = _detect_lan_ip()
        ffmpeg_exe = find_ffmpeg()
        opus_clear = audio_svc.build_go2rtc_opus_filter()

        lines = [
            "api:",
            f'  listen: "127.0.0.1:{cfg.GO2RTC_API_PORT}"',
            "rtsp:",
            f'  listen: "127.0.0.1:{cfg.GO2RTC_RTSP_PORT}"',
            "webrtc:",
            f'  listen: ":{cfg.GO2RTC_WEBRTC_PORT}"',
            "  candidates:",
        ]
        if lan_ip:
            lines.append(f'    - "{lan_ip}:{cfg.GO2RTC_WEBRTC_PORT}"')
        lines.append(f'    - "stun:{cfg.GO2RTC_WEBRTC_PORT}"')
        lines.append("ffmpeg:")
        if ffmpeg_exe:
            lines.append(f'  bin: "{ffmpeg_exe.replace(chr(92), "/")}"')
        lines.append(f'  opus_clear: "{opus_clear}"')
        lines.append("streams:")
        if src:
            # URL RTSP polos tanpa fragment agar backchannel 2-arah tetap aktif pada 1 koneksi
            lines.append(f"  {self.stream_name}:")
            lines.append(f"    - {json.dumps(src)}")
            if ffmpeg_exe:
                lines.append(f'    - "ffmpeg:{self.stream_name}#audio=opus_clear"')
        else:
            lines.append("  {}")
        yml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return yml_path

    def ensure_running(self) -> bool:
        """Nyalakan lagi go2rtc bila prosesnya mati sendiri (dipanggil berkala oleh penjaga kamera)."""
        if not self._wanted or self.is_api_up(0.6):
            return True
        if self._proc and self._proc.poll() is None:
            return False  # masih proses start
        return bool(self.find_binary()) and self.start(self._source_url or cfg.RTSP_URL)

    def start(self, source_rtsp: str = "") -> bool:
        with self._lock:
            self._wanted = True
            exe = self.ensure_binary()
            yml = self.write_config(source_rtsp or cfg.RTSP_URL)
            if not exe:
                return False
            if self._proc and self._proc.poll() is None:
                return True
            self._proc = subprocess.Popen(
                [exe, "-config", str(yml)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        for _ in range(20):
            if self.is_api_up(0.4):
                return True
            time.sleep(0.25)
        return self.is_api_up(0.5)

    def stop(self):
        with self._lock:
            self._wanted = False
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None

    def reload_source(self, new_rtsp: str) -> bool:
        """Ganti sumber kamera di go2rtc secara live tanpa memutus proses perekam/detektor."""
        self.write_config(new_rtsp)
        if not self.is_api_up(1.0):
            return self.start(new_rtsp)
        try:
            q = urllib.parse.urlencode({"name": self.stream_name, "src": new_rtsp})
            req = urllib.request.Request(f"{self.api_base()}/api/streams?{q}", method="PUT")
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return r.status in (200, 201, 204)
        except Exception:
            self.stop()
            return self.start(new_rtsp)

    def stream_stats(self) -> dict:
        if not self.is_api_up(0.8):
            return {"hub_up": False, "producers": 0, "consumers": 0, "local_rtsp": self.local_rtsp_url()}
        try:
            with urllib.request.urlopen(f"{self.api_base()}/api/streams", timeout=2.0) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            st = data.get(self.stream_name) or {}
            prods = st.get("producers") or []
            cons = st.get("consumers") or []
            return {
                "hub_up": True,
                "producers": len(prods),
                "consumers": len(cons),
                "local_rtsp": self.local_rtsp_url(),
                "webrtc_ready": True,
            }
        except Exception as e:
            return {"hub_up": True, "producers": 0, "consumers": 0, "error": str(e), "local_rtsp": self.local_rtsp_url()}

    def snapshot_jpeg(self, timeout: float = 3.0) -> bytes | None:
        if not self.is_api_up(0.8):
            return None
        try:
            url = f"{self.api_base()}/api/frame.jpeg?src={urllib.parse.quote(self.stream_name)}"
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except Exception:
            return None

    def _fetch_streams_cached(self, ttl: float = 3.0) -> tuple[bool, dict]:
        now = time.time()
        if (now - self._streams_cache_ts) < ttl and isinstance(self._streams_cache, dict) and self._streams_cache:
            return True, self._streams_cache
        if not self.is_api_up(0.6):
            return False, {}
        try:
            with urllib.request.urlopen(f"{self.api_base()}/api/streams", timeout=1.5) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            if isinstance(data, dict):
                self._streams_cache = data
                self._streams_cache_ts = now
                return True, data
        except Exception:
            pass
        return True, self._streams_cache if isinstance(self._streams_cache, dict) else {}

    def stream_audio_info(self) -> dict:
        """Periksa codec audio & dukungan backchannel dua arah dari go2rtc /api/streams (cached 3 dtk)."""
        info = {"hub_up": False, "has_audio": False, "has_backchannel": False, "audio_codecs": [], "video_codecs": []}
        up, data = self._fetch_streams_cached(ttl=3.0)
        if not up:
            return info
        info["hub_up"] = True
        try:
            st = data.get(self.stream_name) or {}
            a_codecs: list[str] = []
            v_codecs: list[str] = []
            for p in (st.get("producers") or []):
                for m in (p.get("medias") or []):
                    ms = str(m).lower()
                    if "audio" in ms:
                        info["has_audio"] = True
                        if "sendonly" in ms or "sendrecv" in ms or "backchannel" in ms:
                            info["has_backchannel"] = True
                        a_codecs.append(str(m))
                    elif "video" in ms:
                        v_codecs.append(str(m))
            info["audio_codecs"] = a_codecs[:6]
            info["video_codecs"] = v_codecs[:4]
        except Exception:
            pass
        return info

    def reload_config(self, source_rtsp: str = "") -> bool:
        """Tulis ulang go2rtc_v10.yaml dan restart go2rtc agar filter audio FFmpeg aktif."""
        self.write_config(source_rtsp or self._source_url or cfg.RTSP_URL)
        self.stop()
        return self.start(source_rtsp or self._source_url or cfg.RTSP_URL)

    def play_audio_to_camera(self, audio_src: str, codec: str = "pcmu", is_file: bool = True) -> tuple[bool, str]:
        """Putar audio (sirine / suara bicara) langsung ke speaker kamera lewat go2rtc backchannel API."""
        if not self.is_api_up(1.0):
            return False, "go2rtc belum berjalan."
        clean_src = (audio_src or "").strip().replace("\\", "/")
        if not clean_src:
            return False, "Sumber audio kosong."
        if not clean_src.startswith("ffmpeg:"):
            suffix = f"#audio={codec}" + ("#input=file" if is_file else "")
            src_spec = f"ffmpeg:{clean_src}{suffix}"
        else:
            src_spec = clean_src
        if " " in src_spec:
            return False, "Sumber audio mengandung spasi (go2rtc menolak spasi). Gunakan URL HTTP lokal."
        q = urllib.parse.urlencode({"dst": self.stream_name, "src": src_spec})
        req = urllib.request.Request(f"{self.api_base()}/api/streams?{q}", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8.0) as r:
                body = r.read().decode("utf-8", "ignore")
                return r.status in (200, 201, 204), (body.strip()[:160] or f"OK ({codec})")
        except urllib.error.HTTPError as e:
            err = ""
            try:
                err = e.read().decode("utf-8", "ignore")[:180]
            except Exception:
                pass
            return False, f"go2rtc HTTP {e.code}: {err or e.reason}"
        except Exception as e:
            return False, str(e)

    def stop_audio_to_camera(self) -> tuple[bool, str]:
        """Hentikan pemutaran audio/sirine pada backchannel speaker kamera di go2rtc."""
        if not self.is_api_up(0.8):
            return False, "go2rtc belum berjalan."
        q = urllib.parse.urlencode({"dst": self.stream_name, "src": ""})
        req = urllib.request.Request(f"{self.api_base()}/api/streams?{q}", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return r.status in (200, 201, 204), "Dihentikan"
        except Exception as e:
            return False, str(e)

    def exchange_webrtc_sdp(self, sdp_offer: str, stream: str = "") -> tuple[bool, str]:
        """Tukar WebRTC SDP offer -> answer langsung ke go2rtc (<1 detik latensi + audio 2-arah)."""
        if not self.is_api_up(1.0):
            return False, "go2rtc belum berjalan."
        target_stream = (stream or self.stream_name).strip() or self.stream_name
        url = f"{self.api_base()}/api/webrtc?src={urllib.parse.quote(target_stream)}"
        req = urllib.request.Request(url, data=sdp_offer.encode("utf-8"), headers={"Content-Type": "application/sdp"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8.0) as r:
                return True, r.read().decode("utf-8", "ignore")
        except Exception as e:
            return False, str(e)


hub = VideoHub()
