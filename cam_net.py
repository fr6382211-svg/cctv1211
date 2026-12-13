"""Utilitas jaringan & pemulihan otomatis kamera RTSP (cek TCP cepat, scan LAN /24,
handshake RTSP + Digest auth, masking password di log, dan diagnostik status kamera)."""
import concurrent.futures
import hashlib
import ipaddress
import json
import re
import socket
import time
import urllib.parse
import config as C

RTSP_COMMON_PATHS = (
    "/h264_stream",
    "/h264/ch1/main/av_stream",
    "/h264/ch1/sub/av_stream",
    "/H.264",
    "/Streaming/Channels/101",
    "/Streaming/Channels/102",
    "/live",
    "/stream1",
)

_CRED_RE = re.compile(r"(rtsp://[^:@/\s]+:)([^@/\s]+)(@)", re.I)


def mask_rtsp(text: str) -> str:
    """Sembunyikan password dalam URL RTSP atau pesan log agar tidak bocor di layar."""
    if not text:
        return ""
    return _CRED_RE.sub(r"\1***\3", str(text))


def parse_rtsp(url: str) -> dict:
    """Urai URL RTSP menjadi komponen host, port, user, password, dan path."""
    raw = (url or "").strip()
    if not raw:
        return {"valid": False, "host": "", "port": 554, "user": "", "password": "", "path": "", "raw": ""}
    u = urllib.parse.urlsplit(raw)
    if u.scheme.lower() != "rtsp" or not u.hostname:
        return {"valid": False, "host": "", "port": 554, "user": "", "password": "", "path": "", "raw": raw}
    path = u.path or "/h264_stream"
    if u.query:
        path = f"{path}?{u.query}"
    return {
        "valid": True,
        "scheme": "rtsp",
        "host": u.hostname,
        "port": u.port or 554,
        "user": urllib.parse.unquote(u.username or ""),
        "password": urllib.parse.unquote(u.password or ""),
        "path": path,
        "raw": raw,
    }


def build_rtsp_url(base_url: str, new_host: str | None = None, new_path: str | None = None, new_port: int | None = None) -> str:
    """Bangun ulang URL RTSP dengan mengganti host/port/path sambil mempertahankan kredensial."""
    info = parse_rtsp(base_url)
    if not info["valid"]:
        return base_url
    host = new_host or info["host"]
    port = new_port or info["port"] or 554
    path = new_path if new_path is not None else info["path"]
    if path and not path.startswith("/"):
        path = "/" + path
    auth = ""
    if info["user"]:
        u_enc = urllib.parse.quote(info["user"], safe="")
        p_enc = urllib.parse.quote(info["password"], safe="")
        auth = f"{u_enc}:{p_enc}@" if info["password"] else f"{u_enc}@"
    return f"rtsp://{auth}{host}:{port}{path}"


def tcp_reachable(host: str, port: int = 554, timeout: float = 2.5) -> bool:
    """Cek cepat apakah port TCP kamera terbuka sebelum memanggil FFmpeg/OpenCV."""
    if not host:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _rtsp_send(sock: socket.socket, req: str) -> tuple[int, dict[str, str], str]:
    sock.sendall(req.encode("utf-8"))
    buf = b""
    while b"\r\n\r\n" not in buf and len(buf) < 8192:
        chunk = sock.recv(2048)
        if not chunk:
            break
        buf += chunk
    head = buf.split(b"\r\n\r\n", 1)[0].decode("latin-1", errors="ignore")
    lines = head.splitlines()
    code = 0
    if lines:
        parts = lines[0].split()
        if len(parts) >= 2 and parts[1].isdigit():
            code = int(parts[1])
    hdrs: dict[str, str] = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    return code, hdrs, head


def _digest_header(method: str, uri: str, user: str, password: str, www_auth: str) -> str:
    m_realm = re.search(r'realm="([^"]+)"', www_auth)
    m_nonce = re.search(r'nonce="([^"]+)"', www_auth)
    if not (m_realm and m_nonce):
        return ""
    realm, nonce = m_realm.group(1), m_nonce.group(1)
    ha1 = hashlib.md5(f"{user}:{realm}:{password}".encode("utf-8")).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode("utf-8")).hexdigest()
    resp = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode("utf-8")).hexdigest()
    return f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{resp}"'


