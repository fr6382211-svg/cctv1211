"""Penjaga Kamera Berlapis + Pencari Wi-Fi + DeepSeek AI Advisor (CCTV Satpam v10).
Ketika kamera tidak merespons:
1) Exponential backoff cek RTSP DESCRIBE cepat
2) Baca tabel ARP Wi-Fi lokal + pindai subnet LAN /24 (port 554, 8000, 8554, 8899)
3) Konsultasi ke Pool DeepSeek (2 API Key x 5 Model) untuk analisis topologi Wi-Fi & IP kandidat
4) Begitu kamera merespons -> hub.reload_source(new_url) + perbarui .env + catat audit & health"""
from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import ipaddress
import json
import re
import socket
import subprocess
import threading
import time
import urllib.parse
from .. import db
from ..ai import deepseek_pool
from ..settings import IS_VERCEL, cfg
from .hub import hub

_ARP_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F-]{17}|[0-9a-fA-F:]{17})\s+(\w+)")
_RTSP_PATHS = ("/h264_stream", "/h264/ch1/main/av_stream", "/Streaming/Channels/101", "/live", "/stream1")


def parse_rtsp(url: str) -> dict:
    raw = (url or "").strip()
    u = urllib.parse.urlsplit(raw)
    if u.scheme.lower() != "rtsp" or not u.hostname:
        return {"valid": False, "host": "", "port": 554, "user": "", "password": "", "path": "/h264_stream", "raw": raw}
    return {
        "valid": True,
        "host": u.hostname,
        "port": u.port or 554,
        "user": urllib.parse.unquote(u.username or ""),
        "password": urllib.parse.unquote(u.password or ""),
        "path": u.path or "/h264_stream",
        "raw": raw,
    }


def build_rtsp(base_url: str, host: str, port: int = 554, path: str | None = None) -> str:
    info = parse_rtsp(base_url)
    p = path if path is not None else info["path"]
    if not p.startswith("/"):
        p = "/" + p
    auth = ""
    if info["user"]:
        u = urllib.parse.quote(info["user"], safe="")
        pw = urllib.parse.quote(info["password"], safe="")
        auth = f"{u}:{pw}@" if info["password"] else f"{u}@"
    return f"rtsp://{auth}{host}:{port}{p}"


