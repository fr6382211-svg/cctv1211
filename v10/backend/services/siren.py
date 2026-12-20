"""Layanan Sirine Darurat Terus-Menerus, Lampu Sorot CCTV & Mode Penglihatan Malam (v14.0).
- Menggunakan file sirine khusus dari user: v10/backend/assets/siren_custom.mp3
- Sirine berbunyi TERUS-MENERUS (looping) hingga dihentikan manual oleh Admin/User lewat Aplikasi atau Telegram
- Lampu sorot CCTV dinyalakan otomatis saat sirine aktif (atau manual) via ISAPI EZVIZ/Hikvision & ONVIF Imaging
- Mengulang pengiriman notifikasi darurat ke Telegram/Discord/WA selama sirine belum dimatikan
- Mendukung mode penglihatan malam (auto, enhance, ir, color, off) + aksi saat orang terdeteksi (siaga / normal)"""
from __future__ import annotations

import datetime
import hashlib
import pathlib
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from .. import db
from ..settings import IS_VERCEL, V10_DIR, cfg, find_ffmpeg
from ..video.watchdog import parse_rtsp, tcp_open

SIREN_MP3_PATH = V10_DIR / "backend" / "assets" / "siren_custom.mp3"
_ISAPI_PORTS = (80, 8000, 8080)


def _http_digest_put(url: str, xml_body: str, user: str, password: str, timeout: float = 3.5) -> tuple[bool, str]:
    data = xml_body.encode("utf-8")
    headers = {"Content-Type": "application/xml; charset=UTF-8", "User-Agent": "CCTVSatpam-v14"}
    req = urllib.request.Request(url, data=data, headers=headers, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status in (200, 201, 204), f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        if e.code != 401 or not user:
            return False, f"HTTP {e.code}"
        auth_hdr = e.headers.get("WWW-Authenticate") or ""
        m_r = re.search(r'realm="([^"]+)"', auth_hdr, re.I)
        m_n = re.search(r'nonce="([^"]+)"', auth_hdr, re.I)
        if not (m_r and m_n):
            return False, "HTTP 401 (tanpa challenge digest)"
        parsed = urllib.parse.urlsplit(url)
        uri = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        realm, nonce = m_r.group(1), m_n.group(1)
        ha1 = hashlib.md5(f"{user}:{realm}:{password}".encode("utf-8")).hexdigest()
        ha2 = hashlib.md5(f"PUT:{uri}".encode("utf-8")).hexdigest()
        resp = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode("utf-8")).hexdigest()
        headers["Authorization"] = (
            f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{resp}"'
        )
        req2 = urllib.request.Request(url, data=data, headers=headers, method="PUT")
        try:
            with urllib.request.urlopen(req2, timeout=timeout) as r2:
                return r2.status in (200, 201, 204), f"HTTP {r2.status}"
        except Exception as ex:
            return False, str(ex)
    except Exception as ex:
        return False, str(ex)