def rtsp_describe_check(host: str, port: int, path: str, user: str = "", password: str = "", timeout: float = 3.0) -> tuple[bool, int, str]:
    """Uji RTSP DESCRIBE (mendukung Digest & Basic Auth) tanpa beban OpenCV/FFmpeg."""
    if not path.startswith("/"):
        path = "/" + path
    uri = f"rtsp://{host}:{port}{path}"
    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as sock:
            sock.settimeout(timeout)
            req1 = (
                f"DESCRIBE {uri} RTSP/1.0\r\n"
                f"CSeq: 1\r\n"
                f"User-Agent: CCTVSatpam/4.0\r\n"
                f"Accept: application/sdp\r\n\r\n"
            )
            code, hdrs, _ = _rtsp_send(sock, req1)
            if code == 200:
                return True, 200, "OK"
            if code == 401 and user:
                www = hdrs.get("www-authenticate", "")
                auth_val = ""
                if "digest" in www.lower():
                    auth_val = _digest_header("DESCRIBE", uri, user, password, www)
                elif "basic" in www.lower():
                    import base64
                    tok = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
                    auth_val = f"Basic {tok}"
                if auth_val:
                    req2 = (
                        f"DESCRIBE {uri} RTSP/1.0\r\n"
                        f"CSeq: 2\r\n"
                        f"User-Agent: CCTVSatpam/4.0\r\n"
                        f"Accept: application/sdp\r\n"
                        f"Authorization: {auth_val}\r\n\r\n"
                    )
                    code2, _, _ = _rtsp_send(sock, req2)
                    if code2 == 200:
                        return True, 200, "OK"
                    return False, code2, f"RTSP {code2}"
            return False, code, f"RTSP {code}"
    except OSError as e:
        return False, 0, str(e)


def probe_rtsp_fast(rtsp_url: str, timeout: float = 3.0) -> dict:
    """Uji URL RTSP dan variasi path umum secara cepat lewat socket RTSP DESCRIBE."""
    info = parse_rtsp(rtsp_url)
    if not info["valid"]:
        return {"ok": False, "error": "Format URL RTSP tidak valid."}
    if not tcp_reachable(info["host"], info["port"], timeout=min(2.5, timeout)):
        return {
            "ok": False,
            "reachable": False,
            "error": f"Kamera {info['host']}:{info['port']} tidak merespons (cek listrik/Wi-Fi/IP kamera).",
        }
    paths = [info["path"]] + [p for p in RTSP_COMMON_PATHS if p != info["path"]]
    last_code = 0
    for p in paths:
        ok, code, _ = rtsp_describe_check(info["host"], info["port"], p, info["user"], info["password"], timeout=timeout)
        last_code = code
        if ok:
            return {
                "ok": True,
                "reachable": True,
                "url": build_rtsp_url(rtsp_url, new_path=p),
                "host": info["host"],
                "port": info["port"],
                "path": p,
            }
        if code == 401:
            return {
                "ok": False,
                "reachable": True,
                "auth_failed": True,
                "error": f"Kamera {info['host']} ditemukan, tetapi username/password RTSP (kode verifikasi) ditolak (401).",
            }
    return {
        "ok": False,
        "reachable": True,
        "error": f"Port 554 di {info['host']} terbuka, namun path stream tidak cocok (kode RTSP {last_code}).",
    }


def _candidate_subnets(current_host: str = "") -> list[str]:
    prefixes = []
    hosts = []
    if current_host:
        hosts.append(current_host)
    hosts.extend(C.lan_ips())
    for h in hosts:
        try:
            ip = ipaddress.IPv4Address(h)
            if ip.is_private and not ip.is_loopback and not str(ip).startswith("100."):
                net = str(ipaddress.IPv4Network(f"{h}/24", strict=False).network_address)
                prefix = ".".join(net.split(".")[:3])
                if prefix not in prefixes:
                    prefixes.append(prefix)
        except ValueError:
            continue
    return prefixes[:2]