def tcp_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def rtsp_probe(url: str, timeout: float = 2.5) -> tuple[bool, int, str]:
    info = parse_rtsp(url)
    if not info["valid"]:
        return False, 0, "URL RTSP tidak valid"
    uri = f"rtsp://{info['host']}:{info['port']}{info['path']}"
    try:
        with socket.create_connection((info["host"], info["port"]), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n".encode())
            head = sock.recv(2048).decode("latin-1", errors="ignore")
            first = (head.splitlines() or [""])[0]
            parts = first.split()
            code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
            if code == 200:
                return True, 200, "OK"
            if code == 401 and info["user"]:
                m_r = re.search(r'realm="([^"]+)"', head, re.I)
                m_n = re.search(r'nonce="([^"]+)"', head, re.I)
                if m_r and m_n:
                    ha1 = hashlib.md5(f"{info['user']}:{m_r.group(1)}:{info['password']}".encode()).hexdigest()
                    ha2 = hashlib.md5(f"DESCRIBE:{uri}".encode()).hexdigest()
                    resp = hashlib.md5(f"{ha1}:{m_n.group(1)}:{ha2}".encode()).hexdigest()
                    auth = f'Digest username="{info["user"]}", realm="{m_r.group(1)}", nonce="{m_n.group(1)}", uri="{uri}", response="{resp}"'
                    sock.sendall(f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: 2\r\nAccept: application/sdp\r\nAuthorization: {auth}\r\n\r\n".encode())
                    head2 = sock.recv(2048).decode("latin-1", errors="ignore")
                    p2 = ((head2.splitlines() or [""])[0]).split()
                    c2 = int(p2[1]) if len(p2) >= 2 and p2[1].isdigit() else 0
                    return c2 == 200, c2, "OK" if c2 == 200 else f"RTSP {c2}"
            return False, code, f"RTSP {code}"
    except OSError as e:
        return False, 0, str(e)


def read_arp_neighbors() -> list[dict]:
    out = []
    try:
        raw = subprocess.check_output(["arp", "-a"], text=True, errors="ignore", timeout=5)
        for ln in raw.splitlines():
            m = _ARP_RE.search(ln)
            if not m:
                continue
            ip, mac, typ = m.group(1), m.group(2).replace("-", ":").upper(), m.group(3).lower()
            if typ != "dynamic" or ip.endswith(".255") or ip.startswith(("224.", "239.")):
                continue
            out.append({"ip": ip, "mac": mac})
    except Exception:
        pass
    return out


class CameraWatchdog:
    def __init__(self, is_online_fn=None, probe_fn=None, arp_fn=None, scan_fn=None, http_post_fn=None):
        self._is_online_fn = is_online_fn
        self._probe_fn = probe_fn or rtsp_probe
        self._arp_fn = arp_fn or read_arp_neighbors
        self._scan_fn = scan_fn
        self._http_post_fn = http_post_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()  # _log_hist() juga dipanggil saat lock sudah dipegang
        self.state = {
            "status": "idle",
            "hunting": False,
            "attempts": 0,
            "recovered_count": 0,
            "last_check": "",
            "last_recovered": "",
            "camera_ip": "",
            "wifi_neighbors": 0,
            "deepseek_diagnosis": "",
            "deepseek_steps": [],
            "deepseek_model": "",
            "history": [],
        }

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)

    def _log_hist(self, msg: str, ok: bool):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        with self._lock:
            h = list(self.state["history"])
            h.insert(0, {"ts": ts, "ok": ok, "msg": msg[:220]})
            self.state["history"] = h[:30]

    def _scan_subnet(self, current_host: str, port: int) -> list[str]:
        if self._scan_fn is not None:
            return self._scan_fn(current_host, port)
        my_ips = set(cfg.lan_ips())
        prefixes = []
        for h in [current_host] + list(my_ips):
            try:
                ip = ipaddress.IPv4Address(h)
                if ip.is_private and not ip.is_loopback:
                    pref = ".".join(str(ip).split(".")[:3])
                    if pref not in prefixes:
                        prefixes.append(pref)
            except ValueError:
                pass
        if not prefixes:
            return []
        targets = [f"{prefixes[0]}.{i}" for i in range(1, 255) if f"{prefixes[0]}.{i}" not in my_ips]
        hits = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
            for ip, is_open in zip(targets, ex.map(lambda t: tcp_open(t, port, 0.35), targets)):
                if is_open:
                    hits.append(ip)
        return hits

    def hunt_and_recover(self, reason: str = "manual", reload_hub: bool = True) -> dict:
        if IS_VERCEL:
            return {"ok": False, "status": "vercel", "message": "Pencarian Wi-Fi hanya berjalan di PC server rumah."}
        with self._lock:
            if self.state["hunting"]:
                return {"ok": True, "status": "hunting", "message": "Pencarian kamera sedang berjalan."}
            self.state["hunting"] = True
            self.state["status"] = "hunting"
            self.state["attempts"] += 1
            self.state["last_check"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            cur_url = cfg.RTSP_URL
            info = parse_rtsp(cur_url)
            if not info["valid"]:
                self._log_hist("RTSP_URL belum dikonfigurasi", False)
                return {"ok": False, "status": "invalid_rtsp", "message": "RTSP_URL belum valid."}

            # 1) Uji cepat IP kamera saat ini
            ok, code, msg = self._probe_fn(cur_url, 2.5)
            if ok:
                with self._lock:
                    self.state["status"] = "online"
                    self.state["camera_ip"] = info["host"]
                self._log_hist(f"Kamera {info['host']} merespons normal", True)
                return {"ok": True, "status": "online", "ip": info["host"], "message": f"Kamera {info['host']} online."}

            self._log_hist(f"Kamera {info['host']} tidak merespons ({msg}), mulai pindai Wi-Fi...", False)
            db.record_camera_health("offline", info["host"], 0.0, 0.0, f"{reason}: {msg}")

            # 2) Baca perangkat Wi-Fi (ARP) + pindai subnet LAN
            neighbors = self._arp_fn()
            hits = self._scan_subnet(info["host"], info["port"])
            with self._lock:
                self.state["wifi_neighbors"] = len(neighbors)

            # Coba setiap host LAN dengan port RTSP terbuka
            for cand_ip in hits:
                for p in (info["path"],) + tuple(x for x in _RTSP_PATHS if x != info["path"]):
                    cand_url = build_rtsp(cur_url, cand_ip, info["port"], p)
                    ok_c, _, _ = self._probe_fn(cand_url, 2.5)
                    if ok_c:
                        cfg.update_env({"RTSP_URL": cand_url})
                        if reload_hub:
                            hub.reload_source(cand_url)
                        db.record_camera_health("recovered", cand_ip, 0.0, 0.0, f"Dipulihkan dari {info['host']} ke {cand_ip}")
                        db.record_audit("watchdog", "system", "camera_recovered", f"{info['host']} -> {cand_ip}")
                        with self._lock:
                            self.state["status"] = "recovered"
                            self.state["recovered_count"] += 1
                            self.state["last_recovered"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            self.state["camera_ip"] = cand_ip
                        self._log_hist(f"PULIH! Kamera ditemukan di {cand_ip} & hub diperbarui", True)
                        return {"ok": True, "status": "recovered", "ip": cand_ip, "url": cand_url, "message": f"Kamera dipulihkan di {cand_ip}!"}

            # 3) Minta bantuan DeepSeek (2 Key x 5 Model) untuk analisis Wi-Fi & kandidat IP
            ctx = {
                "previous_ip": info["host"],
                "port": info["port"],
                "last_error": msg,
                "server_ips": cfg.lan_ips(),
                "wifi_arp_devices": neighbors[:20],
                "lan_port_hits": hits[:10],
            }
            prompt = (
                "Anda insinyur jaringan CCTV. Kamera EZVIZ tidak merespons. Analisis data Wi-Fi LAN ini:\n"
                f"{json.dumps(ctx, ensure_ascii=False)}\n"
                'Balas HANYA JSON: {"likely_camera_ips": ["..."], "diagnosis": "1-2 kalimat bahasa Indonesia", "action_steps": ["langkah 1", "langkah 2"]}'
            )
            ok_ai, raw_ai, mod = deepseek_pool.chat([{"role": "user", "content": prompt}], json_mode=True, max_tokens=300, http_post_fn=self._http_post_fn)
            plan = deepseek_pool.parse_json_obj(raw_ai) if ok_ai else {}
            plan = plan or {}
            cand_ips = [str(x).strip() for x in (plan.get("likely_camera_ips") or []) if isinstance(x, str)]
            diag = str(plan.get("diagnosis") or f"Kamera {info['host']} belum merespons di Wi-Fi ({msg}).")
            steps = [str(s) for s in (plan.get("action_steps") or [])[:4]]

            # 4) Uji kandidat IP dari DeepSeek pada port 554 & 8554
            for cip in cand_ips:
                if cip in set(cfg.lan_ips()):
                    continue
                for rp in (info["port"], 8554):
                    cand_url = build_rtsp(cur_url, cip, rp, info["path"])
                    ok_c, _, _ = self._probe_fn(cand_url, 2.5)
                    if ok_c:
                        cfg.update_env({"RTSP_URL": cand_url})
                        if reload_hub:
                            hub.reload_source(cand_url)
                        db.record_camera_health("recovered_ai", cip, 0.0, 0.0, f"DeepSeek ({mod}) menemukan {cip}:{rp}")
                        db.record_audit("watchdog", "system", "camera_recovered_ai", f"{info['host']} -> {cip}:{rp}")
                        with self._lock:
                            self.state["status"] = "recovered"
                            self.state["recovered_count"] += 1
                            self.state["last_recovered"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            self.state["camera_ip"] = cip
                            self.state["deepseek_diagnosis"] = f"Dipulihkan di {cip}:{rp} ({mod})"
                            self.state["deepseek_steps"] = steps
                            self.state["deepseek_model"] = mod
                        self._log_hist(f"PULIH (DeepSeek)! Kamera ditemukan di {cip}:{rp}", True)
                        return {"ok": True, "status": "recovered", "ip": cip, "url": cand_url, "message": f"DeepSeek memulihkan kamera di {cip}:{rp}!"}

            with self._lock:
                self.state["status"] = "offline_advisory"
                self.state["deepseek_diagnosis"] = diag
                self.state["deepseek_steps"] = steps
                self.state["deepseek_model"] = mod if ok_ai else "lokal"
            self._log_hist(f"DeepSeek: {diag}", False)
            return {"ok": False, "status": "offline_advisory", "diagnosis": diag, "action_steps": steps, "model": mod, "message": diag}
        finally:
            with self._lock:
                self.state["hunting"] = False

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-watchdog")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        self._stop.wait(20.0)
        offline_since = 0.0
        backoff = 30.0
        while not self._stop.is_set():
            try:
                hub.ensure_running()
                online = bool(self._is_online_fn()) if callable(self._is_online_fn) else True
                now = time.time()
                if online:
                    offline_since = 0.0
                    backoff = 30.0
                    with self._lock:
                        if self.state.get("status") != "online":
                            self.state["status"] = "online"
                            self.state["camera_ip"] = parse_rtsp(cfg.RTSP_URL).get("host", "")
                            self._log_hist(f"Kamera {self.state['camera_ip'] or 'EZVIZ'} terhubung & streaming aktif", True)
                else:
                    if offline_since <= 0:
                        offline_since = now
                    if now - offline_since >= 25.0:
                        res = self.hunt_and_recover(reason="auto_watchdog", reload_hub=True)
                        if res.get("ok"):
                            offline_since = 0.0
                            backoff = 30.0
                        else:
                            self._stop.wait(backoff)
                            backoff = min(180.0, backoff * 1.5)
                            continue
            except Exception:
                pass
            self._stop.wait(10.0)


watchdog = CameraWatchdog()