def set_camera_light(on: bool, rtsp_url: str = "") -> tuple[bool, str]:
    """Nyalakan/matikan lampu sorot (Supplement/White Light) di kamera EZVIZ/Hikvision via ISAPI."""
    src = (rtsp_url or cfg.RTSP_URL or "").strip()
    info = parse_rtsp(src)
    if not info["valid"]:
        return False, "RTSP kamera belum diatur."
    host, user, pwd = info["host"], info["user"], info["password"]
    payloads = [
        (
            "/ISAPI/System/Video/inputs/channels/1/supplementLight",
            f'<?xml version="1.0" encoding="UTF-8"?><SupplementLight><supplementLightMode>{"colorVuWhiteLight" if on else "close"}</supplementLightMode><enabled>{"true" if on else "false"}</enabled><whiteLightBrightness>{"100" if on else "0"}</whiteLightBrightness></SupplementLight>',
        ),
        (
            "/ISAPI/Image/channels/1/supplementLight",
            f'<?xml version="1.0" encoding="UTF-8"?><SupplementLight><enabled>{"true" if on else "false"}</enabled></SupplementLight>',
        ),
        (
            "/ISAPI/Image/channels/1/IrcutFilter",
            f'<?xml version="1.0" encoding="UTF-8"?><IrcutFilter><IrcutFilterType>{"day" if on else "auto"}</IrcutFilterType></IrcutFilter>',
        ),
    ]
    last_err = "Port HTTP/ISAPI kamera (80/8000/8080) tidak terbuka"
    for port in _ISAPI_PORTS:
        if not tcp_open(host, port, timeout=0.6):
            continue
        for ep, xml_body in payloads:
            ok, msg = _http_digest_put(f"http://{host}:{port}{ep}", xml_body, user, pwd, timeout=3.0)
            if ok:
                return True, f"Lampu CCTV {'MENYALA' if on else 'DIMATIKAN'} (port {port})"
            last_err = f"port {port}: {msg}"
    return False, f"Lampu CCTV lokal tidak merespons ({last_err})"


def apply_camera_night_vision(mode: str, rtsp_url: str = "") -> tuple[bool, str]:
    """Atur filter IR / penglihatan malam di kamera fisik via ISAPI (bila tersedia)."""
    src = (rtsp_url or cfg.RTSP_URL or "").strip()
    info = parse_rtsp(src)
    if not info["valid"]:
        return False, "RTSP kamera belum diatur."
    ir_type = "night" if mode == "ir" else ("day" if mode in ("off", "color") else "auto")
    host, user, pwd = info["host"], info["user"], info["password"]
    xml_body = f'<?xml version="1.0" encoding="UTF-8"?><IrcutFilter><IrcutFilterType>{ir_type}</IrcutFilterType></IrcutFilter>'
    for port in _ISAPI_PORTS:
        if not tcp_open(host, port, timeout=0.6):
            continue
        ok, _ = _http_digest_put(f"http://{host}:{port}/ISAPI/Image/channels/1/IrcutFilter", xml_body, user, pwd, timeout=3.0)
        if ok:
            if mode == "color":
                set_camera_light(True, src)
            return True, f"Mode malam kamera disetel ke '{mode}'."
    return False, "Mode malam diterapkan di filter aplikasi & server (ISAPI kamera tidak aktif)."


