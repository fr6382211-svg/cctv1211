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
_ISAPI_PORTS = (80, 8080, 8000)
_WAV_LOCK = threading.Lock()


def ensure_loud_wav() -> pathlib.Path | None:
    """Konversi siren_custom.mp3 -> siren_loud_8k.wav (8kHz mono, volume +7dB) sekali saja.
    Dipakai oleh winsound (speaker laptop server, instan & loop murni) dan go2rtc backchannel (PCMU/8000 tanpa delay decode)."""
    if not SIREN_MP3_PATH.is_file():
        return None
    out = cfg.DATA_DIR / "siren_loud_8k.wav"
    with _WAV_LOCK:
        if out.is_file() and out.stat().st_size > 10_000 and out.stat().st_mtime >= SIREN_MP3_PATH.stat().st_mtime:
            return out
        ff = find_ffmpeg()
        if not ff:
            return None
        try:
            cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = cfg.DATA_DIR / ".siren_loud_8k.tmp.wav"
            cmd = [
                ff, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(SIREN_MP3_PATH),
                "-vn", "-af", "volume=2.2,alimiter=limit=0.95",
                "-ar", "8000", "-ac", "1", "-c:a", "pcm_s16le",
                str(tmp),
            ]
            r = subprocess.run(cmd, timeout=20, capture_output=True)
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 10_000:
                tmp.replace(out)
                return out
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
    return None


