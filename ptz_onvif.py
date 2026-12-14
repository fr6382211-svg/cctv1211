"""Kontrol PTZ Kamera ONVIF (Pan / Tilt / Zoom & Preset) murni Python stdlib:
SOAP 1.2 + WS-Security PasswordDigest — tanpa dependensi eksternal."""
import base64
import hashlib
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import cam_net

_ONVIF_PORTS = (80, 8000, 8080, 5000, 8899, 2020)
_cache: dict[str, dict] = {}


def _wsse_header(user: str, password: str) -> str:
    if not user:
        return ""
    nonce = os.urandom(16)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    digest_raw = hashlib.sha1(nonce + created.encode("utf-8") + password.encode("utf-8")).digest()
    nonce_b64 = base64.b64encode(nonce).decode("ascii")
    digest_b64 = base64.b64encode(digest_raw).decode("ascii")
    return (
        '<s:Header><Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        "<UsernameToken>"
        f"<Username>{user}</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{digest_b64}</Password>"
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{nonce_b64}</Nonce>"
        f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>'
        "</UsernameToken></Security></s:Header>"
    )


def _soap_call(url: str, body_xml: str, user: str = "", password: str = "", timeout: float = 4.5) -> tuple[bool, str]:
    env = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
        'xmlns:tt="http://www.onvif.org/ver10/schema">'
        f"{_wsse_header(user, password)}"
        f"<s:Body>{body_xml}</s:Body></s:Envelope>"
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=env,
        headers={"Content-Type": "application/soap+xml; charset=utf-8", "User-Agent": "CCTVSatpam-ONVIF/4.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}"
    except Exception as e:
        return False, str(e)


def _discover_endpoint(rtsp_url: str) -> dict | None:
    info = cam_net.parse_rtsp(rtsp_url)
    if not info["valid"]:
        return None
    host = info["host"]
    cached = _cache.get(host)
    if cached and (time.time() - cached["ts"] < 600):
        return cached

    user, pwd = info["user"], info["password"]
    for port in _ONVIF_PORTS:
        if not cam_net.tcp_reachable(host, port, timeout=0.6):
            continue
        base = f"http://{host}:{port}"
        media_url = f"{base}/onvif/media_service"
        ok, xml_txt = _soap_call(media_url, "<trt:GetProfiles/>", user, pwd, timeout=3.0)
        if not ok:
            media_url = f"{base}/onvif/Media"
            ok, xml_txt = _soap_call(media_url, "<trt:GetProfiles/>", user, pwd, timeout=3.0)
        if not ok:
            continue
        m_tok = re.search(r'Profiles[^>]*\btoken="([^"]+)"', xml_txt)
        profile_token = m_tok.group(1) if m_tok else "Profile_1"
        ptz_url = f"{base}/onvif/ptz_service"
        # Uji apakah /onvif/ptz_service merespons; jika 404 coba /onvif/PTZ
        ok_p, _ = _soap_call(ptz_url, f"<tptz:GetPresets><tptz:ProfileToken>{profile_token}</tptz:ProfileToken></tptz:GetPresets>", user, pwd, timeout=3.0)
        if not ok_p:
            alt_ptz = f"{base}/onvif/PTZ"
            ok_a, _ = _soap_call(alt_ptz, f"<tptz:GetPresets><tptz:ProfileToken>{profile_token}</tptz:ProfileToken></tptz:GetPresets>", user, pwd, timeout=3.0)
            if ok_a:
                ptz_url = alt_ptz
        res = {"host": host, "port": port, "ptz_url": ptz_url, "profile": profile_token, "user": user, "password": pwd, "ts": time.time()}
        _cache[host] = res
        return res
    return None


def ptz_move(rtsp_url: str, direction: str, speed: float = 0.5, duration: float = 0.45) -> dict:
    """Gerakkan kamera ONVIF PTZ (left, right, up, down, zoom_in, zoom_out, stop)."""
    ep = _discover_endpoint(rtsp_url)
    if not ep:
        return {
            "ok": False,
            "error": "Layanan ONVIF PTZ tidak ditemukan di kamera ini. Pastikan ONVIF aktif di aplikasi kamera (mis. EZVIZ/Tapo/Hikvision).",
        }
    d = (direction or "").strip().lower()
    sp = max(0.15, min(1.0, float(speed or 0.5)))
    dur = max(0.15, min(1.5, float(duration or 0.45)))
    prof = ep["profile"]

    if d == "stop":
        body = f"<tptz:Stop><tptz:ProfileToken>{prof}</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>"
        ok, msg = _soap_call(ep["ptz_url"], body, ep["user"], ep["password"])
        return {"ok": ok, "message": "Kamera dihentikan." if ok else msg}

    vx, vy, vz = 0.0, 0.0, 0.0
    if d == "left":
        vx = -sp
    elif d == "right":
        vx = sp
    elif d == "up":
        vy = sp
    elif d == "down":
        vy = -sp
    elif d == "zoom_in":
        vz = sp
    elif d == "zoom_out":
        vz = -sp
    else:
        return {"ok": False, "error": f"Arah PTZ tidak dikenal: {direction}"}

    vel_parts = []
    if vx != 0.0 or vy != 0.0:
        vel_parts.append(f'<tt:PanTilt x="{vx:.2f}" y="{vy:.2f}"/>')
    if vz != 0.0:
        vel_parts.append(f'<tt:Zoom x="{vz:.2f}"/>')
    move_body = (
        f"<tptz:ContinuousMove><tptz:ProfileToken>{prof}</tptz:ProfileToken>"
        f"<tptz:Velocity>{''.join(vel_parts)}</tptz:Velocity></tptz:ContinuousMove>"
    )
    ok, msg = _soap_call(ep["ptz_url"], move_body, ep["user"], ep["password"])
    if not ok:
        return {"ok": False, "error": f"Perintah PTZ ditolak kamera: {msg[:140]}"}
    time.sleep(dur)
    stop_body = f"<tptz:Stop><tptz:ProfileToken>{prof}</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>"
    _soap_call(ep["ptz_url"], stop_body, ep["user"], ep["password"])
    return {"ok": True, "message": f"Kamera digeser ({d})."}


def ptz_list_presets(rtsp_url: str) -> dict:
    ep = _discover_endpoint(rtsp_url)
    if not ep:
        return {"ok": False, "presets": [], "error": "ONVIF PTZ belum aktif di kamera."}
    body = f"<tptz:GetPresets><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken></tptz:GetPresets>"
    ok, xml_txt = _soap_call(ep["ptz_url"], body, ep["user"], ep["password"])
    if not ok:
        return {"ok": False, "presets": [], "error": xml_txt[:140]}
    presets = []
    try:
        root = ET.fromstring(xml_txt)
        for el in root.iter():
            if el.tag.endswith("Preset") and el.attrib.get("token"):
                tok = el.attrib["token"]
                nm = ""
                for ch in el:
                    if ch.tag.endswith("Name") and ch.text:
                        nm = ch.text.strip()
                        break
                presets.append({"token": tok, "name": nm or f"Preset {tok}"})
    except Exception:
        pass
    return {"ok": True, "presets": presets[:12], "port": ep["port"]}


def ptz_goto_preset(rtsp_url: str, token: str) -> dict:
    ep = _discover_endpoint(rtsp_url)
    if not ep:
        return {"ok": False, "error": "ONVIF PTZ belum aktif di kamera."}
    clean_tok = re.sub(r"[^a-zA-Z0-9_.-]", "", token or "")
    body = f"<tptz:GotoPreset><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken><tptz:PresetToken>{clean_tok}</tptz:PresetToken></tptz:GotoPreset>"
    ok, msg = _soap_call(ep["ptz_url"], body, ep["user"], ep["password"])
    return {"ok": ok, "message": f"Menuju preset {clean_tok}" if ok else msg[:140]}


def ptz_set_preset(rtsp_url: str, name: str) -> dict:
    ep = _discover_endpoint(rtsp_url)
    if not ep:
        return {"ok": False, "error": "ONVIF PTZ belum aktif di kamera."}
    clean_name = re.sub(r"[<>&\"']", "", (name or "Posisi").strip())[:28] or "Posisi"
    body = f"<tptz:SetPreset><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken><tptz:PresetName>{clean_name}</tptz:PresetName></tptz:SetPreset>"
    ok, msg = _soap_call(ep["ptz_url"], body, ep["user"], ep["password"])
    return {"ok": ok, "message": f"Preset '{clean_name}' disimpan." if ok else msg[:140]}