def scan_lan_cameras(current_rtsp: str = "", port: int = 554, timeout: float = 0.35) -> list[dict]:
    """Pindai subnet LAN /24 untuk menemukan semua kamera RTSP aktif (~1.5 detik)."""
    info = parse_rtsp(current_rtsp or C.RTSP)
    port = info["port"] if info["valid"] else port
    my_ips = set(C.lan_ips())
    prefixes = _candidate_subnets(info["host"] if info["valid"] else "")
    if not prefixes:
        return []

    targets = [f"{pref}.{i}" for pref in prefixes for i in range(1, 255) if f"{pref}.{i}" not in my_ips]
    open_hosts: list[str] = []

    def _check(ip: str) -> str | None:
        return ip if tcp_reachable(ip, port, timeout=timeout) else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(_check, targets):
            if res:
                open_hosts.append(res)

    results = []
    for ip in open_hosts:
        entry = {
            "ip": ip,
            "port": port,
            "is_current": bool(info["valid"] and ip == info["host"]),
            "verified": False,
            "auth_failed": False,
            "path": info["path"] if info["valid"] else "/h264_stream",
            "suggested_url": "",
            "masked_url": "",
        }
        if info["valid"]:
            cand_url = build_rtsp_url(info["raw"], new_host=ip)
            pr = probe_rtsp_fast(cand_url, timeout=2.5)
            entry["verified"] = bool(pr.get("ok"))
            entry["auth_failed"] = bool(pr.get("auth_failed"))
            if pr.get("ok"):
                entry["path"] = pr["path"]
                entry["suggested_url"] = pr["url"]
                entry["masked_url"] = mask_rtsp(pr["url"])
            else:
                entry["suggested_url"] = cand_url
                entry["masked_url"] = mask_rtsp(cand_url)
        else:
            u = f"rtsp://admin:PASSWORD@{ip}:{port}/h264_stream"
            entry["suggested_url"] = u
            entry["masked_url"] = mask_rtsp(u)
        results.append(entry)

    results.sort(key=lambda x: (not x["verified"], not x["is_current"], x["ip"]))
    return results


def diag_path():
    return C.DATA / "camera_diag.json"


def read_diag() -> dict:
    try:
        return json.loads(diag_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_diag(source: str, ok: bool, message: str, url: str = "", extra: dict | None = None):
    if C.IS_VERCEL:
        return
    try:
        cur = read_diag()
        info = parse_rtsp(url or C.RTSP)
        cur.update({
            "ok": bool(ok),
            "source": source,
            "message": mask_rtsp(message),
            "host": info["host"] if info["valid"] else "",
            "port": info["port"] if info["valid"] else 554,
            "path": info["path"] if info["valid"] else "",
            "masked_url": mask_rtsp(url or C.RTSP),
            "ts": time.time(),
        })
        if extra:
            cur.update(extra)
        C.atomic_write(diag_path(), json.dumps(cur, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass


def auto_heal_camera_ip(current_rtsp: str, min_interval: float = 90.0) -> str | None:
    """Jika IP kamera tidak merespons, pindai LAN otomatis; jika kamera pindah IP DHCP,
    perbarui .env secara otomatis dan kembalikan URL RTSP baru."""
    info = parse_rtsp(current_rtsp)
    if not info["valid"] or C.IS_VERCEL:
        return None
    cur = read_diag()
    now = time.time()
    if now - float(cur.get("last_scan_ts") or 0) < min_interval:
        return None
    write_diag("scanner", False, f"Memindai Wi-Fi lokal mencari IP baru kamera ({info['host']} tidak merespons)...", current_rtsp, {"last_scan_ts": now})
    found = scan_lan_cameras(current_rtsp, port=info["port"])
    write_diag(
        "scanner", False,
        f"Scan selesai ({len(found)} perangkat RTSP ditemukan)" if found else f"Kamera {info['host']} tidak ditemukan di Wi-Fi lokal",
        current_rtsp,
        {"last_scan_ts": time.time(), "found_hosts": [{"ip": x["ip"], "verified": x["verified"]} for x in found[:8]]},
    )
    for item in found:
        if item["verified"] and item["suggested_url"] and item["ip"] != info["host"]:
            new_url = item["suggested_url"]
            updates = {"RTSP_URL": new_url}
            if C.DETECT_RTSP and C.DETECT_RTSP != C.RTSP:
                d_info = parse_rtsp(C.DETECT_RTSP)
                if d_info["valid"] and d_info["host"] == info["host"]:
                    updates["DETECT_RTSP_URL"] = build_rtsp_url(C.DETECT_RTSP, new_host=item["ip"])
            C.update_env(updates)
            write_diag("scanner", True, f"IP kamera berpindah ke {item['ip']} dan diperbarui otomatis!", new_url, {"last_scan_ts": time.time()})
            print(f"[kamera] IP kamera pindah: {info['host']} -> {item['ip']} (diperbarui otomatis di .env)", flush=True)
            return new_url
    return None