def _start_server_speaker_loop(wav_path: pathlib.Path | None) -> tuple[bool, str]:
    """Putar sirine looping instan di speaker laptop server (Windows winsound stdlib, 0 dependensi)."""
    if not cfg.SIREN_PLAY_SERVER:
        return False, "Nonaktif (SIREN_PLAY_SERVER=0)"
    if not wav_path or not wav_path.is_file():
        return False, "File WAV sirine belum siap (FFmpeg tidak ditemukan)"
    try:
        import winsound  # type: ignore
        winsound.PlaySound(str(wav_path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
        return True, "BERBUNYI (looping speaker laptop server)"
    except Exception as e:
        return False, f"Speaker server tidak tersedia ({str(e)[:80]})"


def _stop_server_speaker():
    try:
        import winsound  # type: ignore
        winsound.PlaySound(None, 0)
    except Exception:
        pass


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
    """Nyalakan/matikan lampu sorot kamera EZVIZ: prioritas EZVIZ Cloud API (pyezvizapi), lalu fallback ISAPI lokal."""
    from .ezviz_cloud import ezviz_cloud

    cloud_err = ""
    if ezviz_cloud.is_configured():
        ok_c, msg_c = ezviz_cloud.set_light(on)
        if ok_c:
            return True, msg_c
        cloud_err = msg_c

    src = (rtsp_url or cfg.RTSP_URL or "").strip()
    info = parse_rtsp(src)
    if not info["valid"]:
        return False, cloud_err or "RTSP kamera belum diatur."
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
    last_err = "Port HTTP/ISAPI kamera (80/8080) tidak terbuka"
    saw_10054 = False
    for port in _ISAPI_PORTS:
        if not tcp_open(host, port, timeout=0.6):
            continue
        for ep, xml_body in payloads:
            ok, msg = _http_digest_put(f"http://{host}:{port}{ep}", xml_body, user, pwd, timeout=3.0)
            if ok:
                return True, f"Lampu CCTV {'MENYALA' if on else 'DIMATIKAN'} (port {port})"
            if "10054" in msg and port == 8000:
                saw_10054 = True
                break
            last_err = f"port {port}: {msg}"
    if cloud_err:
        return False, cloud_err
    if saw_10054:
        return False, "Port 8000 adalah SDK biner EZVIZ (bukan HTTP ISAPI). Isi akun EZVIZ Cloud (/ezviz set <email> <password>) untuk menyalakan lampu fisik!"
    return False, f"Lampu CCTV lokal tidak merespons ({last_err})"


def apply_camera_night_vision(mode: str, rtsp_url: str = "") -> tuple[bool, str]:
    """Atur filter IR / penglihatan malam di kamera fisik via EZVIZ Cloud (prioritas) atau ISAPI lokal."""
    from .ezviz_cloud import ezviz_cloud

    if ezviz_cloud.is_configured():
        ok_c, msg_c = ezviz_cloud.set_night_vision(mode)
        if ok_c:
            return True, msg_c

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


AUTO_SNOOZE_SEC = 120.0  # setelah dimatikan orang, sirine otomatis tidak langsung berbunyi lagi (notifikasi tetap jalan)


class SirenService:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._loop_thread: threading.Thread | None = None
        self._light_lock = threading.Lock()
        self._snooze_until = 0.0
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
            "cam_siren_msg": "Standby",
            "server_siren_active": False,
            "server_siren_msg": "Standby",
            "ezviz_siren_active": False,
            "ezviz_siren_msg": "",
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
            self._state["light_active"] = bool(on and ok)
            self._state["light_last_msg"] = msg
            if by != "auto_alarm":
                self._state["light_auto_turned_on"] = False
        try:
            db.record_audit(by, "admin" if by != "auto_alarm" else "system", "camera_light", f"on={on}, hw={ok} ({msg})")
        except Exception:
            pass
        return {"ok": ok, "hardware_ok": ok, "light_active": bool(on and ok), "message": msg}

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
        if mode == "auto" and now_ts < self._snooze_until:
            return {"ok": True, "snoozed": True, "already_active": False, "siren": self.status()}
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
                self._stop_evt = threading.Event()  # milik alarm ini saja; loop alarm lama memegang event-nya sendiri
            stop_evt = self._stop_evt

        if want_light and not IS_VERCEL and not already:
            if hardware_light_fn:
                self._auto_light(True, hardware_light_fn, stop_evt)
            else:
                # Perintah lampu bisa menunggu jaringan belasan detik: jangan menahan detektor
                threading.Thread(target=self._auto_light, args=(True, set_camera_light, stop_evt), daemon=True, name="v14-siren-light").start()

        try:
            db.record_audit(by, "system" if mode == "auto" else "admin", "siren_on", f"[{mode}] {reason}")
        except Exception:
            pass

        if not already:
            if callable(notify_fn):
                notify_fn(self.status())
            else:
                self._notify_alarm_async(is_repeat=False)

        if start_loop and not IS_VERCEL and not (already and self._loop_thread and self._loop_thread.is_alive()):
            self._loop_thread = threading.Thread(target=self._alarm_loop, args=(stop_evt,), daemon=True, name="v14-siren-loop")
            self._loop_thread.start()

        return {"ok": True, "already_active": already, "siren": self.status()}

    def _auto_light(self, on: bool, fn, stop_evt: threading.Event | None = None):
        with self._light_lock:
            if on and stop_evt is not None and stop_evt.is_set():
                return  # alarm sudah dimatikan sebelum lampu sempat menyala
            ok, msg = fn(on)
            with self._lock:
                self._state["light_active"] = bool(on and ok)
                self._state["light_auto_turned_on"] = bool(on and ok)
                self._state["light_last_msg"] = msg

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
            if was_active:
                self._snooze_until = time.time() + AUTO_SNOOZE_SEC
            self._state["active"] = False
            self._state["mode"] = "idle"
            self._state["stopped_by"] = by[:60]
            self._state["stopped_at"] = now_s
            self._state["cam_siren_active"] = False
            self._state["server_siren_active"] = False
            self._state["server_siren_msg"] = "Dimatikan"

        if turn_off_auto_light and cfg.CAMERA_LIGHT_MODE != "on" and not IS_VERCEL:
            if hardware_light_fn:
                if was_auto_light:
                    self._auto_light(False, hardware_light_fn)
            elif was_active:
                def _off():
                    with self._light_lock:  # tunggu perintah "nyala" yang mungkin masih berjalan
                        lit = self._state["light_auto_turned_on"] and not self._state["active"]
                    if lit:
                        self._auto_light(False, set_camera_light)
                threading.Thread(target=_off, daemon=True, name="v14-siren-light-off").start()

        try:
            from .ezviz_cloud import ezviz_cloud
            if not IS_VERCEL and ezviz_cloud.is_configured() and self._state.get("ezviz_siren_active"):
                ezviz_cloud.set_alarm_sound(False)
            with self._lock:
                self._state["ezviz_siren_active"] = False
                self._state["ezviz_siren_msg"] = ""
        except Exception:
            pass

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
        _stop_server_speaker()
        try:
            from ..video.hub import hub
            hub.stop_audio_to_camera()
        except Exception:
            pass

    def _push_camera_siren_once(self) -> tuple[bool, str]:
        """Kirim audio sirine khusus ke speaker fisik kamera via go2rtc backchannel (PCMU/8000 atau AAC).
        Memprioritaskan WAV 8kHz keras (/api/siren/loud.wav, bebas spasi & tanpa delay transcode)."""
        if not (cfg.SIREN_PUSH_CAMERA and SIREN_MP3_PATH.is_file()):
            return False, "Sirine kamera nonaktif atau file MP3 tidak ditemukan."
        from ..video.hub import hub
        wav = ensure_loud_wav()
        ep = "/api/siren/loud.wav" if wav else "/api/siren/sound.mp3"
        local_url = f"http://127.0.0.1:{cfg.V10_PORT}{ep}"
        used_codec = "pcmu"
        ok, msg = hub.play_audio_to_camera(local_url, codec="pcmu", is_file=True)
        if not ok:
            used_codec = "aac"
            ok, msg = hub.play_audio_to_camera(local_url, codec="aac", is_file=True)
        label = "PCMU/8000" if used_codec == "pcmu" else "AAC/16000"
        with self._lock:
            self._state["cam_siren_active"] = bool(ok)
            self._state["cam_siren_msg"] = f"Diputar ke speaker kamera ({label}, {'WAV' if wav else 'MP3'})" if ok else f"Gagal ke speaker kamera: {msg}"
        return ok, msg

    def _trigger_ezviz_cloud_siren(self) -> tuple[bool, str]:
        if not cfg.EZVIZ_CLOUD_SIREN:
            with self._lock:
                self._state["ezviz_siren_active"] = False
                self._state["ezviz_siren_msg"] = "Khusus lampu sorot (anti-beep TIT)"
            return False, "Khusus lampu sorot (anti-beep TIT)"
        try:
            from .ezviz_cloud import ezviz_cloud
            if not ezviz_cloud.is_configured():
                return False, ""
            ok, msg = ezviz_cloud.set_alarm_sound(True)
            with self._lock:
                self._state["ezviz_siren_active"] = bool(ok)
                self._state["ezviz_siren_msg"] = msg
            return ok, msg
        except Exception as e:
            return False, str(e)[:120]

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
                    f"• Speaker Server (Laptop): {st.get('server_siren_msg') or 'Standby'}\n"
                    f"• Speaker Kamera CCTV: {st.get('cam_siren_msg') or 'Memproses...'}\n"
                    f"• Sirine EZVIZ Cloud: {st.get('ezviz_siren_msg') or '-'}\n"
                    f"• Lampu CCTV: {'💡 MENYALA' if st['light_active'] else st.get('light_last_msg', 'Standby')}\n\n"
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
                txt = f"✅ Sirine darurat telah DIMATIKAN oleh: {by}.\nSistem kembali berjaga normal."
                notifier.send_telegram_text(txt, reply_markup=notifier.alert_quick_markup())
                if cfg.DISCORD_WEBHOOK_URL:
                    notifier.send_discord_message("✅ Sirine Dimatikan", txt, suspicious=False)
                if cfg.FONNTE_TOKEN and cfg.WA_TARGET:
                    notifier.send_whatsapp_fonnte(txt)
            except Exception:
                pass
        threading.Thread(target=_send, daemon=True, name="v14-siren-stop-notify").start()

    def _alarm_loop(self, stop_evt: threading.Event):
        last_notify = time.time()
        last_cam_push = 0.0
        last_ezviz_push = 0.0
        # 1) Mulai sirine looping INSTAN di speaker laptop server (winsound)
        wav = ensure_loud_wav()
        ok_srv, msg_srv = _start_server_speaker_loop(wav)
        with self._lock:
            self._state["server_siren_active"] = bool(ok_srv)
            self._state["server_siren_msg"] = msg_srv
        while not stop_evt.is_set():
            with self._lock:
                if not self._state["active"]:
                    break
            now = time.time()
            # EZVIZ auto-stops built-in siren ~60 detik -> ulang tiap 55 detik selama alarm belum dimatikan
            if now - last_ezviz_push >= 55.0:
                last_ezviz_push = now
                self._trigger_ezviz_cloud_siren()
            # File siren_custom.mp3 berdurasi ~8.15 detik -> kirim ulang tiap 8.3 detik via go2rtc backchannel
            if cfg.SIREN_PUSH_CAMERA and (now - last_cam_push >= 8.3):
                last_cam_push = now
                self._push_camera_siren_once()
            if now - last_notify >= cfg.SIREN_REPEAT_NOTIFY_SEC:
                last_notify = now
                with self._lock:
                    self._state["repeat_count"] += 1
                self._notify_alarm_async(is_repeat=True)
            stop_evt.wait(1.0)
        if self._stop_evt is stop_evt:  # jangan membungkam alarm baru yang sudah menggantikan alarm ini
            self._kill_cam_siren()


siren = SirenService()
