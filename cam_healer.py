"""Autonomous Camera Self-Healing & Wi-Fi Recovery Engine (DeepSeek AI-Assisted).
Ketika CCTV tidak merespons, modul ini bekerja keras bersama jaringan Wi-Fi lokal
(ARP neighbor table, multi-port LAN scan, RTSP path/transport probe) dan berkonsultasi
dengan DeepSeek (pool 2 API Key x 5 model) untuk menemukan kembali IP kamera,
memperbarui .env otomatis, dan memulihkan stream sampai kamera kembali online."""
import datetime
import json
import re
import socket
import subprocess
import threading
import time
import ai_client
import audit_log
import cam_net
import config as C

_lock = threading.Lock()
_state: dict = {
    "status": "idle",          # idle | hunting | recovered | offline_advisory
    "running": False,
    "attempts": 0,
    "recovered_count": 0,
    "last_check": "",
    "last_recovered": "",
    "last_ip": "",
    "wifi_neighbors": 0,
    "rtsp_candidates": [],
    "deepseek_diagnosis": "",
    "deepseek_steps": [],
    "deepseek_provider": "",
    "history": [],
}

_ARP_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F-]{17}|[0-9a-fA-F:]{17})\s+(\w+)")


def get_state() -> dict:
    with _lock:
        return dict(_state)


def _push_history(msg: str, ok: bool = True):
    stamp = datetime.datetime.now().strftime("%H:%M:%S")
    with _lock:
        hist = list(_state.get("history") or [])
        hist.insert(0, {"ts": stamp, "ok": ok, "msg": msg[:220]})
        _state["history"] = hist[:25]


def _read_arp_neighbors() -> list[dict]:
    """Baca tabel ARP Windows/Linux untuk mendapatkan semua perangkat Wi-Fi aktif beserta MAC."""
    out = []
    try:
        raw = subprocess.check_output(["arp", "-a"], text=True, errors="ignore", timeout=5)
        for ln in raw.splitlines():
            m = _ARP_RE.search(ln)
            if not m:
                continue
            ip, mac, typ = m.group(1), m.group(2).replace("-", ":").upper(), m.group(3).lower()
            if typ != "dynamic" or ip.endswith(".255") or ip.startswith("224.") or ip.startswith("239."):
                continue
            out.append({"ip": ip, "mac": mac})
    except Exception:
        pass
    return out


def _probe_camera_ports(ip: str, timeout: float = 0.45) -> list[int]:
    ports = (554, 8000, 8554, 8899, 80, 5000)
    found = []
    for p in ports:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            if s.connect_ex((ip, p)) == 0:
                found.append(p)
        except OSError:
            pass
        finally:
            s.close()
    return found


