"""Layanan PTZ ONVIF & Patroli Terjadwal Otomatis + Kirim Foto 3 Kanal v12.5."""
from __future__ import annotations

import base64
import datetime
import hashlib
import os
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, unescape
from .. import db
from ..settings import IS_VERCEL, cfg
from ..video.watchdog import parse_rtsp, tcp_open

_ONVIF_PORTS = (80, 8000, 8080, 5000, 8899, 2020)
_onvif_cache: dict[str, dict] = {}
_ptz_hw_lock = threading.Lock()
_abort_move = threading.Event()
_moving_until = 0.0
# Patroli dan Sweep 180° sama-sama menggerakkan kamera beruntun: hanya boleh satu pada satu waktu.
sequence_lock = threading.Lock()


def is_moving() -> bool:
    """True selama kamera digerakkan (+ jeda gambar stabil), dipakai detektor agar tidak salah lapor gerakan."""
    return time.time() < _moving_until


def _mark_moving(sec: float):
    global _moving_until
    _moving_until = max(_moving_until, time.time() + sec)


def _wsse_header(user: str, password: str) -> str:
    if not user:
        return ""
    nonce = os.urandom(16)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    digest = hashlib.sha1(nonce + created.encode("utf-8") + password.encode("utf-8")).digest()
    return (
        '<s:Header><Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        f"<UsernameToken><Username>{escape(user)}</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{base64.b64encode(digest).decode('ascii')}</Password>"
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode('ascii')}</Nonce>"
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
        f"{_wsse_header(user, password)}<s:Body>{body_xml}</s:Body></s:Envelope>"
    ).encode("utf-8")
    req = urllib.request.Request(
        url, data=env,
        headers={"Content-Type": "application/soap+xml; charset=utf-8", "User-Agent": "CCTVSatpam-ONVIF/12.5"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}"
    except Exception as e:
        return False, str(e)


def _discover_onvif(rtsp_url: str) -> dict | None:
    info = parse_rtsp(rtsp_url)
    if not info["valid"]:
        return None
    host = info["host"]
    cached = _onvif_cache.get(host)
    if cached and (time.time() - cached["ts"] < 600):
        return cached
    user, pwd = info["user"], info["password"]
    for port in _ONVIF_PORTS:
        if not tcp_open(host, port, timeout=0.6):
            continue
        base = f"http://{host}:{port}"
        ok, xml_txt = _soap_call(f"{base}/onvif/media_service", "<trt:GetProfiles/>", user, pwd, timeout=3.0)
        if not ok:
            ok, xml_txt = _soap_call(f"{base}/onvif/Media", "<trt:GetProfiles/>", user, pwd, timeout=3.0)
        if not ok:
            continue
        m_tok = re.search(r'Profiles[^>]*\btoken="([^"]+)"', xml_txt)
        profile_token = m_tok.group(1) if m_tok else "Profile_1"
        ptz_url = f"{base}/onvif/ptz_service"
        ok_p, _ = _soap_call(ptz_url, f"<tptz:GetPresets><tptz:ProfileToken>{profile_token}</tptz:ProfileToken></tptz:GetPresets>", user, pwd, timeout=3.0)
        if not ok_p:
            alt_ptz = f"{base}/onvif/PTZ"
            ok_a, _ = _soap_call(alt_ptz, f"<tptz:GetPresets><tptz:ProfileToken>{profile_token}</tptz:ProfileToken></tptz:GetPresets>", user, pwd, timeout=3.0)
            if ok_a:
                ptz_url = alt_ptz
        res = {"host": host, "port": port, "ptz_url": ptz_url, "profile": profile_token, "user": user, "password": pwd, "ts": time.time()}
        _onvif_cache[host] = res
        return res
    return None


def _onvif_stop(rtsp_url: str) -> dict:
    """Berhenti sekarang juga: tidak ikut mengantre di belakang gerakan yang justru ingin dihentikan."""
    _abort_move.set()
    ep = _discover_onvif(rtsp_url)
    if not ep:
        return {"ok": False, "error": "ONVIF PTZ belum aktif di kamera."}
    ok, msg = _soap_call(ep["ptz_url"], f"<tptz:Stop><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>", ep["user"], ep["password"])
    return {"ok": ok, "message": "Kamera dihentikan." if ok else msg, "via": "onvif"}


def onvif_move(rtsp_url: str, direction: str, speed: float | None = None, duration: float | None = None) -> dict:
    if (direction or "").strip().lower() == "stop":
        return _onvif_stop(rtsp_url)
    with _ptz_hw_lock:
        _abort_move.clear()
        sp = max(0.15, min(1.0, float(cfg.PTZ_SPEED if speed is None else speed)))
        dur = max(0.15, min(3.0, float(cfg.PTZ_STEP_SEC if duration is None else duration)))
        d = (direction or "").strip().lower()
        _mark_moving(dur + 4.0)
        ep = _discover_onvif(rtsp_url)
        if not ep:
            # Cadangan otomatis via EZVIZ Cloud PTZ jika ONVIF lokal tidak terbuka
            from .ezviz_cloud import ezviz_cloud
            if ezviz_cloud.is_configured():
                ok_c, msg_c = ezviz_cloud.ptz_move(d, speed=max(1, min(9, int(round(sp * 9)))), duration=dur)
                return {"ok": ok_c, "message": msg_c if ok_c else "", "error": "" if ok_c else msg_c, "via": "ezviz_cloud"}
            return {"ok": False, "error": "ONVIF PTZ belum aktif di kamera dan EZVIZ Cloud belum terhubung."}
        prof = ep["profile"]
        vec = {"left": (-sp, 0.0, 0.0), "right": (sp, 0.0, 0.0), "up": (0.0, sp, 0.0), "down": (0.0, -sp, 0.0), "zoom_in": (0.0, 0.0, sp), "zoom_out": (0.0, 0.0, -sp)}.get(d)
        if not vec:
            return {"ok": False, "error": f"Arah PTZ tidak dikenal: {direction}"}
        vx, vy, vz = vec
        parts = ([f'<tt:PanTilt x="{vx:.2f}" y="{vy:.2f}"/>'] if (vx or vy) else []) + ([f'<tt:Zoom x="{vz:.2f}"/>'] if vz else [])
        ok, msg = _soap_call(ep["ptz_url"], f"<tptz:ContinuousMove><tptz:ProfileToken>{prof}</tptz:ProfileToken><tptz:Velocity>{''.join(parts)}</tptz:Velocity></tptz:ContinuousMove>", ep["user"], ep["password"])
        if not ok:
            from .ezviz_cloud import ezviz_cloud
            if ezviz_cloud.is_configured():
                ok_c, msg_c = ezviz_cloud.ptz_move(d, speed=max(1, min(9, int(round(sp * 9)))), duration=dur)
                if ok_c:
                    return {"ok": True, "message": msg_c, "via": "ezviz_cloud"}
            return {"ok": False, "error": f"Perintah PTZ ditolak kamera: {msg[:140]}"}
        aborted = _abort_move.wait(dur)
        _mark_moving(3.0)
        _soap_call(ep["ptz_url"], f"<tptz:Stop><tptz:ProfileToken>{prof}</tptz:ProfileToken><tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>", ep["user"], ep["password"])
        if aborted:
            return {"ok": False, "aborted": True, "error": "Gerakan dihentikan."}
        return {"ok": True, "message": f"Kamera digeser halus ({d}, kecepatan {int(sp*100)}%).", "via": "onvif"}


def onvif_set_preset(rtsp_url: str, name: str, token: str = "") -> dict:
    """Simpan posisi kamera fisik saat ini ke memori preset ONVIF kamera."""
    ep = _discover_onvif(rtsp_url)
    if not ep:
        return {"ok": False, "token": "", "error": "ONVIF PTZ lokal belum aktif."}
    safe_name = re.sub(r"[<>&\"']", "", (name or "Posisi").strip())[:32] or "Posisi"
    tok_xml = f"<tptz:PresetToken>{escape(token)}</tptz:PresetToken>" if token else ""
    body = (
        f"<tptz:SetPreset><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken>"
        f"<tptz:PresetName>{safe_name}</tptz:PresetName>{tok_xml}</tptz:SetPreset>"
    )
    ok, xml_txt = _soap_call(ep["ptz_url"], body, ep["user"], ep["password"])
    if not ok:
        return {"ok": False, "token": "", "error": xml_txt[:140]}
    m = re.search(r"PresetToken[^>]*>([^<]+)<", xml_txt)
    saved_tok = unescape(m.group(1).strip()) if m else token
    if not saved_tok:
        listed = onvif_list_presets(rtsp_url).get("presets") or []
        saved_tok = next((p["token"] for p in reversed(listed) if p["name"] == safe_name), "")
    if not saved_tok:
        return {"ok": False, "token": "", "error": "Kamera tidak memberi nomor preset."}
    return {"ok": True, "token": saved_tok, "message": f"Posisi '{safe_name}' tersimpan di kamera (token {saved_tok})."}


def onvif_remove_preset(rtsp_url: str, token: str) -> dict:
    ep = _discover_onvif(rtsp_url)
    if not ep or not token:
        return {"ok": False, "error": "ONVIF PTZ atau token preset tidak tersedia."}
    clean_tok = escape(token)
    ok, msg = _soap_call(
        ep["ptz_url"],
        f"<tptz:RemovePreset><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken><tptz:PresetToken>{clean_tok}</tptz:PresetToken></tptz:RemovePreset>",
        ep["user"], ep["password"],
    )
    return {"ok": ok, "message": "Preset dihapus dari kamera." if ok else msg[:120]}


def list_saved_presets() -> list[dict]:
    return db.list_ptz_presets()


def save_named_preset(name: str, is_home: bool = False, note: str = "") -> dict:
    """Simpan posisi kamera saat ini dengan nama pilihan user (misal: Pintu, Gerbang, Garasi) + tandai Home."""
    clean_name = (name or "").strip()[:48]
    if not clean_name:
        return {"ok": False, "error": "Nama posisi tidak boleh kosong."}
    existing = db.get_ptz_preset(clean_name)
    hw_res = onvif_set_preset(cfg.RTSP_URL, clean_name, token=(existing or {}).get("onvif_token", ""))
    if not hw_res.get("ok"):
        # Jangan menyimpan nomor karangan: kamera akan diarahkan ke posisi yang salah
        return {"ok": False, "hardware_ok": False, "presets": db.list_ptz_presets(), "error": f"Posisi '{clean_name}' belum tersimpan: {hw_res.get('error') or 'kamera tidak merespons'}"}
    saved = db.upsert_ptz_preset(clean_name, onvif_token=hw_res["token"], is_home=is_home, note=note)
    return {
        "ok": True,
        "hardware_ok": True,
        "preset": saved,
        "presets": db.list_ptz_presets(),
        "message": f"Posisi '{clean_name}'{' (Home Default)' if is_home else ''} tersimpan ke memori kamera.",
    }


def goto_named_preset(preset_id_or_name: int | str) -> dict:
    """Arahkan kamera langsung ke posisi preset yang telah ditentukan user."""
    p = db.get_ptz_preset(preset_id_or_name)
    if not p:
        return {"ok": False, "error": f"Posisi '{preset_id_or_name}' tidak ditemukan."}
    tok = p.get("onvif_token") or ""
    res = onvif_goto_preset(cfg.RTSP_URL, tok)
    if res.get("ok"):
        return {"ok": True, "preset": p, "message": f"Kamera diarahkan ke posisi '{p['name']}'."}
    return {"ok": False, "preset": p, "error": f"Kamera belum merespons preset '{p['name']}': {res.get('error', res.get('message', 'ONVIF offline'))}"}


def goto_home_preset() -> dict:
    home = db.get_home_preset()
    if not home:
        return {"ok": False, "error": "Belum ada Posisi Default (Home). Simpan satu posisi dengan centang 'Jadikan Home'."}
    return goto_named_preset(home["id"])


def delete_named_preset(preset_id_or_name: int | str) -> dict:
    removed = db.delete_ptz_preset(preset_id_or_name)
    if not removed:
        return {"ok": False, "error": "Posisi tidak ditemukan."}
    if removed.get("onvif_token"):
        onvif_remove_preset(cfg.RTSP_URL, removed["onvif_token"])
    return {"ok": True, "removed": removed, "presets": db.list_ptz_presets(), "message": f"Posisi '{removed['name']}' dihapus."}


def onvif_list_presets(rtsp_url: str) -> dict:
    ep = _discover_onvif(rtsp_url)
    if not ep:
        return {"ok": False, "presets": [], "error": "ONVIF PTZ belum aktif."}
    ok, xml_txt = _soap_call(ep["ptz_url"], f"<tptz:GetPresets><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken></tptz:GetPresets>", ep["user"], ep["password"])
    if not ok:
        return {"ok": False, "presets": [], "error": xml_txt[:140]}
    presets = []
    try:
        for el in ET.fromstring(xml_txt).iter():
            if el.tag.endswith("Preset") and el.attrib.get("token"):
                nm = next((ch.text.strip() for ch in el if ch.tag.endswith("Name") and ch.text), "")
                presets.append({"token": el.attrib["token"], "name": nm or f"Preset {el.attrib['token']}"})
    except Exception:
        pass
    return {"ok": True, "presets": presets[:12]}


def onvif_goto_preset(rtsp_url: str, token: str) -> dict:
    ep = _discover_onvif(rtsp_url)
    if not ep:
        return {"ok": False, "error": "ONVIF PTZ belum aktif."}
    clean_tok = escape((token or "").strip())
    if not clean_tok:
        return {"ok": False, "error": "Posisi ini belum pernah tersimpan di kamera. Simpan ulang posisinya."}
    _mark_moving(8.0)
    ok, msg = _soap_call(ep["ptz_url"], f"<tptz:GotoPreset><tptz:ProfileToken>{ep['profile']}</tptz:ProfileToken><tptz:PresetToken>{clean_tok}</tptz:PresetToken></tptz:GotoPreset>", ep["user"], ep["password"])
    return {"ok": ok, "message": f"Menuju preset {clean_tok}" if ok else msg[:140]}


class PTZPatrolService:
    def __init__(self, is_person_active_fn=None, grab_photo_fn=None, send_photo_fn=None):
        self._is_person_active_fn = is_person_active_fn
        self._grab_photo_fn = grab_photo_fn
        self._send_photo_fn = send_photo_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cycle_lock = threading.Lock()
        self.state = {
            "enabled": cfg.PTZ_PATROL_ENABLED,
            "time_start": cfg.PTZ_PATROL_START,
            "time_end": cfg.PTZ_PATROL_END,
            "interval_min": cfg.PTZ_PATROL_INTERVAL_MIN,
            "mode": cfg.PTZ_PATROL_MODE,
            "step_sec": cfg.PTZ_PATROL_STEP_SEC,
            "send_photo": cfg.PTZ_PATROL_SEND_PHOTO,
            "in_active_hours": False,
            "last_time": "",
            "last_msg": "Menunggu jadwal patroli",
            "last_channels": {},
            "cycles": 0,
        }

    def in_window(self, now_hhmm: str | None = None) -> bool:
        s, e = (cfg.PTZ_PATROL_START or "00:00").strip(), (cfg.PTZ_PATROL_END or "23:59").strip()
        if s == e or (s == "00:00" and e in ("23:59", "24:00")):
            return True
        cur = now_hhmm or datetime.datetime.now().strftime("%H:%M")
        return (cur >= s or cur <= e) if s > e else (s <= cur <= e)

    def status(self) -> dict:
        d = dict(self.state)
        d.update({
            "enabled": cfg.PTZ_PATROL_ENABLED,
            "time_start": cfg.PTZ_PATROL_START,
            "time_end": cfg.PTZ_PATROL_END,
            "interval_min": cfg.PTZ_PATROL_INTERVAL_MIN,
            "mode": cfg.PTZ_PATROL_MODE,
            "step_sec": cfg.PTZ_PATROL_STEP_SEC,
            "send_photo": cfg.PTZ_PATROL_SEND_PHOTO,
            "in_active_hours": self.in_window(),
        })
        return d

    def move(self, direction: str, duration: float | None = None) -> dict:
        d = (direction or "right").strip().lower()
        if d not in ("left", "right", "up", "down", "zoom_in", "zoom_out"):
            return {"ok": False, "message": f"Arah PTZ tidak dikenal: {direction}"}
        if not cfg.RTSP_URL:
            return {"ok": False, "message": "RTSP_URL kamera belum diatur."}
        try:
            dur = max(0.15, min(3.0, float(cfg.PTZ_STEP_SEC if duration is None else duration)))
            res = onvif_move(cfg.RTSP_URL, d, speed=cfg.PTZ_SPEED, duration=dur)
            ok = bool(res.get("ok"))
            msg = str(res.get("message") or res.get("error") or f"PTZ {d}")
            return {"ok": ok, "message": msg}
        except Exception as e:
            return {"ok": False, "message": f"PTZ belum siap: {e}"}

    def stop(self) -> dict:
        if not cfg.RTSP_URL:
            return {"ok": False, "message": "RTSP_URL kamera belum diatur."}
        try:
            res = onvif_move(cfg.RTSP_URL, "stop")
            return {"ok": bool(res.get("ok")), "message": str(res.get("message") or res.get("error") or "PTZ berhenti")}
        except Exception as e:
            return {"ok": False, "message": f"PTZ belum siap: {e}"}

    def update_patrol(
        self,
        enabled: bool,
        time_start: str,
        time_end: str,
        interval_min: int,
        mode: str,
        step_sec: float,
        send_photo: bool | None = None,
    ) -> dict:
        m = mode if mode in ("sweep", "presets", "step") else "sweep"
        updates = {
            "PTZ_PATROL_ENABLED": "1" if enabled else "0",
            "PTZ_PATROL_START": (time_start or "00:00")[:5],
            "PTZ_PATROL_END": (time_end or "23:59")[:5],
            "PTZ_PATROL_INTERVAL_MIN": str(max(5, min(180, int(interval_min or 30)))),
            "PTZ_PATROL_MODE": m,
            "PTZ_PATROL_STEP_SEC": str(max(0.3, min(5.0, float(step_sec or 1.2)))),
        }
        if send_photo is not None:
            updates["PTZ_PATROL_SEND_PHOTO"] = "1" if send_photo else "0"
        cfg.update_env(updates)
        return self.status()

    def _default_grab_photo(self) -> bytes | None:
        from ..video.detector import detector
        from ..video.hub import hub
        jpg = hub.snapshot_jpeg(timeout=4.0)
        if jpg:
            return jpg
        return detector.latest_jpg or None

    def _rotate_sweep(self) -> tuple[bool, str]:
        dur = max(0.3, min(2.5, float(cfg.PTZ_PATROL_STEP_SEC or 1.2)))
        mode = cfg.PTZ_PATROL_MODE
        if mode == "presets" and cfg.RTSP_URL:
            try:
                pr = onvif_list_presets(cfg.RTSP_URL)
                presets = pr.get("presets") or []
                if pr.get("ok") and len(presets) >= 2:
                    for p in presets[:4]:
                        onvif_goto_preset(cfg.RTSP_URL, p["token"])
                        time.sleep(2.5)
                    onvif_goto_preset(cfg.RTSP_URL, presets[0]["token"])
                    time.sleep(2.0)
                    return True, f"Patroli {len(presets[:4])} preset kamera selesai"
            except Exception:
                pass
        if mode == "step":
            dirs = ("left", "right", "up", "down")
            d = dirs[int(self.state["cycles"]) % len(dirs)]
            r = self.move(d, duration=dur)
            if r["ok"]:
                time.sleep(2.0)
            return r["ok"], r["message"]

        # Default "sweep": Putar Kiri -> Kanan -> kembali Tengah agar seluruh lokasi terpantau
        r_left = self.move("left", duration=dur)
        if not r_left["ok"]:
            return False, r_left["message"]
        time.sleep(2.0)
        self.move("right", duration=min(3.0, dur * 2.0))
        time.sleep(2.0)
        self.move("left", duration=dur)
        time.sleep(2.0)
        return True, "Putaran lokasi Kiri → Kanan → Tengah selesai"

    def run_cycle_once(self, send_photo: bool | None = None) -> dict:
        if IS_VERCEL:
            return {"ok": False, "message": "Patroli PTZ harus dijalankan di laptop server rumah."}
        if not self._cycle_lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "message": "Patroli kamera sedang berlangsung, tunggu beberapa detik."}
        if not sequence_lock.acquire(blocking=False):
            self._cycle_lock.release()
            return {"ok": False, "busy": True, "message": "Kamera sedang menjalankan Sweep 180°, tunggu sebentar."}
        try:
            ptz_ok, ptz_msg = self._rotate_sweep()
            should_send = cfg.PTZ_PATROL_SEND_PHOTO if send_photo is None else bool(send_photo)
            jpg: bytes | None = None
            channels: dict = {}
            photo_captured = False

            if should_send:
                grab_fn = self._grab_photo_fn or self._default_grab_photo
                try:
                    jpg = grab_fn()
                except Exception:
                    jpg = None
                photo_captured = bool(jpg)
                now_str = datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S")
                cap = (
                    f"🔄 Patroli CCTV Otomatis ({now_str})\n"
                    f"• Kamera: {cfg.CAMERA_ID} (jadwal tiap {cfg.PTZ_PATROL_INTERVAL_MIN} menit)\n"
                    f"• Putaran lokasi: {'✅ ' + ptz_msg if ptz_ok else '⚠️ ' + ptz_msg + ' (tetap kirim foto)'}"
                )
                if callable(self._send_photo_fn):
                    res_send = self._send_photo_fn(jpg, cap)
                else:
                    from . import notifier
                    res_send = notifier.send_patrol_photo_all(jpg, cap)
                channels = {
                    "telegram": bool((res_send or {}).get("telegram")),
                    "discord": bool((res_send or {}).get("discord")),
                    "whatsapp": bool((res_send or {}).get("whatsapp")),
                }

            sent_list = [k for k, v in channels.items() if v]
            summary = ptz_msg if ptz_ok else f"PTZ: {ptz_msg}"
            if should_send:
                if sent_list:
                    summary += f" | Foto terkirim ke: {', '.join(sent_list)}"
                else:
                    summary += " | Foto gagal terkirim ke 3 kanal"

            self.state["last_time"] = datetime.datetime.now().strftime("%H:%M:%S")
            self.state["last_msg"] = summary
            self.state["last_channels"] = channels
            if ptz_ok or any(channels.values()):
                self.state["cycles"] += 1

            try:
                db.record_audit("system", "system", "ptz_patrol_cycle", summary[:220])
            except Exception:
                pass

            return {
                "ok": bool(ptz_ok or any(channels.values())),
                "ptz_ok": ptz_ok,
                "photo_captured": photo_captured,
                "channels": channels,
                "message": summary,
            }
        finally:
            sequence_lock.release()
            self._cycle_lock.release()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v10-ptz-patrol")
        self._thread.start()

    def _loop(self):
        last_run = 0.0
        # Beri jeda 25 detik saat boot awal agar go2rtc & detektor sudah punya frame
        self._stop.wait(25.0)
        while not self._stop.is_set():
            try:
                if cfg.PTZ_PATROL_ENABLED and self.in_window():
                    now = time.time()
                    if now - last_run >= cfg.PTZ_PATROL_INTERVAL_MIN * 60:
                        if callable(self._is_person_active_fn) and self._is_person_active_fn():
                            self.state["last_msg"] = "Ditunda sementara (ada orang terdeteksi)"
                        else:
                            if not self.run_cycle_once().get("busy"):
                                last_run = now
            except Exception:
                pass
            self._stop.wait(20.0)


ptz_patrol = PTZPatrolService()
