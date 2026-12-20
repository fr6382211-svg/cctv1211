"""Layanan Audio Jernih (Anti-Noise) & Komunikasi Dua Arah CCTV Satpam v13.0.
- Filter FFmpeg DSP ringan & efektif untuk laptop server: highpass, lowpass, afftdn, dynaudnorm, alimiter
- Stream audio live jernih (MP3 real-time untuk mode non-WebRTC / fallback)
- Pembersih audio file rekaman/klip MP4 (-c:v copy lossless, cache di data/audio_clean)
- Rekam cuplikan audio jernih 10 detik untuk Bot Telegram (/dengar)
- Push-to-talk / Voice Note kirim suara ke speaker kamera via FFmpeg RTSP backchannel"""
from __future__ import annotations

import pathlib
import subprocess
import tempfile
import threading
import time
import uuid
from ..settings import cfg, find_ffmpeg

DENOISE_PROFILES = {
    "off": {
        "label": "Asli (Tanpa Filter)",
        "filter": "",
    },
    "light": {
        "label": "Ringan (Hapus Dengung)",
        "filter": "highpass=f=90,lowpass=f=7800,afftdn=nr=10:nf=-40,dynaudnorm=f=200:g=15",
    },
    "strong": {
        "label": "Jernih Kuat (Anti-Noise)",
        "filter": "highpass=f=120,lowpass=f=7000,afftdn=nr=20:nf=-32,dynaudnorm=f=150:g=15,alimiter=limit=0.92",
    },
    "voice": {
        "label": "Fokus Suara Manusia",
        "filter": "highpass=f=200,lowpass=f=4200,afftdn=nr=24:nf=-28,dynaudnorm=f=120:g=11,alimiter=limit=0.92",
    },
}

_clean_lock = threading.Lock()
_talk_lock = threading.Lock()
_tmp_talk_lock = threading.Lock()
_tmp_talk_clips: dict[str, tuple[float, bytes, str]] = {}
talk_state = {
    "active": False,
    "last_ts": "",
    "last_msg": "Siap untuk komunikasi dua arah",
    "last_ok": True,
}


def register_tmp_talk_clip(data: bytes, ext: str = ".webm") -> str:
    """Simpan klip bicara sementara di RAM agar go2rtc dapat mengambil lewat HTTP lokal tanpa spasi."""
    now = time.time()
    clean_ext = ext if ext.startswith(".") else f".{ext or 'webm'}"
    name = f"{uuid.uuid4().hex}{clean_ext}"
    ctype = {
        ".webm": "audio/webm",
        ".ogg": "audio/ogg",
        ".oga": "audio/ogg",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
    }.get(clean_ext.lower(), "application/octet-stream")
    with _tmp_talk_lock:
        expired = [k for k, (ts, _, _) in _tmp_talk_clips.items() if now - ts > 60.0]
        for k in expired:
            _tmp_talk_clips.pop(k, None)
        while len(_tmp_talk_clips) >= 8:
            oldest = min(_tmp_talk_clips.items(), key=lambda kv: kv[1][0])[0]
            _tmp_talk_clips.pop(oldest, None)
        _tmp_talk_clips[name] = (now, data, ctype)
    return name


def get_tmp_talk_clip(name: str) -> tuple[bytes, str] | None:
    with _tmp_talk_lock:
        item = _tmp_talk_clips.get(name)
        if not item:
            return None
        ts, data, ctype = item
        if time.time() - ts > 60.0:
            _tmp_talk_clips.pop(name, None)
            return None
        return data, ctype


def delete_tmp_talk_clip(name: str):
    with _tmp_talk_lock:
        _tmp_talk_clips.pop(name, None)


def normalize_level(level: str | None) -> str:
    lv = (level or cfg.AUDIO_DENOISE_LEVEL or "strong").strip().lower()
    return lv if lv in DENOISE_PROFILES else "strong"


def build_denoise_filter(level: str | None = None, gain: float | None = None) -> str:
    lv = normalize_level(level)
    base = DENOISE_PROFILES[lv]["filter"]
    g = cfg.AUDIO_GAIN if gain is None else float(gain)
    g = max(0.5, min(3.0, g))
    parts = [p for p in [base] if p]
    if abs(g - 1.0) >= 0.05:
        parts.append(f"volume={g:.2f}")
    if parts and "alimiter" not in parts[-1]:
        parts.append("alimiter=limit=0.95")
    return ",".join(parts)


def build_go2rtc_opus_filter() -> str:
    af = build_denoise_filter(cfg.AUDIO_DENOISE_LEVEL, cfg.AUDIO_GAIN)
    if af:
        return f"-c:a libopus -ar 48000 -ac 1 -b:a 48k -application voip -frame_duration 20 -af {af}"
    return "-c:a libopus -ar 48000 -ac 1 -b:a 48k -application voip -frame_duration 20"


