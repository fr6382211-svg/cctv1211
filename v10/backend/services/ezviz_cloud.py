"""Integrasi EZVIZ Cloud API (pyezvizapi) untuk kontrol lampu sorot fisik, sirine bawaan & mode malam (v14.2).
Mengapa diperlukan? Firmware kamera EZVIZ konsumer memblokir kontrol lampu HTTP/ISAPI lokal (port 8000 = SDK biner).
Melalui EZVIZ Cloud API dengan region Asia Tenggara (apiisgp.ezvizlife.com), sistem dapat:
- Menyalakan/mematikan lampu sorot / warning light / floodlight kamera secara nyata
- Mengaktifkan/mematikan suara sirine bawaan kamera EZVIZ
- Mengatur mode IR / night vision kamera
- Menyimpan token sesi di data/ezviz_token.json agar tidak berulang kali login atau memicu OTP
- Mendukung verifikasi OTP/MFA langsung lewat Aplikasi atau Telegram (/ezviz otp <kode>)"""
from __future__ import annotations

import importlib.util
import inspect
import json
import threading
import time
from typing import Any
from ..settings import IS_VERCEL, cfg

REGION_MAP = {
    "id": "apiisgp.ezvizlife.com",
    "sg": "apiisgp.ezvizlife.com",
    "asia": "apiisgp.ezvizlife.com",
    "sea": "apiisgp.ezvizlife.com",
    "ap": "apiisgp.ezvizlife.com",
    "isgp": "apiisgp.ezvizlife.com",
    "apiisgp": "apiisgp.ezvizlife.com",
    "eu": "apiieu.ezvizlife.com",
    "apiieu": "apiieu.ezvizlife.com",
    "us": "apiius.ezvizlife.com",
    "apiius": "apiius.ezvizlife.com",
    "ru": "apiiru.ezvizlife.com",
    "apiiru": "apiiru.ezvizlife.com",
    "in": "apiiindia.ezvizlife.com",
    "india": "apiiindia.ezvizlife.com",
    "sa": "apiisa.ezvizlife.com",
}


def normalize_region(raw: str = "") -> str:
    s = (raw or cfg.EZVIZ_REGION or "apiisgp.ezvizlife.com").strip().lower()
    s = s.replace("https://", "").replace("http://", "").rstrip("/")
    if s in REGION_MAP:
        return REGION_MAP[s]
    if "." in s:
        return s
    return "apiisgp.ezvizlife.com"


def library_installed() -> bool:
    return importlib.util.find_spec("pyezvizapi") is not None