def _ask_deepseek_recovery(current_rtsp: str, neighbors: list[dict], scan_results: list[dict], last_err: str) -> dict:
    """Minta DeepSeek (2 API Key x 5 Model Failover) menganalisis topologi Wi-Fi & menentukan strategi pemulihan CCTV."""
    if not C.has_deepseek():
        return {}
    info = cam_net.parse_rtsp(current_rtsp)
    summary_payload = {
        "current_camera_ip": info.get("host", ""),
        "current_port": info.get("port", 554),
        "current_path": info.get("path", ""),
        "local_server_ips": C.lan_ips(),
        "last_error": last_err[:200],
        "wifi_arp_devices": neighbors[:20],
        "rtsp_port_scan_hits": [
            {"ip": x.get("ip"), "verified": x.get("verified"), "auth_failed": x.get("auth_failed")}
            for x in scan_results[:10]
        ],
    }
    prompt = (
        "Anda adalah insinyur jaringan IoT & CCTV profesional. Kamera CCTV rumah sedang tidak merespons. "
        "Analisis data Wi-Fi LAN berikut secara akurat dan berikan rencana pemulihan.\n"
        f"Data jaringan:\n{json.dumps(summary_payload, ensure_ascii=False)}\n\n"
        'Balas HANYA JSON valid dengan kunci: '
        '"likely_camera_ips" (array IP kandidat dari wifi_arp_devices yang paling mungkin kamera CCTV, maks 4 IP), '
        '"recommended_transport" ("tcp" atau "udp"), '
        '"diagnosis" (penjelasan singkat 1-2 kalimat bahasa Indonesia tentang penyebab kamera offline), '
        '"action_steps" (array 2-3 langkah singkat konkret bahasa Indonesia untuk pemilik rumah jika kamera belum merespons).'
    )
    body = ai_client._deepseek_post(
        {
            "model": C.DEEPSEEK_MODEL,
            "max_tokens": 350,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=22.0,
        is_vision=False,
    )
    if not body:
        return {}
    msg = (body.get("choices") or [{}])[0].get("message") or {}
    parsed = ai_client.parse_json_reply(msg.get("content") or "") or {}
    if parsed:
        parsed["provider"] = f"DeepSeek ({body.get('model') or C.DEEPSEEK_MODEL})"
    return parsed


def heal_camera_now(reason: str = "manual") -> dict:
    """Jalankan pemburuan & pemulihan kamera agresif: cek RTSP saat ini -> ARP + LAN scan -> DeepSeek AI advisor -> auto-update .env."""
    if C.IS_VERCEL:
        return {"ok": False, "status": "vercel", "message": "Pemulihan Wi-Fi berjalan di PC server lokal rumah."}
    with _lock:
        if _state["running"]:
            return {"ok": True, "status": "hunting", "message": "Pemulihan kamera sedang berjalan..."}
        _state["running"] = True
        _state["status"] = "hunting"
        _state["attempts"] = int(_state.get("attempts", 0)) + 1
        _state["last_check"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        cur_rtsp = C.RTSP
        info = cam_net.parse_rtsp(cur_rtsp)
        if not info["valid"]:
            _push_history("URL RTSP belum valid di .env", False)
            return {"ok": False, "status": "invalid_rtsp", "message": "URL RTSP belum dikonfigurasi."}

        # 1) Uji cepat kamera saat ini terlebih dahulu
        fast = cam_net.probe_rtsp_fast(cur_rtsp, timeout=3.0)
        if fast.get("ok"):
            with _lock:
                _state["status"] = "idle"
                _state["last_ip"] = info["host"]
            _push_history(f"Kamera {info['host']} merespons normal ({fast.get('path')})", True)
            return {"ok": True, "status": "online", "ip": info["host"], "message": f"Kamera {info['host']} merespons normal!"}

        last_err = str(fast.get("error") or "Kamera tidak merespons")
        _push_history(f"Kamera {info['host']} tidak merespons ({reason}), memindai Wi-Fi...", False)

        # 2) Baca seluruh perangkat Wi-Fi (ARP) & pindai subnet LAN /24
        neighbors = _read_arp_neighbors()
        scan_hits = cam_net.scan_lan_cameras(cur_rtsp, port=info["port"], timeout=0.4)
        with _lock:
            _state["wifi_neighbors"] = len(neighbors)
            _state["rtsp_candidates"] = [x["ip"] for x in scan_hits[:8]]

        # Jika scan LAN langsung menemukan kamera yang terverifikasi, segera pulihkan!
        for item in scan_hits:
            if item.get("verified") and item.get("suggested_url"):
                new_url = item["suggested_url"]
                new_ip = item["ip"]
                C.update_env({"RTSP_URL": new_url})
                cam_net.write_diag("healer", True, f"Kamera dipulihkan otomatis di {new_ip}!", new_url)
                audit_log.record("cam_healer", "system", "camera_recovered", f"{info['host']} -> {new_ip} ({reason})")
                with _lock:
                    _state["status"] = "recovered"
                    _state["recovered_count"] = int(_state.get("recovered_count", 0)) + 1
                    _state["last_recovered"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    _state["last_ip"] = new_ip
                _push_history(f"BERHASIL! Kamera ditemukan di {new_ip} dan .env diperbarui otomatis", True)
                return {"ok": True, "status": "recovered", "ip": new_ip, "message": f"Kamera dipulihkan otomatis di {new_ip}!"}

        # 3) Minta bantuan DeepSeek AI untuk menganalisis perangkat Wi-Fi & kandidat IP
        ai_plan = _ask_deepseek_recovery(cur_rtsp, neighbors, scan_hits, last_err)
        diag_txt = str(ai_plan.get("diagnosis") or last_err)
        steps = [str(s) for s in (ai_plan.get("action_steps") or [])[:4]]
        prov = str(ai_plan.get("provider") or "")
        cand_ips = [str(x).strip() for x in (ai_plan.get("likely_camera_ips") or []) if isinstance(x, str)]

        # 4) Uji agresif kandidat IP rekomendasi DeepSeek (cek multi-port + semua path RTSP)
        my_ips = set(C.lan_ips())
        for cip in cand_ips:
            if not cip or cip in my_ips:
                continue
            open_p = _probe_camera_ports(cip, timeout=0.8)
            for rp in (554, 8554):
                if rp in open_p:
                    cand_url = cam_net.build_rtsp_url(cur_rtsp, new_host=cip, new_port=rp)
                    pr = cam_net.probe_rtsp_fast(cand_url, timeout=3.0)
                    if pr.get("ok"):
                        C.update_env({"RTSP_URL": pr["url"]})
                        cam_net.write_diag("healer_ai", True, f"DeepSeek menemukan kamera di {cip}:{rp}!", pr["url"])
                        audit_log.record("cam_healer", "system", "camera_recovered_ai", f"{info['host']} -> {cip}:{rp}")
                        with _lock:
                            _state["status"] = "recovered"
                            _state["recovered_count"] = int(_state.get("recovered_count", 0)) + 1
                            _state["last_recovered"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            _state["last_ip"] = cip
                            _state["deepseek_diagnosis"] = f"Dipulihkan otomatis di {cip}:{rp} atas analisis {prov}"
                            _state["deepseek_steps"] = steps
                            _state["deepseek_provider"] = prov
                        _push_history(f"BERHASIL (DeepSeek AI)! Kamera ditemukan di {cip}:{rp}", True)
                        return {"ok": True, "status": "recovered", "ip": cip, "message": f"DeepSeek AI memulihkan kamera di {cip}:{rp}!"}

        with _lock:
            _state["status"] = "offline_advisory"
            _state["deepseek_diagnosis"] = diag_txt
            _state["deepseek_steps"] = steps
            _state["deepseek_provider"] = prov
        _push_history(f"DeepSeek AI: {diag_txt}", False)
        return {
            "ok": False,
            "status": "offline_advisory",
            "wifi_neighbors": len(neighbors),
            "diagnosis": diag_txt,
            "action_steps": steps,
            "provider": prov,
            "message": diag_txt,
        }
    finally:
        with _lock:
            _state["running"] = False


def healer_loop(is_stream_online_fn=None):
    """Thread background penjaga kamera: jika stream offline > 45 detik, aktifkan pemburuan Wi-Fi + DeepSeek AI secara berkala sampai online."""
    time.sleep(30)
    offline_since = 0.0
    while True:
        try:
            online = bool(is_stream_online_fn()) if callable(is_stream_online_fn) else True
            now = time.time()
            if online:
                offline_since = 0.0
                with _lock:
                    if _state["status"] != "idle":
                        _state["status"] = "idle"
            else:
                if offline_since <= 0:
                    offline_since = now
                if now - offline_since >= 45.0:
                    res = heal_camera_now(reason="auto_watchdog")
                    if res.get("ok"):
                        offline_since = 0.0
                    time.sleep(60)
                    continue
        except Exception as e:
            print("[cam_healer] loop error:", e, flush=True)
        time.sleep(15)