def build_live_audio_cmd(
    src_url: str,
    ffmpeg_exe: str = "ffmpeg",
    level: str | None = None,
    gain: float | None = None,
) -> list[str]:
    af = build_denoise_filter(level, gain)
    cmd = [
        ffmpeg_exe or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-fflags",
        "nobuffer",
        "-flags",
        "low_delay",
        "-probesize",
        "32768",
        "-analyzeduration",
        "200000",
        "-max_delay",
        "100000",
        "-rtsp_transport",
        "tcp",
        "-i",
        src_url,
        "-vn",
    ]
    if af:
        cmd.extend(["-af", af])
    cmd.extend([
        "-c:a", "libmp3lame",
        "-b:a", "64k",
        "-ar", "24000",
        "-ac", "1",
        "-flush_packets", "1",
        "-f", "mp3",
        "pipe:1",
    ])
    return cmd


def build_clean_media_cmd(
    in_path: pathlib.Path,
    out_path: pathlib.Path,
    ffmpeg_exe: str = "ffmpeg",
    level: str | None = None,
    gain: float | None = None,
) -> list[str]:
    af = build_denoise_filter(level, gain)
    cmd = [
        ffmpeg_exe or "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(in_path),
        "-c:v",
        "copy",
    ]
    if af:
        cmd.extend(["-af", af])
    cmd.extend([
        "-c:a", "aac",
        "-b:a", "96k",
        "-ar", "48000",
        "-ac", "1",
        "-movflags", "+faststart",
        str(out_path),
    ])
    return cmd