class EzvizCloudService:
    def __init__(self):
        self._lock = threading.RLock()
        self._client: Any = None
        self._client_sig = ""
        self._last_error = ""
        self._last_device_name = ""
        self._last_device_serial = ""
        self._last_ok_ts = 0.0
        self._mfa_required = False
        self._devices_cache: dict[str, dict] = {}
        self._devices_cache_ts = 0.0

    def _token_path(self):
        return cfg.DATA_DIR / "ezviz_token.json"

    def is_configured(self) -> bool:
        return bool(cfg.EZVIZ_ENABLED and cfg.EZVIZ_ACCOUNT and cfg.EZVIZ_PASSWORD)

    def clear_session(self, delete_token: bool = True):
        with self._lock:
            self._client = None
            self._client_sig = ""
            self._devices_cache = {}
            self._devices_cache_ts = 0.0
            self._mfa_required = False
            if delete_token:
                try:
                    tp = self._token_path()
                    if tp.is_file():
                        tp.unlink()
                except OSError:
                    pass

    def _load_token(self) -> dict | None:
        try:
            tp = self._token_path()
            if tp.is_file():
                data = json.loads(tp.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    return data
        except Exception:
            pass
        return None

    def _save_token(self, token: Any):
        if not isinstance(token, dict) or not token:
            return
        try:
            cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
            self._token_path().write_text(json.dumps(token, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _build_client(self, token: dict | None = None):
        from pyezvizapi import EzvizClient  # type: ignore

        region_url = normalize_region(cfg.EZVIZ_REGION)
        sig = inspect.signature(EzvizClient.__init__)
        params = set(sig.parameters.keys())
        kwargs: dict[str, Any] = {}
        if "account" in params:
            kwargs["account"] = cfg.EZVIZ_ACCOUNT
        elif "username" in params:
            kwargs["username"] = cfg.EZVIZ_ACCOUNT
        if "password" in params:
            kwargs["password"] = cfg.EZVIZ_PASSWORD
        if "url" in params:
            kwargs["url"] = region_url
        elif "region" in params:
            kwargs["region"] = region_url
        if "token" in params and token:
            kwargs["token"] = token
        if "timeout" in params:
            kwargs["timeout"] = 12
        return EzvizClient(**kwargs)

    def _call_login(self, client: Any, mfa_code: str = "") -> Any:
        fn = getattr(client, "login", None)
        if not callable(fn):
            return None
        sig = inspect.signature(fn)
        params = set(sig.parameters.keys())
        if mfa_code:
            for k in ("sms_code", "verification_code", "mfa_code", "code"):
                if k in params:
                    return fn(**{k: mfa_code})
        return fn()

    def _is_mfa_error(self, exc: Exception) -> bool:
        name = type(exc).__name__.lower()
        msg = str(exc).lower()
        return any(tok in name or tok in msg for tok in ("mfa", "verification", "2fa", "authverification", "sms_code", "otp"))

    def _ensure_client(self, *, force_login: bool = False, mfa_code: str = "") -> tuple[Any | None, str]:
        if IS_VERCEL:
            return None, "EZVIZ Cloud dikontrol dari laptop server lokal."
        if not self.is_configured():
            return None, "Akun EZVIZ Cloud belum diisi (gunakan /ezviz set <email> <password> atau menu Atur)."
        if not library_installed():
            return None, "Library pyezvizapi belum terpasang di server. Klik ganda UPDATE_KE_V10_KLIK_GANDA.bat untuk memasang otomatis."

        cur_sig = f"{cfg.EZVIZ_ACCOUNT}|{normalize_region(cfg.EZVIZ_REGION)}|{cfg.EZVIZ_SERIAL}"
        with self._lock:
            if not force_login and not mfa_code and self._client is not None and self._client_sig == cur_sig:
                return self._client, ""
            saved_tok = None if (force_login or mfa_code) else self._load_token()
            try:
                client = self._build_client(token=saved_tok)
                res = self._call_login(client, mfa_code=mfa_code)
                if isinstance(res, dict):
                    self._save_token(res)
                elif isinstance(getattr(client, "token", None), dict):
                    self._save_token(client.token)
                self._client = client
                self._client_sig = cur_sig
                self._mfa_required = False
                self._last_error = ""
                self._last_ok_ts = time.time()
                return client, ""
            except Exception as e:
                if saved_tok and not mfa_code:
                    # Token lama kedaluwarsa -> coba login ulang sekali dengan kredensial
                    try:
                        client = self._build_client(token=None)
                        res = self._call_login(client)
                        if isinstance(res, dict):
                            self._save_token(res)
                        self._client = client
                        self._client_sig = cur_sig
                        self._mfa_required = False
                        self._last_error = ""
                        self._last_ok_ts = time.time()
                        return client, ""
                    except Exception as e2:
                        e = e2
                if self._is_mfa_error(e):
                    self._mfa_required = True
                    self._last_error = "EZVIZ meminta kode verifikasi OTP/2FA. Kirim: /ezviz otp <kode>"
                else:
                    self._last_error = str(e)[:220]
                self._client = None
                return None, self._last_error

    def _fetch_devices(self, client: Any, force: bool = False) -> dict[str, dict]:
        now = time.time()
        if not force and self._devices_cache and (now - self._devices_cache_ts) < 60:
            return self._devices_cache
        raw: Any = {}
        for mname in ("load_devices", "get_device_infos"):
            fn = getattr(client, mname, None)
            if callable(fn):
                raw = fn()
                if raw:
                    break
        out: dict[str, dict] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, dict):
                    sn = str(v.get("deviceSerial") or v.get("serial") or v.get("serialNumber") or k).upper()
                    out[sn] = v
        elif isinstance(raw, list):
            for v in raw:
                if isinstance(v, dict):
                    sn = str(v.get("deviceSerial") or v.get("serial") or v.get("serialNumber") or "").upper()
                    if sn:
                        out[sn] = v
        self._devices_cache = out
        self._devices_cache_ts = now
        return out

    def _resolve_serial(self, client: Any, preferred: str = "") -> tuple[str, dict]:
        devices = self._fetch_devices(client)
        want = (preferred or cfg.EZVIZ_SERIAL or "").strip().upper()
        if want and want in devices:
            info = devices[want]
            self._last_device_serial = want
            self._last_device_name = str(info.get("name") or info.get("deviceName") or want)
            return want, info
        if want:
            self._last_device_serial = want
            return want, {}
        if devices:
            sn = next(iter(devices.keys()))
            info = devices[sn]
            self._last_device_serial = sn
            self._last_device_name = str(info.get("name") or info.get("deviceName") or sn)
            return sn, info
        return "", {}

    def _try_switch(self, client: Any, serial: str, switch_names: tuple[str, ...], enable: bool) -> tuple[bool, str]:
        try:
            from pyezvizapi.constants import DeviceSwitchType  # type: ignore
        except Exception:
            DeviceSwitchType = None
        fn = getattr(client, "switch_status", None)
        if not callable(fn):
            return False, "Metode switch_status tidak tersedia di versi pyezvizapi ini."
        sig = inspect.signature(fn)
        pnames = list(sig.parameters.keys())
        val = 1 if enable else 0
        errs: list[str] = []
        for sname in switch_names:
            sw_obj = None
            if DeviceSwitchType is not None and hasattr(DeviceSwitchType, sname):
                sw_obj = getattr(DeviceSwitchType, sname)
            elif sname.isdigit():
                sw_obj = int(sname)
            if sw_obj is None:
                continue
            sw_val = getattr(sw_obj, "value", sw_obj)
            candidates = [
                (serial, sw_val, val),
                (serial, val, sw_val),
            ]
            # Deteksi urutan argumen dari nama parameter
            if len(pnames) >= 3 and "enable" in pnames[1].lower():
                candidates = [(serial, val, sw_val), (serial, sw_val, val)]
            for args in candidates:
                try:
                    fn(*args)
                    return True, f"{sname}={'ON' if enable else 'OFF'}"
                except TypeError:
                    continue
                except Exception as ex:
                    errs.append(f"{sname}: {str(ex)[:90]}")
                    break
        return False, "; ".join(errs[:2]) or "Kamera tidak mendukung switch lampu ini."

    def set_light(self, on: bool, serial: str = "") -> tuple[bool, str]:
        for attempt in range(2):
            client, err = self._ensure_client(force_login=(attempt == 1))
            if not client:
                return False, err
            sn, info = self._resolve_serial(client, serial)
            if not sn:
                return False, "Tidak ada kamera ditemukan pada akun EZVIZ ini."
            # 1) Coba switch lampu sorot / warning light / floodlight
            ok, detail = self._try_switch(client, sn, ("ALARM_LIGHT", "LIGHT", "303", "301", "LIGHT_FLICKER"), on)
            if ok:
                label = info.get("name") or info.get("deviceName") or sn
                return True, f"Lampu fisik EZVIZ {'MENYALA' if on else 'DIMATIKAN'} via Cloud ({label}, {detail})"
            # 2) Fallback: beberapa kamera punya metode set_floodlight / set_light khusus
            for mname in ("set_floodlight", "set_light"):
                fn = getattr(client, mname, None)
                if callable(fn):
                    try:
                        fn(sn, 1 if on else 0)
                        return True, f"Lampu fisik EZVIZ {'MENYALA' if on else 'DIMATIKAN'} via Cloud ({mname})"
                    except Exception as ex:
                        detail = f"{detail}; {mname}: {str(ex)[:80]}"
            if attempt == 0 and any(w in detail.lower() for w in ("session", "token", "login", "auth", "timeout")):
                self.clear_session(delete_token=False)
                continue
            return False, f"EZVIZ Cloud menolak kontrol lampu ({sn}): {detail}"
        return False, "EZVIZ Cloud tidak merespons."

    def set_alarm_sound(self, on: bool, serial: str = "") -> tuple[bool, str]:
        client, err = self._ensure_client()
        if not client:
            return False, err
        sn, info = self._resolve_serial(client, serial)
        if not sn:
            return False, "Tidak ada kamera ditemukan pada akun EZVIZ ini."
        label = info.get("name") or info.get("deviceName") or sn
        val = 1 if on else 0
        last_e = ""
        # 1) Prioritas: pemicu sirine LANGSUNG (switch_sound_alarm di client atau EzvizCamera)
        for mname in ("switch_sound_alarm", "set_sound_alarm"):
            fn_direct = getattr(client, mname, None)
            if callable(fn_direct):
                try:
                    fn_direct(sn, val)
                    return True, f"Sirine langsung EZVIZ {'BUNYI' if on else 'OFF'} via Cloud ({label}, {mname})"
                except Exception as ex:
                    last_e = f"{mname}: {str(ex)[:90]}"
        try:
            from pyezvizapi.camera import EzvizCamera  # type: ignore
            cam = EzvizCamera(client, sn)
            if callable(getattr(cam, "switch_sound_alarm", None)):
                cam.switch_sound_alarm(val)
                return True, f"Sirine langsung EZVIZ {'BUNYI' if on else 'OFF'} via Cloud ({label}, EzvizCamera)"
        except Exception as ex:
            if not last_e:
                last_e = f"EzvizCamera: {str(ex)[:90]}"
        # 2) Metode alarm_sound() (mengatur suara alarm bawaan kamera ke Intense/Silent)
        fn = getattr(client, "alarm_sound", None)
        if callable(fn):
            try:
                fn(sn, 2 if on else 0, val)
                return True, f"Mode suara alarm EZVIZ {'INTENSE/ON' if on else 'OFF'} via Cloud ({label})"
            except TypeError:
                try:
                    fn(sn, 2 if on else 0)
                    return True, f"Mode suara alarm EZVIZ {'INTENSE/ON' if on else 'OFF'} via Cloud ({label})"
                except Exception as ex:
                    last_e = str(ex)[:100]
            except Exception as ex:
                last_e = str(ex)[:100]
        # 3) Fallback: switch SOUND / ALARM_SOUND
        ok, detail = self._try_switch(client, sn, ("SOUND", "ALARM_SOUND"), on)
        if ok:
            return True, f"Sirine bawaan EZVIZ {'AKTIF' if on else 'OFF'} via Cloud ({label}, {detail})"
        return False, f"EZVIZ Cloud gagal kontrol sirine ({sn}): {last_e or detail}"

    def silence_camera_beep(self, serial: str = "") -> tuple[bool, str]:
        """Matikan total bunyi BEEP bawaan kamera EZVIZ saat mendeteksi gerakan/apapun (mode Silent = 0)."""
        client, err = self._ensure_client()
        if not client:
            return False, err
        sn, info = self._resolve_serial(client, serial)
        if not sn:
            return False, "Tidak ada kamera ditemukan pada akun EZVIZ ini."
        label = info.get("name") or info.get("deviceName") or sn
        done: list[str] = []
        fn = getattr(client, "alarm_sound", None)
        if callable(fn):
            try:
                fn(sn, 0, 0)
                done.append("alarm_sound=Silent")
            except TypeError:
                try:
                    fn(sn, 0)
                    done.append("alarm_sound=Silent")
                except Exception:
                    pass
            except Exception:
                pass
        ok_sw, sw_msg = self._try_switch(client, sn, ("SOUND", "ALARM_SOUND"), False)
        if ok_sw:
            done.append(sw_msg)
        if done:
            return True, f"Bunyi beep deteksi kamera EZVIZ dimatikan ({label}: {', '.join(done)})"
        return False, f"Gagal mematikan beep EZVIZ ({sn}): {sw_msg}"

    def ptz_move(self, direction: str, speed: int = 5, duration: float = 0.45, serial: str = "") -> tuple[bool, str]:
        """Cadangan kontrol putar PTZ lewat EZVIZ Cloud API jika ONVIF lokal tidak merespons."""
        client, err = self._ensure_client()
        if not client:
            return False, err
        sn, info = self._resolve_serial(client, serial)
        if not sn:
            return False, "Tidak ada kamera ditemukan pada akun EZVIZ ini."
        dir_map = {"up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT"}
        d_key = dir_map.get((direction or "").strip().lower())
        fn = getattr(client, "ptz_control", None)
        if not callable(fn):
            return False, "Metode ptz_control tidak tersedia di pyezvizapi."
        if (direction or "").strip().lower() == "stop":
            try:
                fn("UP", sn, "STOP", max(1, min(9, int(speed))))
                return True, "Kamera EZVIZ dihentikan via Cloud."
            except Exception as e:
                return False, str(e)[:120]
        if not d_key:
            return False, f"Arah PTZ Cloud tidak dikenal: {direction}"
        sp = max(1, min(9, int(speed)))
        dur = max(0.15, min(2.5, float(duration or 0.45)))
        try:
            fn(d_key, sn, "START", sp)
            time.sleep(dur)
            fn(d_key, sn, "STOP", sp)
            label = info.get("name") or info.get("deviceName") or sn
            return True, f"Kamera EZVIZ digeser ({direction}) via Cloud ({label})."
        except Exception as e:
            return False, f"EZVIZ Cloud PTZ gagal: {str(e)[:120]}"

    def set_night_vision(self, mode: str, serial: str = "") -> tuple[bool, str]:
        client, err = self._ensure_client()
        if not client:
            return False, err
        sn, info = self._resolve_serial(client, serial)
        if not sn:
            return False, "Tidak ada kamera ditemukan pada akun EZVIZ ini."
        if mode == "color":
            return self.set_light(True, sn)
        if mode == "ir":
            ok, msg = self._try_switch(client, sn, ("IR_LIGHT",), True)
            return ok, f"IR Night Vision EZVIZ via Cloud: {msg}"
        if mode == "off":
            ok, msg = self._try_switch(client, sn, ("IR_LIGHT",), False)
            return ok, f"IR Night Vision EZVIZ via Cloud: {msg}"
        return True, f"Mode malam EZVIZ '{mode}' (auto)."

    def test_connection(self, mfa_code: str = "") -> dict:
        client, err = self._ensure_client(force_login=not bool(mfa_code), mfa_code=mfa_code)
        if not client:
            return {"ok": False, "mfa_required": self._mfa_required, "message": err, "devices": []}
        try:
            devs = self._fetch_devices(client, force=True)
            items = []
            for sn, info in devs.items():
                items.append({
                    "serial": sn,
                    "name": str(info.get("name") or info.get("deviceName") or sn),
                    "model": str(info.get("deviceType") or info.get("deviceSubCategory") or info.get("model") or ""),
                    "online": bool(info.get("status") in (1, True, "1", "online")),
                })
            if not cfg.EZVIZ_SERIAL and items:
                cfg.update_env({"EZVIZ_SERIAL": items[0]["serial"]})
                self._last_device_serial = items[0]["serial"]
                self._last_device_name = items[0]["name"]
            return {
                "ok": True,
                "mfa_required": False,
                "message": f"Terhubung ke EZVIZ Cloud ({len(items)} kamera ditemukan).",
                "region": normalize_region(cfg.EZVIZ_REGION),
                "devices": items,
            }
        except Exception as e:
            self._last_error = str(e)[:220]
            return {"ok": False, "mfa_required": self._is_mfa_error(e), "message": self._last_error, "devices": []}

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": bool(cfg.EZVIZ_ENABLED),
                "configured": self.is_configured(),
                "library_installed": library_installed(),
                "account": cfg.EZVIZ_ACCOUNT[:3] + "***" if cfg.EZVIZ_ACCOUNT else "",
                "has_password": bool(cfg.EZVIZ_PASSWORD),
                "region": normalize_region(cfg.EZVIZ_REGION),
                "serial": cfg.EZVIZ_SERIAL or self._last_device_serial,
                "device_name": self._last_device_name,
                "connected": bool(self._client is not None or self._last_ok_ts > 0),
                "mfa_required": self._mfa_required,
                "token_cached": self._token_path().is_file(),
                "last_error": self._last_error,
            }


ezviz_cloud = EzvizCloudService()