class SirenService:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._loop_thread: threading.Thread | None = None
        self._cam_proc: subprocess.Popen | None = None
        self._state = {
            "active": False,
            "mode": "idle",  # idle | auto | manual
            "reason": "",
            "triggered_by": "",
            "started_at": "",
            "started_ts": 0.0,
            "stopped_by": "",
            "stopped_at": "",
            "light_active": False,
            "light_auto_turned_on": False,
            "light_last_msg": "Standby",
            "cam_siren_active": False,
            "repeat_count": 0,
        }

    def siren_file(self) -> pathlib.Path:
        return SIREN_MP3_PATH

    def is_night_time(self, now_hhmm: str | None = None) -> bool:
        s, e = (cfg.NIGHT_START or "18:00")[:5], (cfg.NIGHT_END or "06:00")[:5]
        cur = now_hhmm or datetime.datetime.now().strftime("%H:%M")
        return (cur >= s or cur <= e) if s > e else (s <= cur <= e)

    def status(self) -> dict:
        with self._lock:
            d = dict(self._state)
        d.update({
            "siren_active": d["active"],
            "auto_enabled": bool(cfg.SIREN_AUTO_ENABLED),
            "light_auto": bool(cfg.SIREN_LIGHT_AUTO),
            "push_camera": bool(cfg.SIREN_PUSH_CAMERA),
            "night_vision_mode": cfg.NIGHT_VISION_MODE,
            "night_start": cfg.NIGHT_START,
            "night_end": cfg.NIGHT_END,
            "night_person_action": cfg.NIGHT_PERSON_ACTION,
            "camera_light_mode": cfg.CAMERA_LIGHT_MODE,
            "siren_file_ready": SIREN_MP3_PATH.is_file(),
            "siren_url": "/api/siren/sound.mp3",
            "elapsed_sec": int(time.time() - d["started_ts"]) if d["active"] and d["started_ts"] else 0,
        })
        return d

    def set_light(self, on: bool, by: str = "manual", *, hardware_fn=None) -> dict:
        fn = hardware_fn or set_camera_light
        ok, msg = (False, "Mode Vercel") if IS_VERCEL else fn(on)
        with self._lock:
            self._state["light_active"] = bool(on)
            self._state["light_last_msg"] = msg
            if by != "auto_alarm":
                self._state["light_auto_turned_on"] = False
        try:
            db.record_audit(by, "admin" if by != "auto_alarm" else "system", "camera_light", f"on={on} ({msg})")
        except Exception:
            pass
        return {"ok": True, "hardware_ok": ok, "light_active": bool(on), "message": msg}

    def trigger_alarm(
        self,
        reason: str = "Bahaya / Maling terdeteksi!",
        by: str = "auto_detector",
        mode: str = "auto",
        turn_on_light: bool | None = None,
        *,
        hardware_light_fn=None,
        notify_fn=None,
        start_loop: bool = True,
    ) -> dict:
        want_light = cfg.SIREN_LIGHT_AUTO if turn_on_light is None else bool(turn_on_light)
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        now_ts = time.time()
        with self._lock:
            already = self._state["active"]
            self._state["active"] = True
            self._state["mode"] = mode if mode in ("auto", "manual") else "auto"
            self._state["reason"] = reason[:200]
            self._state["triggered_by"] = by[:60]
            if not already:
                self._state["started_at"] = now_s
                self._state["started_ts"] = now_ts
                self._state["repeat_count"] = 0
            self._stop_evt.clear()

        light_msg = ""
        if want_light and not IS_VERCEL:
            fn = hardware_light_fn or set_camera_light
            ok_l, light_msg = fn(True)
            with self._lock:
                self._state["light_active"] = True
                self._state["light_auto_turned_on"] = True
                self._state["light_last_msg"] = light_msg if ok_l else f"Aktif (software) · {light_msg}"

        try:
            db.record_audit(by, "system" if mode == "auto" else "admin", "siren_on", f"[{mode}] {reason}")
        except Exception:
            pass

        if not already:
            if callable(notify_fn):
                notify_fn(self.status())
            else:
                self._notify_alarm_async(is_repeat=False)

        if start_loop and not IS_VERCEL and not (self._loop_thread and self._loop_thread.is_alive()):
            self._loop_thread = threading.Thread(target=self._alarm_loop, daemon=True, name="v14-siren-loop")
            self._loop_thread.start()

        return {"ok": True, "already_active": already, "siren": self.status()}

    def stop_alarm(
        self,
        by: str = "admin",
        turn_off_auto_light: bool = True,
        *,
        hardware_light_fn=None,
        notify_fn=None,
    ) -> dict:
        self._stop_evt.set()
        self._kill_cam_siren()
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            was_active = self._state["active"]
            was_auto_light = self._state["light_auto_turned_on"]
            self._state["active"] = False
            self._state["mode"] = "idle"
            self._state["stopped_by"] = by[:60]
            self._state["stopped_at"] = now_s
            self._state["cam_siren_active"] = False

        if turn_off_auto_light and was_auto_light and cfg.CAMERA_LIGHT_MODE != "on" and not IS_VERCEL:
            fn = hardware_light_fn or set_camera_light
            _, lmsg = fn(False)
            with self._lock:
                self._state["light_active"] = False
                self._state["light_auto_turned_on"] = False
                self._state["light_last_msg"] = lmsg

        try:
            db.record_audit(by, "admin", "siren_off", f"Sirine dimatikan oleh {by}")
        except Exception:
            pass

        if was_active:
            if callable(notify_fn):
                notify_fn(self.status())
            else:
                self._notify_stopped_async(by)

        return {"ok": True, "was_active": was_active, "siren": self.status()}

    def _kill_cam_siren(self):
        proc = self._cam_proc
        self._cam_proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _spawn_camera_siren_loop(self):
        if not (cfg.SIREN_PUSH_CAMERA and SIREN_MP3_PATH.is_file() and cfg.RTSP_URL):
            return
        ff = find_ffmpeg()
        if not ff:
            return
        if self._cam_proc and self._cam_proc.poll() is None:
            return
        dst = f"rtsp://127.0.0.1:{cfg.GO2RTC_RTSP_PORT}/cam_main"
        cmd = [
            ff, "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-re",
            "-i", str(SIREN_MP3_PATH),
            "-vn", "-af", "volume=1.6,alimiter=limit=0.95",
            "-ar", "8000", "-ac", "1", "-c:a", "pcm_alaw",
            "-rtsp_transport", "tcp", "-f", "rtsp", dst,
        ]
        try:
            self._cam_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._state["cam_siren_active"] = True
        except Exception:
            with self._lock:
                self._state["cam_siren_active"] = False

    def _notify_alarm_async(self, is_repeat: bool = False):
        def _send():
            try:
                from . import notifier
                from ..video.detector import detector
                from ..video.hub import hub
                st = self.status()
                prefix = "🚨🚨 [PENGINGAT SIRINE MASIH MENYALA]" if is_repeat else "🚨🚨 ALARM SIRINE DARURAT AKTIF!"
                txt = (
                    f"{prefix}\n"
                    f"• Alasan: {st['reason']}\n"
                    f"• Mode: {st['mode'].upper()} | Dipicu: {st['triggered_by']}\n"
                    f"• Waktu Mulai: {st['started_at']}\n"
                    f"• Lampu CCTV: {'💡 MENYALA' if st['light_active'] else 'Standby'}\n\n"
                    "Sirine akan TERUS BERBUNYI sampai Anda menekannya mati!"
                )
                jpg = (detector.latest_jpg if detector.latest_jpg else None) or hub.snapshot_jpeg(timeout=2.5) or b""
                notifier.send_siren_alarm_all(txt, jpg_bytes=jpg)
            except Exception:
                pass
        threading.Thread(target=_send, daemon=True, name="v14-siren-notify").start()

    def _notify_stopped_async(self, by: str):
        def _send():
            try:
                from . import notifier
                txt = f"✅ Sirine darurat & lampu otomatis telah DIMATIKAN oleh: {by}.\nSistem kembali berjaga normal."
                notifier.send_telegram_text(txt, reply_markup=notifier.alert_quick_markup())
                if cfg.DISCORD_WEBHOOK_URL:
                    notifier.send_discord_message("✅ Sirine Dimatikan", txt, suspicious=False)
                if cfg.FONNTE_TOKEN and cfg.WA_TARGET:
                    notifier.send_whatsapp_fonnte(txt)
            except Exception:
                pass
        threading.Thread(target=_send, daemon=True, name="v14-siren-stop-notify").start()

    def _alarm_loop(self):
        last_notify = time.time()
        self._spawn_camera_siren_loop()
        while not self._stop_evt.is_set():
            with self._lock:
                if not self._state["active"]:
                    break
            # Jaga agar stream sirine ke speaker kamera terus looping bila ffmpeg keluar
            if cfg.SIREN_PUSH_CAMERA and (self._cam_proc is None or self._cam_proc.poll() is not None):
                self._spawn_camera_siren_loop()
            now = time.time()
            if now - last_notify >= cfg.SIREN_REPEAT_NOTIFY_SEC:
                last_notify = now
                with self._lock:
                    self._state["repeat_count"] += 1
                self._notify_alarm_async(is_repeat=True)
            self._stop_evt.wait(3.0)
        self._kill_cam_siren()


siren = SirenService()