def clean_media_file(
    src_path: pathlib.Path,
    kind: str,
    level: str | None = None,
    gain: float | None = None,
) -> pathlib.Path:
    """Hasilkan salinan MP4 dengan audio jernih anti-noise (-c:v copy).
    Jika FFmpeg tidak tersedia atau file tanpa audio, kembalikan src_path asli."""
    ff = find_ffmpeg()
    lv = normalize_level(level)
    if not ff or lv == "off" or not src_path.is_file():
        return src_path

    g = max(0.5, min(3.0, cfg.AUDIO_GAIN if gain is None else float(gain)))
    cache_dir = cfg.DATA_DIR / "audio_clean"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = f"{kind}_{lv}_{int(round(g * 10))}_{src_path.stem}.mp4"
    out_path = cache_dir / cache_key
    if out_path.is_file() and out_path.stat().st_size > 1024 and out_path.stat().st_mtime >= src_path.stat().st_mtime:
        return out_path

    with _clean_lock:
        if out_path.is_file() and out_path.stat().st_size > 1024:
            return out_path
        tmp_path = out_path.with_suffix(".tmp.mp4")
        try:
            cmd = build_clean_media_cmd(src_path, tmp_path, ff, level=lv, gain=g)
            r = subprocess.run(cmd, timeout=45, capture_output=True)
            if r.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 1024:
                tmp_path.replace(out_path)
                # Bersihkan cache lama (simpan maksimal 25 file)
                cached = sorted(cache_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
                for old in cached[:-25]:
                    old.unlink(missing_ok=True)
                return out_path
        except Exception:
            pass
        finally:
            if tmp_path.is_file():
                tmp_path.unlink(missing_ok=True)
    return src_path


def capture_clean_audio_clip(
    src_url: str,
    seconds: int = 10,
    level: str | None = None,
) -> tuple[bool, bytes, str]:
    """Rekam cuplikan suara jernih (MP3) langsung dari mic kamera (dipakai perintah Telegram /dengar)."""
    ff = find_ffmpeg()
    if not ff:
        return False, b"", "FFmpeg belum tersedia di laptop server."
    if not src_url:
        return False, b"", "Sumber RTSP kamera belum tersedia."
    sec = max(3, min(30, int(seconds or 10)))
    af = build_denoise_filter(level, cfg.AUDIO_GAIN)
    cmd = [
        ff, "-hide_banner", "-loglevel", "error",
        "-rtsp_transport", "tcp",
        "-i", src_url,
        "-t", str(sec),
        "-vn",
    ]
    if af:
        cmd.extend(["-af", af])
    cmd.extend(["-c:a", "libmp3lame", "-b:a", "64k", "-ar", "24000", "-ac", "1", "-f", "mp3", "pipe:1"])
    try:
        r = subprocess.run(cmd, timeout=sec + 18, capture_output=True)
        if r.returncode == 0 and len(r.stdout) > 1024:
            return True, r.stdout, f"Rekaman suara jernih {sec} detik berhasil."
        err = (r.stderr or b"").decode("utf-8", "ignore").strip()[:160]
        return False, b"", f"Kamera tidak mengirim track audio ({err or 'stream kosong'})."
    except Exception as e:
        return False, b"", f"Gagal merekam suara kamera: {e}"


def build_talk_push_cmd(audio_path: pathlib.Path, rtsp_url: str, ffmpeg_exe: str = "ffmpeg") -> list[str]:
    """Susun perintah FFmpeg kirim suara push-to-talk ke backchannel RTSP kamera (PCMU / pcm_mulaw 8kHz)."""
    return [
        ffmpeg_exe or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-re",
        "-i",
        str(audio_path),
        "-vn",
        "-af",
        "highpass=f=150,lowpass=f=3800,dynaudnorm=f=150:g=11,volume=1.35,alimiter=limit=0.95",
        "-ar",
        "8000",
        "-ac",
        "1",
        "-c:a",
        "pcm_mulaw",
        "-rtsp_transport",
        "tcp",
        "-f",
        "rtsp",
        rtsp_url,
    ]


def send_talk_audio_to_camera(audio_bytes: bytes, ext: str = ".webm", rtsp_url: str = "") -> dict:
    """Putar suara pengguna (dari HP atau Voice Note Telegram) ke speaker kamera CCTV lewat go2rtc backchannel (PCMU/8000)."""
    if not cfg.TWO_WAY_AUDIO_ENABLED:
        return {"ok": False, "message": "Komunikasi dua arah sedang dimatikan di menu Atur."}
    if not audio_bytes:
        return {"ok": False, "message": "Data audio kosong."}
    from ..video.hub import hub

    with _talk_lock:
        talk_state["active"] = True
        talk_state["last_ts"] = time.strftime("%H:%M:%S")
        suffix = ext if ext.startswith(".") else f".{ext or 'webm'}"
        tmp_path: pathlib.Path | None = None
        try:
            tmp_dir = cfg.DATA_DIR / "tmp_talk"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=str(tmp_dir), delete=False, suffix=suffix) as tf:
                tf.write(audio_bytes)
                tmp_path = pathlib.Path(tf.name)

            # Jalur UTAMA: go2rtc native backchannel API via URL HTTP lokal (ZERO spasi, PCMU/8000 -> EZVIZ!)
            last_err = ""
            clip_key = ""
            if hub.is_api_up(0.8):
                clip_key = register_tmp_talk_clip(audio_bytes, suffix)
                local_url = f"http://127.0.0.1:{cfg.V10_PORT}/api/audio/tmp-talk/{clip_key}"
                try:
                    for codec in ("pcmu", "aac"):
                        ok, msg = hub.play_audio_to_camera(local_url, codec=codec, is_file=True)
                        if ok:
                            # Beri jeda singkat agar go2rtc selesai membaca stream lokal
                            time.sleep(3.0)
                            talk_state["last_ok"] = True
                            talk_state["last_msg"] = f"Suara diputar ke speaker CCTV ({codec.upper()})!"
                            return {"ok": True, "message": talk_state["last_msg"]}
                        last_err = msg
                finally:
                    if clip_key:
                        delete_tmp_talk_clip(clip_key)

            # Jalur CADANGAN: FFmpeg push langsung ke kamera RTSP (pcm_mulaw / PCMU/8000)
            ff = find_ffmpeg()
            target = (rtsp_url or cfg.RTSP_URL or "").strip()
            if ff and target:
                r = subprocess.run(build_talk_push_cmd(tmp_path, target, ff), timeout=25, capture_output=True)
                if r.returncode == 0:
                    talk_state["last_ok"] = True
                    talk_state["last_msg"] = "Suara berhasil diputar ke speaker CCTV!"
                    return {"ok": True, "message": talk_state["last_msg"]}
                last_err = (r.stderr or b"").decode("utf-8", "ignore").strip()[:160] or last_err

            talk_state["last_ok"] = False
            talk_state["last_msg"] = f"Kamera menolak audio push ({last_err or 'backchannel sibuk'})."
            return {"ok": False, "message": talk_state["last_msg"]}
        except Exception as e:
            talk_state["last_ok"] = False
            talk_state["last_msg"] = f"Gagal mengirim suara: {e}"
            return {"ok": False, "message": talk_state["last_msg"]}
        finally:
            talk_state["active"] = False
            if tmp_path and tmp_path.is_file():
                tmp_path.unlink(missing_ok=True)


def get_audio_settings() -> dict:
    return {
        "denoise_level": normalize_level(cfg.AUDIO_DENOISE_LEVEL),
        "denoise_label": DENOISE_PROFILES[normalize_level(cfg.AUDIO_DENOISE_LEVEL)]["label"],
        "gain": round(float(cfg.AUDIO_GAIN), 2),
        "denoise_record": bool(cfg.AUDIO_DENOISE_RECORD),
        "two_way_enabled": bool(cfg.TWO_WAY_AUDIO_ENABLED),
        "ffmpeg_ready": bool(find_ffmpeg()),
        "profiles": {k: v["label"] for k, v in DENOISE_PROFILES.items()},
        "talk": dict(talk_state),
    }
