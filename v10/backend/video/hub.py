"""Pusat Video go2rtc Single-Connection Hub (CCTV Satpam v10).
SATU-SATUNYA proses yang membuka koneksi RTSP ke kamera EZVIZ!
Perekam 24 jam, Detektor YOLO, dan Live View WebRTC semuanya menarik video dari
127.0.0.1:{GO2RTC_RTSP_PORT} / 127.0.0.1:{GO2RTC_API_PORT} sehingga kamera EZVIZ
tidak pernah kehabisan slot RTSP dan tidak putus-sambung."""
from __future__ import annotations

import json
import pathlib
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from ..settings import BASE_DIR, cfg


class VideoHub:
    def __init__(self, stream_name: str = "cam_main"):
        self.stream_name = stream_name
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._source_url = ""

    def find_binary(self) -> str:
        found = shutil.which("go2rtc")
        if found:
            return found
        for p in (BASE_DIR / "go2rtc.exe", BASE_DIR / "go2rtc", cfg.DATA_DIR / "go2rtc.exe"):
            if p.is_file():
                return str(p)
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

    def write_config(self, source_rtsp: str) -> pathlib.Path:
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        yml_path = cfg.DATA_DIR / "go2rtc_v10.yaml"
        src = (source_rtsp or cfg.RTSP_URL).strip()
        self._source_url = src
        lines = [
            "api:",
            f'  listen: "127.0.0.1:{cfg.GO2RTC_API_PORT}"',
            '  origin: "*"',
            "rtsp:",
            f'  listen: "127.0.0.1:{cfg.GO2RTC_RTSP_PORT}"',
            "webrtc:",
            f'  listen: ":{cfg.GO2RTC_WEBRTC_PORT}"',
            "streams:",
        ]
        if src:
            # Gunakan #rtsp_transport=tcp bila diminta agar tidak banyak frame korup
            src_cfg = src
            if cfg.RTSP_TRANSPORT == "tcp" and "#" not in src_cfg and src_cfg.lower().startswith("rtsp://"):
                src_cfg = f"{src_cfg}#timeout=10"
            lines.append(f"  {self.stream_name}:")
            lines.append(f'    - "{src_cfg}"')
        else:
            lines.append("  {}")
        yml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return yml_path

    def start(self, source_rtsp: str = "") -> bool:
        with self._lock:
            exe = self.find_binary()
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

    def exchange_webrtc_sdp(self, sdp_offer: str) -> tuple[bool, str]:
        """Tukar WebRTC SDP offer -> answer langsung ke go2rtc (<1 detik latensi)."""
        if not self.is_api_up(1.0):
            return False, "go2rtc belum berjalan."
        url = f"{self.api_base()}/api/webrtc?src={urllib.parse.quote(self.stream_name)}"
        req = urllib.request.Request(url, data=sdp_offer.encode("utf-8"), headers={"Content-Type": "application/sdp"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8.0) as r:
                return True, r.read().decode("utf-8", "ignore")
        except Exception as e:
            return False, str(e)


hub = VideoHub()
