"""Bot Telegram 2-Arah Interaktif + Laporan Harian DeepSeek (CCTV Satpam v11).
Perintah yang langsung dibalas secara real-time:
- /foto atau /live : ambil snapshot langsung dari kamera sekarang
- /status          : cek status kamera, FPS, perekam, disk, Drive, DeepSeek & Direct Tunnel
- /terakhir        : kirim foto & ringkasan kejadian terakhir
- /ringkas         : ringkasan keamanan hari ini dari DeepSeek (2 Key x 5 Model)
- /alarm on|off    : aktifkan/matikan Mode Siaga Penuh
- /putar arah      : gerakkan PTZ (kiri/kanan/atas/bawah/patroli)
- /cari            : pindai Wi-Fi & pulihkan kamera pakai DeepSeek
- /sync            : sinkronkan rekaman lokal ke Google Drive sekarang
- /plat            : daftar plat nomor terbaca terbanyak
- /help            : daftar semua perintah"""
from __future__ import annotations

import datetime
import json
import pathlib
import shutil
import threading
import time
import urllib.parse
import urllib.request
from .. import db
from ..ai import deepseek_pool
from ..settings import BASE_DIR, IS_VERCEL, cfg
from ..video.detector import detector
from ..video.hub import hub
from ..video.recorder import recorder
from ..video.watchdog import watchdog
from . import audio as audio_svc
from . import auth as auth_svc
from . import ezviz_cloud as ezviz_svc
from . import siren as siren_svc
from . import notifier, perf_guard, ptz, report, storage, sweep180, timelapse, tunnel, updater

_BOT_COMMANDS = [
    {"command": "menu", "description": "Buka Panel Kontrol Interaktif (seperti Aplikasi)"},
    {"command": "live", "description": "Tonton Live Video Smooth Tanpa Delay (Mini App)"},
    {"command": "siaga", "description": "Mode Siaga Manual: /siaga on|off"},
    {"command": "preset", "description": "Posisi kamera tersimpan: /preset simpan|ke|hapus"},
    {"command": "home", "description": "Kembalikan kamera ke Posisi Default (Home)"},
    {"command": "keluarga", "description": "Wajah keluarga (anti alarm palsu): /keluarga tambah|daftar"},
    {"command": "update", "description": "Auto-Update otomatis: /update status|now|on|off"},
    {"command": "sweep", "description": "Rekam Sweep 180° (45m): /sweep now|on|off|status"},
    {"command": "hud", "description": "Kotak deteksi di foto & live: /hud on|off"},
    {"command": "motion", "description": "Sensor gerakan instan: /motion on|off|sensitif|normal"},
    {"command": "bersih", "description": "Optimasi RAM & bersihkan file lama server"},
    {"command": "reset", "description": "Setel ulang semua fitur ke default optimal (.env & preset aman)"},
    {"command": "video", "description": "Rekam & kirim video live 5 detik 25fps ke chat"},
    {"command": "sirine", "description": "Sirine darurat: /sirine on|off|auto|manual"},
    {"command": "stop", "description": "MATIKAN sirine & lampu darurat seketika"},
    {"command": "lampu", "description": "Lampu CCTV: /lampu on|off|auto"},
    {"command": "ezviz", "description": "EZVIZ Cloud (lampu & sirine): /ezviz status|set|test|otp"},
    {"command": "malam", "description": "Mode malam: /malam auto|ir|color|siaga|biasa"},
    {"command": "foto", "description": "Ambil foto live kamera sekarang"},
    {"command": "analisa", "description": "Analisa orang live: sedang apa, pakaian, ciri & bahaya"},
    {"command": "dengar", "description": "Rekam & dengar suara jernih CCTV 10 detik"},
    {"command": "audio", "description": "Atur filter anti-noise: /audio strong|voice|light|off"},
    {"command": "klip", "description": "Kirim video klip kejadian terakhir (MP4)"},
    {"command": "putar", "description": "Kontrol kamera PTZ (kiri/kanan/atas/bawah)"},
    {"command": "kejadian", "description": "Lihat daftar kejadian terbaru & mencurigakan"},
    {"command": "analitik", "description": "Statistik deteksi 7 hari terakhir"},
    {"command": "drive", "description": "Status Google Drive, rekaman lokal & Timelapse"},
    {"command": "timelapse", "description": "Buat & kirim video Timelapse hari ini"},
    {"command": "plat", "description": "Daftar plat nomor tersering"},
    {"command": "laporan", "description": "Laporan keamanan PDF lengkap + grafik & bukti foto"},
    {"command": "patroli", "description": "Atur patroli malam PTZ: /patroli on|off"},
    {"command": "alarm", "description": "Mode Siaga Penuh: /alarm on|off"},
    {"command": "privasi", "description": "Mode Privasi (jeda deteksi): /privasi on|off"},
    {"command": "tanya", "description": "Tanya Asisten AI DeepSeek tentang CCTV"},
    {"command": "cari", "description": "Cari & pulihkan kamera di Wi-Fi + DeepSeek"},
    {"command": "sync", "description": "Upload & bersihkan lokal ke Google Drive"},
    {"command": "ai", "description": "Cek & tes 2 API Key DeepSeek 2x5"},
    {"command": "audit", "description": "Log audit keamanan + kirim file CSV"},
    {"command": "link", "description": "Dapatkan link akses CCTV dari luar rumah (4G/5G)"},
    {"command": "status", "description": "Status kamera, perekam, disk & link"},
    {"command": "help", "description": "Bantuan semua perintah bot"},
]


class TelegramBotService:
    def __init__(self):
        self._stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._daily_thread: threading.Thread | None = None
        self._sem = threading.Semaphore(6)
        self.running = False
        self.last_command_ts = ""
        self.last_command = ""
        self.last_error = ""

    def _dispatch_async(self, fn):
        def _run():
            self._sem.acquire()
            try:
                fn()
            except Exception as e:
                self.last_error = str(e)
                print(f"[v12-tg] error: {e}", flush=True)
            finally:
                self._sem.release()

        t = threading.Thread(target=_run, daemon=True, name="v12-tg-worker")
        t.start()
        return t

    def _register_commands(self):
        if not cfg.TELEGRAM_TOKEN:
            return
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/setMyCommands",
                data=json.dumps({"commands": _BOT_COMMANDS}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10.0).read()
        except Exception:
            pass

    def _grab_live_jpg(self) -> bytes | None:
        if detector.latest_jpg and (time.time() - detector.latest_jpg_ts) < 6.0:
            return detector.latest_jpg
        jpg = hub.snapshot_jpeg(timeout=3.0)
        if jpg:
            return jpg
        return detector.latest_jpg or None

    def _tg_live_url(self) -> str:
        tun_url = (tunnel.tunnel.get_url() or "").strip().rstrip("/")
        if not tun_url.startswith("https://"):
            return ""
        tok = auth_svc.create_tg_webapp_token(ttl_sec=86400)
        return f"{tun_url}/tg-live?access_token={urllib.parse.quote(tok)}"

    def _sync_chat_menu_button(self, live_url: str):
        if not (cfg.TELEGRAM_TOKEN and live_url.startswith("https://")):
            return
        try:
            payload = {
                "menu_button": {
                    "type": "web_app",
                    "text": "📺 Live CCTV",
                    "web_app": {"url": live_url},
                }
            }
            if cfg.TELEGRAM_CHAT_ID:
                payload["chat_id"] = cfg.TELEGRAM_CHAT_ID
            self._api("setChatMenuButton", payload, timeout=8.0)
        except Exception:
            pass

    def _menu_markup(self) -> dict:
        s_st = siren_svc.siren.status()
        siren_btn = (
            {"text": "🛑 MATIKAN SIRINE!", "callback_data": "cb:siren_stop"}
            if s_st["active"]
            else {"text": "🚨 Bunyikan Sirine", "callback_data": "cb:siren_on"}
        )
        light_btn = (
            {"text": "🌑 Lampu: OFF", "callback_data": "cb:light_off"}
            if s_st["light_active"]
            else {"text": "💡 Lampu: ON", "callback_data": "cb:light_on"}
        )
        alarm_lbl = "🛡️ Siaga: AKTIF" if cfg.INSTANT_ALARM else "🛡️ Siaga: OFF"
        priv_lbl = "🙈 Privasi: ON" if cfg.PRIVACY_MODE else "👁️ Privasi: OFF"
        live_url = self._tg_live_url()
        tun_url = tunnel.tunnel.get_url()
        row_live = (
            [{"text": "📺 Tonton Live Smooth (Tanpa Delay)", "web_app": {"url": live_url}}]
            if live_url
            else [{"text": "📺 Live Video Smooth (/live)", "callback_data": "cb:live"}]
        )
        row6 = (
            [{"text": "🌐 Buka App Web/4G", "url": tun_url}, {"text": "🔄 Refresh", "callback_data": "cb:menu"}]
            if tun_url
            else [{"text": "🌐 Link 4G", "callback_data": "cb:link"}, {"text": "🔄 Refresh", "callback_data": "cb:menu"}]
        )
        return {
            "inline_keyboard": [
                row_live,
                [siren_btn, light_btn],
                [{"text": "📸 Live Foto", "callback_data": "cb:foto"}, {"text": "🕵️ Analisa Orang", "callback_data": "cb:analisa"}],
                [{"text": "🎧 Dengar Jernih", "callback_data": "cb:dengar"}, {"text": "🎬 Klip Terakhir", "callback_data": "cb:klip"}],
                [{"text": "🕹️ Kontrol PTZ", "callback_data": "cb:ptz"}, {"text": "🚨 Kejadian & Analitik", "callback_data": "cb:events"}],
                [{"text": "☁️ Drive & Timelapse", "callback_data": "cb:drive"}, {"text": "🚗 Plat Nomor", "callback_data": "cb:plates"}],
                [{"text": "🤖 Ringkas AI", "callback_data": "cb:ringkas"}, {"text": alarm_lbl, "callback_data": "cb:toggle_alarm"}],
                [{"text": priv_lbl, "callback_data": "cb:toggle_privasi"}, {"text": "⚙️ Atur & Audit", "callback_data": "cb:settings"}],
                [row6[0], row6[1]],
            ]
        }

    def _ptz_markup(self) -> dict:
        rows = [
            [{"text": "⬆️ Atas", "callback_data": "cb:ptz_up"}],
            [{"text": "⬅️ Kiri", "callback_data": "cb:ptz_left"}, {"text": "⏹️ Stop", "callback_data": "cb:ptz_stop"}, {"text": "➡️ Kanan", "callback_data": "cb:ptz_right"}],
            [{"text": "⬇️ Bawah", "callback_data": "cb:ptz_down"}],
        ]
        presets = ptz.list_saved_presets()
        if presets:
            for i in range(0, min(len(presets), 6), 2):
                chunk = presets[i:i + 2]
                rows.append([
                    {"text": f"{'🏠 ' if p['is_home'] else '📍 '}{p['name']}", "callback_data": f"cb:preset_{p['id']}"}
                    for p in chunk
                ])
        rows.append([{"text": "🎥 Sweep 180° Sekarang", "callback_data": "cb:sweep_now"}, {"text": "🏠 Home", "callback_data": "cb:ptz_home"}])
        rows.append([{"text": "📸 Foto", "callback_data": "cb:foto"}, {"text": "⬅️ Menu", "callback_data": "cb:menu"}])
        return {"inline_keyboard": rows}

    def _events_markup(self) -> dict:
        return {
            "inline_keyboard": [
                [{"text": "🚨 Mencurigakan", "callback_data": "cb:events_sus"}, {"text": "🎬 Klip Terakhir", "callback_data": "cb:klip"}],
                [{"text": "📊 Analitik 7H", "callback_data": "cb:analytics"}, {"text": "📄 Laporan HTML", "callback_data": "cb:report"}],
                [{"text": "⬅️ Menu Utama", "callback_data": "cb:menu"}],
            ]
        }

    def _drive_markup(self) -> dict:
        return {
            "inline_keyboard": [
                [{"text": "☁️ Sync Drive", "callback_data": "cb:sync"}, {"text": "🎞️ Buat & Kirim Timelapse", "callback_data": "cb:timelapse"}],
                [{"text": "🧹 Bersihkan Kuota", "callback_data": "cb:cleanup"}, {"text": "⬅️ Menu Utama", "callback_data": "cb:menu"}],
            ]
        }

    def _settings_markup(self) -> dict:
        pat_lbl = "🔄 Patroli: ON" if cfg.PTZ_PATROL_ENABLED else "🔄 Patroli: OFF"
        nv_lbl = f"🌙 Malam: {cfg.NIGHT_VISION_MODE.upper()} ({cfg.NIGHT_PERSON_ACTION})"
        return {
            "inline_keyboard": [
                [{"text": "🔔 Toggle Alarm", "callback_data": "cb:toggle_alarm"}, {"text": "🙈 Toggle Privasi", "callback_data": "cb:toggle_privasi"}],
                [{"text": "🚨 Toggle Sirine Auto", "callback_data": "cb:toggle_siren_auto"}, {"text": nv_lbl, "callback_data": "cb:toggle_night_action"}],
                [{"text": pat_lbl, "callback_data": "cb:toggle_patrol"}, {"text": "🔍 Cari Kamera Wi-Fi", "callback_data": "cb:heal"}],
                [{"text": "🧪 Tes 2 Key DeepSeek", "callback_data": "cb:ai_test"}, {"text": "📜 Kirim Audit CSV", "callback_data": "cb:audit"}],
                [{"text": "⬅️ Menu Utama", "callback_data": "cb:menu"}],
            ]
        }

    def _latest_clip_path(self) -> pathlib.Path | None:
        klip_dir = cfg.DATA_DIR / "klip"
        if klip_dir.is_dir():
            files = sorted([p for p in klip_dir.glob("*.mp4") if p.is_file() and p.stat().st_size > 0], key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                return files[0]
        for ev in db.list_events(limit=8):
            cp = ev.get("clip_path")
            if cp:
                p = cfg.DATA_DIR / cp
                if p.is_file() and p.stat().st_size > 0:
                    return p
        return None

    def _dashboard_text(self) -> str:
        du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
        ai_m = deepseek_pool.get_status()["metrics"]
        tun_url = tunnel.tunnel.get_url()
        lan = cfg.lan_ips()
        lines = [
            "🛡️ CCTV Satpam v12.5 — Command Center",
            f"• Kamera EZVIZ: {'🟢 Online' if detector.is_stream_online() else '🔴 Standby/Offline'} ({detector.fps} FPS)",
            f"• go2rtc Hub: {'🟢 Aktif (1 Koneksi)' if hub.is_api_up(0.5) else '🔴 Offline'} | Perekam: {'🟢 Aktif' if recorder.running else '⏸️ Menunggu'}",
            f"• Siaga Penuh: {'🔔 ON' if cfg.INSTANT_ALARM else 'OFF'} | Privasi: {'🙈 ON' if cfg.PRIVACY_MODE else 'OFF'}",
            f"• Patroli PTZ ({cfg.PTZ_PATROL_START}-{cfg.PTZ_PATROL_END} · {cfg.PTZ_PATROL_INTERVAL_MIN}m): {'🟢 ON' if cfg.PTZ_PATROL_ENABLED else 'OFF'} | Foto 3 Kanal: {'📸 ON' if cfg.PTZ_PATROL_SEND_PHOTO else 'OFF'}",
            f"• Disk Bebas: {round(du.free / (1024**3), 1)} / {round(du.total / (1024**3), 1)} GB | Timelapse: {timelapse.timelapse.frames_today_count()} frame",
            f"• DeepSeek 2×5: {ai_m['calls_ok']} OK ({ai_m['last_model'] or cfg.DEEPSEEK_MODEL})",
        ]
        if lan:
            lines.append(f"• Wi-Fi Rumah: http://{lan[0]}:{cfg.V10_PORT}")
        if tun_url:
            lines.append(f"• Luar Rumah (4G): {tun_url}")
        lines.append("\nPilih menu di bawah atau ketik pertanyaan apa saja untuk DeepSeek AI:")
        return "\n".join(lines)

    def send_dashboard(self, chat_id: str = "") -> bool:
        return notifier.send_telegram_text(self._dashboard_text(), chat_id=chat_id, reply_markup=self._menu_markup())

    def handle_command(
        self,
        cmd_text: str,
        chat_id: str = "",
        *,
        message_id: int = 0,
        prefer_edit: bool = False,
        send_text_fn=None,
        send_photo_fn=None,
        grab_photo_fn=None,
        send_video_fn=None,
        send_doc_fn=None,
        reply_markup_sink: list | None = None,
    ) -> str:
        """Proses perintah teks/tombol Telegram secara interaktif (setara penuh dengan Aplikasi)."""
        def _send_txt(txt: str, markup: dict | None = None):
            if reply_markup_sink is not None and markup:
                reply_markup_sink.append(markup)
            if send_text_fn is not None:
                send_text_fn(txt)
            elif prefer_edit and message_id > 0:
                notifier.edit_telegram_text(chat_id, message_id, txt, reply_markup=markup)
            else:
                notifier.send_telegram_text(txt, chat_id=chat_id, reply_markup=markup)

        def _send_pic(img: bytes, cap: str, markup: dict | None = None):
            if reply_markup_sink is not None and markup:
                reply_markup_sink.append(markup)
            if send_photo_fn is not None:
                send_photo_fn(img, cap)
            else:
                notifier.send_telegram_photo(img, cap, chat_id=chat_id, reply_markup=markup)

        def _send_vid(vp: pathlib.Path, cap: str, markup: dict | None = None) -> bool:
            if reply_markup_sink is not None and markup:
                reply_markup_sink.append(markup)
            if send_video_fn is not None:
                return bool(send_video_fn(vp, cap))
            return notifier.send_telegram_video(vp, cap, chat_id=chat_id, reply_markup=markup)

        def _send_doc(fb: bytes, fname: str, cap: str = "") -> bool:
            if send_doc_fn is not None:
                return bool(send_doc_fn(fb, fname, cap))
            return notifier.send_telegram_document(fb, fname, caption=cap, chat_id=chat_id)

        grab_pic = grab_photo_fn or self._grab_live_jpg
        raw = (cmd_text or "").strip()
        parts = raw.split()
        cmd = parts[0].lower().split("@")[0] if parts else ""
        arg = parts[1].lower() if len(parts) > 1 else ""
        arg_rest = raw[len(parts[0]):].strip() if parts else ""
        self.last_command = raw[:80]
        self.last_command_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if cmd in ("/start", "/menu", "menu"):
            msg = self._dashboard_text()
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd in ("/help", "/bantuan"):
            reply = (
                "🤖 Bot CCTV Satpam v12.3 (Sinkron Penuh dengan Aplikasi)\n\n"
                "Perintah lengkap:\n"
                "/menu — Panel Kontrol Interaktif (tombol semua menu)\n"
                "/foto — Ambil foto live kamera saat ini\n"
                "/klip — Kirim video klip MP4 kejadian terakhir\n"
                "/putar kiri|kanan|atas|bawah|patroli — Kontrol PTZ\n"
                "/kejadian [bahaya] — 6 kejadian terbaru\n"
                "/analitik — Statistik aktivitas 7 hari\n"
                "/drive — Status Google Drive, rekaman lokal & Timelapse\n"
                "/timelapse — Buat & kirim video Timelapse hari ini\n"
                "/plat [cari] — Top 10 plat nomor terbaca\n"
                "/laporan — Ringkasan + kirim file laporan HTML\n"
                "/patroli on|off — Patroli malam PTZ\n"
                "/alarm on|off — Mode Siaga Penuh\n"
                "/privasi on|off — Mode Privasi (jeda deteksi)\n"
                "/tanya <teks> — Tanya DeepSeek AI (atau ketik langsung tanpa /)\n"
                "/cari — Cari & pulihkan kamera di Wi-Fi\n"
                "/sync — Sync & bersihkan lokal ke Google Drive\n"
                "/ai — Uji 2 API Key DeepSeek 2×5\n"
                "/audit — Log audit + kirim file CSV\n"
                "/link — Link akses Wi-Fi & Luar Rumah (4G/5G)\n"
                "/status — Status ringkas sistem"
            )
            _send_txt(reply, self._menu_markup())
            return reply

        if cmd == "/live":
            live_url = self._tg_live_url()
            if live_url:
                self._sync_chat_menu_button(live_url)
                kb = {
                    "inline_keyboard": [
                        [{"text": "📺 BUKA LIVE VIDEO SMOOTH (TANPA DELAY)", "web_app": {"url": live_url}}],
                        [{"text": "🎞️ Kirim Klip 5 Detik ke Chat", "callback_data": "cb:video"}, {"text": "🏠 Menu", "callback_data": "cb:menu"}],
                    ]
                }
                msg = (
                    "📺 Live Video Smooth Siap Ditonton di Dalam Telegram!\n"
                    "• Mode: WebRTC Tanpa Delay (< 300ms) + Smooth 25fps + Suara Live Otomatis\n"
                    "• Dilengkapi PTZ, Sirine, Lampu & Profil Orang AI langsung di layar.\n\n"
                    "Tekan tombol di bawah:"
                )
                _send_txt(msg, kb)
                return msg
            msg = "⏳ Direct Tunnel HTTPS sedang disiapkan agar Live Mini App bisa dibuka di dalam Telegram. Ketik /video untuk cuplikan video 5 detik sekarang atau coba /live 10 detik lagi."
            _send_txt(msg, {"inline_keyboard": [[{"text": "🎞️ Kirim Video 5 Detik", "callback_data": "cb:video"}, {"text": "🏠 Menu", "callback_data": "cb:menu"}]]})
            return msg

        if cmd == "/video":
            import subprocess
            import tempfile
            from ..settings import find_ffmpeg
            ff = find_ffmpeg()
            src = hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL
            if not (ff and src):
                msg = "⚠️ FFmpeg atau RTSP kamera belum siap untuk merekam video live."
                _send_txt(msg, self._menu_markup())
                return msg
            _send_txt("🎞️ Merekam cuplikan live 5 detik smooth (25fps + suara jernih)...")
            tmp_mp4 = pathlib.Path(tempfile.gettempdir()) / f"cctv_live_{int(time.time())}.mp4"
            try:
                cmd_ff = [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-rtsp_transport", "tcp", "-i", src,
                    "-t", "5", "-c:v", "copy", "-c:a", "aac", "-b:a", "96k",
                    "-movflags", "+faststart", str(tmp_mp4),
                ]
                r = subprocess.run(cmd_ff, timeout=20, capture_output=True)
                if r.returncode == 0 and tmp_mp4.is_file() and tmp_mp4.stat().st_size > 10_000:
                    cap = f"🎞️ Live Video CCTV ({datetime.datetime.now().strftime('%d-%m-%Y %H:%M:%S')})"
                    _send_vid(tmp_mp4, cap, self._menu_markup())
                    return cap
                msg = "⚠️ Gagal merekam video live saat ini (kamera mungkin sedang reconnect)."
                _send_txt(msg, self._menu_markup())
                return msg
            finally:
                tmp_mp4.unlink(missing_ok=True)

        if cmd in ("/foto", "/cek"):
            jpg = grab_pic()
            if jpg:
                from ..video import hud_overlay
                recent_dets = detector.latest_detections if (time.time() - detector.latest_detections_ts) < 6.0 else []
                recent_prof = detector.latest_person_profile if (time.time() - detector.latest_person_profile_ts) < 12.0 else {}
                cap = hud_overlay.build_concise_caption(
                    title_prefix="📸 Live CCTV",
                    detections=recent_dets,
                    profile=recent_prof,
                    fps=detector.fps,
                    siaga_on=cfg.INSTANT_ALARM,
                    recorder_running=recorder.running,
                )
                kb = {"inline_keyboard": [
                    [{"text": "📸 Foto Ulang", "callback_data": "cb:foto"}, {"text": "🕵️ Analisa", "callback_data": "cb:analisa"}],
                    [{"text": "🕹️ PTZ & Posisi", "callback_data": "cb:ptz"}, {"text": "🏠 Menu", "callback_data": "cb:menu"}],
                ]}
                _send_pic(jpg, cap, kb)
                return cap
            msg = "⚠️ Kamera belum mengirim gambar saat ini. Tekan /cari atau tombol di bawah untuk memindai kamera."
            _send_txt(msg, {"inline_keyboard": [[{"text": "🔍 Cari Kamera", "callback_data": "cb:heal"}, {"text": "🏠 Menu", "callback_data": "cb:menu"}]]})
            return msg

        if cmd in ("/analisa", "/profil", "/orang"):
            from ..ai import person_profiler
            res, jpg = detector.analyze_live_frame(use_deepseek=True)
            if not res.get("found"):
                # Jika saat ini kosong, tampilkan juga profil orang terakhir yang tercatat (bila ada)
                last_p = detector.latest_person_profile
                base_msg = f"🕵️ Analisa Live CCTV:\n{res.get('message') or 'Tidak ada orang terdeteksi saat ini (area kosong/aman).'}"
                if last_p:
                    base_msg += f"\n\n📌 Profil Orang Terakhir ({last_p.get('ts', '-')}):\n" + person_profiler.format_profile_lines(last_p)
                if jpg:
                    _send_pic(jpg, base_msg, self._menu_markup())
                else:
                    _send_txt(base_msg, self._menu_markup())
                return base_msg
            prof = res.get("profile") or {}
            cap = (
                f"🕵️ Analisa Intelijen Orang Live ({prof.get('ts', '-')})\n"
                + person_profiler.format_profile_lines(prof)
                + (f"\n\n🤖 DeepSeek: {res.get('summary')}" if res.get("summary") else "")
            )
            kb = notifier.siren_stop_markup() if prof.get("danger_verdict") in ("BERBAHAYA", "KRITIS") else self._menu_markup()
            if jpg:
                _send_pic(jpg, cap, kb)
            else:
                _send_txt(cap, kb)
            return cap

        if cmd == "/klip":
            vp = self._latest_clip_path()
            if vp:
                cap = f"🎬 Klip Terbaru: {vp.name} ({round(vp.stat().st_size / (1024*1024), 2)} MB)"
                if _send_vid(vp, cap, {"inline_keyboard": [[{"text": "📸 Live Foto", "callback_data": "cb:foto"}, {"text": "🏠 Menu", "callback_data": "cb:menu"}]]}):
                    return cap
            msg = "📭 Belum ada file klip MP4 yang tersimpan atau ukuran terlalu besar."
            _send_txt(msg, self._events_markup())
            return msg

        if cmd in ("/link", "/remote", "/luar"):
            tun_url = tunnel.tunnel.get_url()
            lan = cfg.lan_ips()
            lan_str = f"http://{lan[0]}:{cfg.V10_PORT}" if lan else f"http://192.168.1.11:{cfg.V10_PORT}"
            if tun_url:
                msg = (
                    f"🌐 Link Akses Luar Rumah (4G/5G):\n{tun_url}\n\n"
                    f"🏠 Link Wi-Fi Rumah (LAN):\n{lan_str}\n\n"
                    "Buka aplikasi CCTV -> tekan tombol Wi-Fi / Luar Rumah di pojok kanan atas -> tempel link Luar Rumah di atas."
                )
            else:
                msg = (
                    "⏳ Direct Cloudflare Tunnel belum siap atau sedang menyambung.\n"
                    f"Status tunnel: {'berjalan' if tunnel.tunnel.running else 'menunggu'}\n"
                    f"Error terakhir: {tunnel.tunnel.last_error or '-'}\n"
                    f"🏠 Link Wi-Fi Rumah: {lan_str}"
                )
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/status":
            du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
            ai_m = deepseek_pool.get_status()["metrics"]
            tun_url = tunnel.tunnel.get_url()
            msg = (
                f"📊 Status CCTV Satpam v12.3\n"
                f"• Kamera EZVIZ: {'🟢 Online' if detector.is_stream_online() else '🔴 Offline'} ({detector.fps} FPS)\n"
                f"• go2rtc Hub: {'🟢 Aktif (1 Koneksi)' if hub.is_api_up(0.5) else '🔴 Mati'}\n"
                f"• Perekam 24 Jam: {'🟢 Merekam' if recorder.running else '🔴 Berhenti'}\n"
                f"• Siaga Penuh: {'🔔 ON' if cfg.INSTANT_ALARM else 'OFF'} | Privasi: {'🙈 ON' if cfg.PRIVACY_MODE else 'OFF'}\n"
                f"• Disk Bebas: {round(du.free / (1024**3), 1)} / {round(du.total / (1024**3), 1)} GB\n"
                f"• DeepSeek AI: {ai_m['calls_ok']} OK · {ai_m['last_model'] or cfg.DEEPSEEK_MODEL}"
            )
            if tun_url:
                msg += f"\n• Akses Luar (Direct): {tun_url}"
            lan = cfg.lan_ips()
            if lan:
                msg += f"\n• Akses Wi-Fi Rumah: http://{lan[0]}:{cfg.V10_PORT}"
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/terakhir":
            evs = db.list_events(limit=1)
            if not evs:
                msg = "Belum ada kejadian yang tercatat."
                _send_txt(msg, self._events_markup())
                return msg
            it = evs[0]
            reasons = ", ".join(it.get("reasons") or [])
            cap_lines = [f"🚨 MENCURIGAKAN: {it['label']}" if it["suspicious"] else f"📌 {it['label']}", f"Waktu: {it['ts']}"]
            if reasons:
                cap_lines.append(f"Alasan: {reasons}")
            if it.get("plate_number"):
                cap_lines.append(f"Plat: {it['plate_number']}")
            cap_lines.append(f"AI: {it.get('ai_summary') or '-'}")
            cap = "\n".join(cap_lines)
            p = cfg.DATA_DIR / it["photo_path"] if it.get("photo_path") else None
            if p and p.is_file():
                _send_pic(p.read_bytes(), cap, self._events_markup())
            else:
                _send_txt(cap, self._events_markup())
            return cap

        if cmd in ("/kejadian", "/events"):
            sus_only = arg in ("bahaya", "mencurigakan", "sus", "alert")
            evs = db.list_events(limit=6, suspicious_only=sus_only)
            if not evs:
                msg = "📭 Belum ada kejadian" + (" mencurigakan." if sus_only else " tercatat.")
            else:
                hdr = "🚨 Kejadian Mencurigakan Terbaru:" if sus_only else "📋 6 Kejadian Terbaru:"
                lines = [
                    f"• [{e['ts']}] {'🚨' if e['suspicious'] else '📌'} {e['label']}"
                    + (f" [{e['plate_number']}]" if e.get("plate_number") else "")
                    + (f" — {e['ai_summary'][:70]}" if e.get("ai_summary") else "")
                    for e in evs
                ]
                msg = hdr + "\n" + "\n".join(lines)
            _send_txt(msg, self._events_markup())
            return msg

        if cmd in ("/analitik", "/analytics"):
            an = db.compute_analytics(days=7)
            top_cats = ", ".join(f"{k}:{v}" for k, v in (an.get("by_category") or {}).items()) or "-"
            msg = (
                f"📊 Analitik Keamanan (7 Hari)\n"
                f"• Total kejadian: {an.get('total', 0)}\n"
                f"• Mencurigakan: {an.get('suspicious', 0)}\n"
                f"• Kategori: {top_cats}\n"
                f"• Hari aktif: {len(an.get('daily') or [])} hari"
            )
            _send_txt(msg, self._events_markup())
            return msg

        if cmd == "/drive":
            q = storage.get_quota()
            loc = storage.list_local_recordings(limit=100)
            tl = timelapse.timelapse.list_timelapses()
            q_str = f"{q.get('used_gb', 0)} / {q.get('limit_gb', 0)} GB ({q.get('pct', 0)}%)" if q.get("configured") else "Belum dihubungkan"
            msg = (
                f"☁️ Google Drive, Rekaman Lokal & Timelapse\n"
                f"• Kuota Google Drive: {q_str}\n"
                f"• Rekaman lokal aktif: {len(loc)} file\n"
                f"• Frame Timelapse hari ini: {tl.get('frames_today', 0)}\n"
                f"• Video Timelapse tersedia: {len(tl.get('videos') or [])}"
            )
            _send_txt(msg, self._drive_markup())
            return msg

        if cmd in ("/ringkas", "/summary"):
            today = datetime.datetime.now().strftime("%Y-%m-%d")
            evs, total_today = db.query_events(limit=15, since=f"{today} 00:00:00")
            ctx = {"total_hari_ini": total_today, "events": evs[:10], "camera_online": detector.is_stream_online()}
            ok, ans, mod = deepseek_pool.chat([
                {"role": "system", "content": "Ringkas kondisi keamanan rumah hari ini dalam 4-6 baris singkat bahasa Indonesia berdasarkan data nyata."},
                {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)},
            ], max_tokens=450)
            msg = f"🛡️ Ringkasan DeepSeek ({mod}):\n\n{ans}" if ok else f"🛡️ Ringkasan Lokal: tercatat {total_today} kejadian hari ini."
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd in ("/preset", "/posisi"):
            parts = arg_rest.split()
            sub = parts[0].lower() if parts else "list"
            if sub in ("simpan", "save", "set") and len(parts) >= 2:
                is_home = parts[-1].lower() in ("home", "default")
                name = " ".join(parts[1:-1] if (is_home and len(parts) >= 3) else parts[1:]).strip()
                res = ptz.save_named_preset(name, is_home=is_home)
                msg = f"📍 {res.get('message') or res.get('error')}"
            elif sub in ("ke", "goto", "lihat") and len(parts) >= 2:
                target = " ".join(parts[1:]).strip()
                res = ptz.goto_named_preset(target)
                msg = f"🎯 {res.get('message') or res.get('error')}"
            elif sub in ("hapus", "del", "delete") and len(parts) >= 2:
                target = " ".join(parts[1:]).strip()
                res = ptz.delete_named_preset(target)
                msg = f"🗑️ {res.get('message') or res.get('error')}"
            else:
                ps = ptz.list_saved_presets()
                if ps:
                    lines = "\n".join(f"• {'🏠 ' if p['is_home'] else '📍 '}{p['name']}" for p in ps)
                    msg = f"📍 Posisi Kamera Tersimpan (Default DIAM — tidak berputar sendiri):\n{lines}\n\nPerintah: `/preset simpan Pintu home`, `/preset ke Pintu`, `/preset hapus Pintu`"
                else:
                    msg = "📍 Belum ada posisi kamera tersimpan.\nGeser kamera lewat tombol PTZ, lalu simpan dengan: `/preset simpan Pintu home`"
            _send_txt(msg, self._ptz_markup())
            return msg

        if cmd == "/sweep":
            if arg in ("now", "sekarang", "jalankan", "rekam"):
                _send_txt("🎥 Memulai rekaman Sweep 180° (Kiri → Kanan → wajib kembali ke posisi semula)... video dikirim ke Telegram & Discord.")
                res = sweep180.sweep180.run_sweep_once()
                msg = f"🎥 Sweep 180° selesai: {res.get('message')}"
            elif arg in ("on", "1", "aktif"):
                cfg.update_env({"SWEEP_180_ENABLED": "1"})
                msg = f"✅ Auto Sweep 180° AKTIF (tiap {cfg.SWEEP_180_INTERVAL_MIN} menit → kirim Telegram & Discord → kembali Home)."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"SWEEP_180_ENABLED": "0"})
                msg = "⏸️ Auto Sweep 180° dimatikan sementara."
            else:
                st = sweep180.sweep180.status()
                msg = (
                    "🎥 Status Auto Sweep 180°\n"
                    f"• Aktif: {'✅ YA' if st['enabled'] else '❌ OFF'} (tiap {st['interval_min']} menit)\n"
                    f"• Durasi per sisi: {st['half_sec']} detik\n"
                    f"• Terakhir: {st['last_time'] or '-'} ({st['last_msg']})\n"
                    "Perintah: `/sweep now` · `/sweep on|off`"
                )
            _send_txt(msg, self._ptz_markup())
            return msg

        if cmd == "/motion":
            if arg in ("on", "1", "aktif"):
                cfg.update_env({"MOTION_DETECT_ENABLED": "1", "MOTION_NOTIFY_ALL": "1"})
                msg = "✅ Sensor Gerakan Instan AKTIF (menangkap semua pergerakan di detik itu juga!)."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"MOTION_DETECT_ENABLED": "0"})
                msg = "⏸️ Sensor Gerakan Instan dimatikan (hanya deteksi YOLO)."
            elif arg in ("sensitif", "tinggi", "high"):
                cfg.update_env({"MOTION_DETECT_ENABLED": "1", "MOTION_MIN_AREA_PCT": "0.18", "MOTION_DIFF_THRESH": "14"})
                msg = "⚡ Sensor Gerakan disetel ke **SUPER SENSITIF** (gerakan sangat halus/samar langsung tertangkap!)."
            elif arg in ("normal", "sedang"):
                cfg.update_env({"MOTION_DETECT_ENABLED": "1", "MOTION_MIN_AREA_PCT": "0.35", "MOTION_DIFF_THRESH": "18"})
                msg = "🎯 Sensor Gerakan disetel ke **NORMAL** (0.35% area, ambang 18)."
            else:
                msg = (
                    "⚡ Status Sensor Gerakan Instan (v19.3)\n"
                    f"• Aktif: {'✅ YA' if cfg.MOTION_DETECT_ENABLED else '❌ OFF'}\n"
                    f"• Sensitivitas: area ≥ {cfg.MOTION_MIN_AREA_PCT}% · ambang {cfg.MOTION_DIFF_THRESH} · jeda {cfg.MOTION_COOLDOWN_SEC}s\n"
                    "Perintah: `/motion on|off|sensitif|normal`"
                )
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/hud":
            if arg in ("on", "1", "aktif"):
                cfg.update_env({"HUD_OVERLAY_ENABLED": "1"})
                msg = "✅ Kotak deteksi HUD di Foto Live, Notifikasi & Stream MJPEG: **AKTIF**."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"HUD_OVERLAY_ENABLED": "0"})
                msg = "⏹️ Kotak deteksi HUD dimatikan (tampilan bersih)."
            else:
                msg = f"🎯 Status Kotak Deteksi HUD: **{'AKTIF' if cfg.HUD_OVERLAY_ENABLED else 'OFF'}**. Gunakan `/hud on|off`."
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd in ("/bersih", "/perf"):
            res = perf_guard.perf_guard.run_maintenance()
            mem = res.get("memory") or {}
            msg = (
                "🧹 Optimasi & Pembersihan Server Selesai\n"
                f"• File dihapus: {res.get('removed', 0)} ({res.get('freed_mb', 0)} MB)\n"
                f"• GC memori Python: {res.get('gc_collected', 0)} objek dibebaskan\n"
                f"• RAM bebas: {mem.get('system_free_mb', 0)} MB (terpakai {mem.get('system_used_pct', 0)}%)\n"
                f"• SQLite WAL: {'✅ OK' if res.get('wal_ok') else '⚠️ Skip'}"
            )
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/reset":
            from ..settings import apply_optimal_v19_defaults
            res = apply_optimal_v19_defaults()
            msg = f"♻️ {res.get('message')}"
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/update":
            if arg in ("now", "paksa", "sekarang", "cek"):
                res = updater.updater.check_and_apply(force=(arg in ("now", "paksa", "sekarang")))
                msg = f"🔄 Auto-Update: {res.get('message')}"
            elif arg in ("on", "1", "aktif"):
                cfg.update_env({"AUTO_UPDATE_ENABLED": "1"})
                msg = "✅ Auto-Update otomatis DIAKTIFKAN (cek GitHub tiap 5 menit)."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"AUTO_UPDATE_ENABLED": "0"})
                msg = "⏸️ Auto-Update otomatis DIMATIKAN sementara."
            else:
                st = updater.updater.status()
                msg = (
                    "🔄 Status Auto-Update Otomatis (v18.0)\n"
                    f"• Aktif: {'✅ YA' if st['enabled'] else '❌ OFF'} (cek tiap {st['interval_sec'] // 60} menit)\n"
                    f"• Commit terpasang: `{st['installed_sha'][:7] or '-'}`\n"
                    f"• Commit GitHub: `{st['remote_sha'][:7] or '-'}`\n"
                    f"• Terakhir cek: {st['last_check'] or '-'}\n"
                    f"• Total update otomatis: {st['updates_applied']}x\n"
                    "Perintah: `/update cek` · `/update now` · `/update on|off`"
                )
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/home":
            res = ptz.goto_home_preset()
            msg = f"🏠 {res.get('message') or res.get('error')}"
            _send_txt(msg, self._ptz_markup())
            return msg

        if cmd in ("/keluarga", "/wajah"):
            from ..ai import face_registry
            parts = arg_rest.split()
            sub = parts[0].lower() if parts else "daftar"
            if sub in ("tambah", "add", "daftar") and len(parts) >= 2:
                name = " ".join(parts[1:]).strip()
                jpg = grab_pic() or b""
                res = face_registry.register_face_from_image(name, bgr_img=detector._last_frame, jpg_bytes=jpg)
                msg = f"{'✅' if res.get('ok') else '⚠️'} {res.get('message') or res.get('error')}"
            elif sub in ("hapus", "del") and len(parts) >= 2 and parts[1].isdigit():
                ok_d = db.delete_known_face(int(parts[1]))
                msg = f"🗑️ Wajah ID {parts[1]} dihapus." if ok_d else "⚠️ ID wajah tidak ditemukan."
            else:
                faces = db.list_known_faces()
                if faces:
                    lines = "\n".join(f"• #{f['id']} {f['name']} ({f.get('role', 'Keluarga')})" for f in faces[:12])
                    msg = f"👨‍👩‍👧‍👦 Daftar Wajah Keluarga Terdaftar ({len(faces)}):\n{lines}\n\nTambah: `/keluarga tambah Nama` · Hapus: `/keluarga hapus <id>`"
                else:
                    msg = "👨‍👩‍👧‍👦 Belum ada wajah keluarga terdaftar.\nMinta anggota keluarga menghadap kamera lalu kirim: `/keluarga tambah Ayah`"
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd in ("/alarm", "/siaga"):
            if arg in ("on", "1", "aktif", "nyala"):
                cfg.update_env({"INSTANT_ALARM": "1"})
                db.record_audit("telegram", "admin", "alarm_on", "Mode Siaga Manual diaktifkan via Telegram")
                msg = "🛡️ **MODE SIAGA AKTIF (Manual)**!\nSetiap orang asing terdeteksi akan langsung memicu peringatan & sirine darurat sampai Anda matikan (`/siaga off`)."
            elif arg in ("off", "0", "mati", "nonaktif"):
                cfg.update_env({"INSTANT_ALARM": "0"})
                db.record_audit("telegram", "admin", "alarm_off", "Mode Siaga Manual dimatikan via Telegram")
                msg = "🔓 **MODE SIAGA DIMATIKAN**.\nKamera kembali ke mode pantau normal (tanpa sirine otomatis)."
            else:
                msg = f"🛡️ Status Mode Siaga Manual: **{'AKTIF' if cfg.INSTANT_ALARM else 'OFF'}**. Gunakan `/siaga on` atau `/siaga off`."
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/putar":
            if arg in ("kiri", "left"):
                res = ptz.ptz_patrol.move("left")
            elif arg in ("kanan", "right"):
                res = ptz.ptz_patrol.move("right")
            elif arg in ("atas", "up"):
                res = ptz.ptz_patrol.move("up")
            elif arg in ("bawah", "down"):
                res = ptz.ptz_patrol.move("down")
            elif arg in ("stop", "henti"):
                res = ptz.ptz_patrol.stop()
            elif arg in ("patroli", "tes", ""):
                res = ptz.ptz_patrol.run_cycle_once(send_photo=True)
            else:
                res = {"ok": False, "message": "Gunakan `/putar kiri|kanan|atas|bawah|stop|patroli`."}
            db.record_audit("telegram", "admin", "ptz_move", f"arg={arg or 'patroli'}: {res.get('message')}")
            ts_now = datetime.datetime.now().strftime("%H:%M:%S")
            msg = f"🎥 PTZ ({ts_now}): {res.get('message') or res.get('error') or '-'}"
            _send_txt(msg, self._ptz_markup())
            return msg

        if cmd == "/patroli":
            arg2 = parts[2].lower() if len(parts) > 2 else ""
            if arg in ("on", "1", "aktif", "nyala"):
                ptz.ptz_patrol.update_patrol(True, cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC)
                db.record_audit("telegram", "admin", "ptz_patrol_config", "Patroli PTZ ON via Telegram")
                msg = f"🔄 Patroli PTZ AKTIF ({cfg.PTZ_PATROL_START}–{cfg.PTZ_PATROL_END}, tiap {cfg.PTZ_PATROL_INTERVAL_MIN} menit · Foto 3 Kanal: {'ON' if cfg.PTZ_PATROL_SEND_PHOTO else 'OFF'})."
            elif arg in ("off", "0", "mati"):
                ptz.ptz_patrol.update_patrol(False, cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC)
                db.record_audit("telegram", "admin", "ptz_patrol_config", "Patroli PTZ OFF via Telegram")
                msg = "⏸️ Patroli PTZ DIMATIKAN."
            elif arg == "24jam":
                ptz.ptz_patrol.update_patrol(True, "00:00", "23:59", cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC, send_photo=True)
                msg = f"🔄 Patroli PTZ 24 Jam AKTIF (00:00–23:59, tiap {cfg.PTZ_PATROL_INTERVAL_MIN} menit + Foto ke Tele/Discord/WA)."
            elif arg == "malam":
                ptz.ptz_patrol.update_patrol(True, "21:00", "05:00", cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC)
                msg = f"🌙 Patroli PTZ Malam AKTIF (21:00–05:00, tiap {cfg.PTZ_PATROL_INTERVAL_MIN} menit)."
            elif arg == "foto":
                en_pic = arg2 not in ("off", "0", "mati")
                ptz.ptz_patrol.update_patrol(cfg.PTZ_PATROL_ENABLED, cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC, send_photo=en_pic)
                msg = f"📸 Kirim foto 3 kanal saat patroli: {'AKTIF' if en_pic else 'MATI'}."
            elif arg.isdigit():
                mins = max(5, min(180, int(arg)))
                ptz.ptz_patrol.update_patrol(True, cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, mins, cfg.PTZ_PATROL_MODE, cfg.PTZ_PATROL_STEP_SEC)
                msg = f"⏱️ Jeda Patroli PTZ diubah menjadi tiap {mins} menit ({cfg.PTZ_PATROL_START}–{cfg.PTZ_PATROL_END})."
            else:
                msg = (
                    f"🔄 Patroli PTZ ({cfg.PTZ_PATROL_START}–{cfg.PTZ_PATROL_END}, tiap {cfg.PTZ_PATROL_INTERVAL_MIN}m): "
                    f"{'ON' if cfg.PTZ_PATROL_ENABLED else 'OFF'} | Foto 3 Kanal: {'ON' if cfg.PTZ_PATROL_SEND_PHOTO else 'OFF'}.\n"
                    "Gunakan `/patroli on|off`, `/patroli 30`, `/patroli 24jam`, `/patroli malam`, atau `/putar patroli`."
                )
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/cari":
            _send_txt("🔍 Memindai Wi-Fi rumah & berkonsultasi dengan DeepSeek AI untuk mencari kamera...")
            res = watchdog.hunt_and_recover(reason="telegram")
            msg = f"🔍 Hasil: {res.get('message') or res.get('diagnosis') or 'Selesai'}"
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/sync":
            res = storage.sync_local_to_drive()
            msg = (
                f"☁️ Google Drive Sync: +{res.get('uploaded', 0)} upload, -{res.get('deleted', 0)} file lokal dihapus ({res.get('freed_mb', 0)} MB bebas)."
                if res.get("ok") else f"⚠️ Sync gagal: {res.get('error', 'Google Drive belum aktif')}"
            )
            _send_txt(msg, self._drive_markup())
            return msg

        if cmd == "/privasi":
            if arg in ("on", "1", "aktif", "nyala"):
                cfg.update_env({"PRIVACY_MODE": "1"})
                db.record_audit("telegram", "admin", "privacy_on", "Mode Privasi aktif via Telegram")
                msg = "🙈 Mode Privasi AKTIF! Deteksi & penyimpanan event dijeda sementara sampai dimatikan."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"PRIVACY_MODE": "0"})
                db.record_audit("telegram", "admin", "privacy_off", "Mode Privasi dimatikan via Telegram")
                msg = "👁️ Mode Privasi DIMATIKAN. Deteksi & keamanan CCTV kembali aktif."
            else:
                msg = f"Mode Privasi saat ini: {'ON' if cfg.PRIVACY_MODE else 'OFF'}. Gunakan `/privasi on` atau `/privasi off`."
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/timelapse":
            def _timelapse_done(res: dict):
                done_msg = f"🎞️ Timelapse: {res.get('message', '-')}"
                vp = pathlib.Path(res["path"]) if res.get("path") else None
                if not (vp and vp.is_file() and _send_vid(vp, done_msg, self._drive_markup())):
                    if vp and vp.is_file():
                        done_msg += "\n⚠️ Video terlalu besar untuk Telegram, buka lewat aplikasi."
                    _send_txt(done_msg, self._drive_markup())

            res = timelapse.timelapse.build_async(on_done=_timelapse_done)
            msg = f"🎞️ Timelapse: {res.get('message', '-')}" + (" Videonya dikirim ke sini setelah selesai." if res.get("ok") else "")
            _send_txt(msg, self._drive_markup())
            return msg

        if cmd in ("/laporan", "/pdf"):
            day_arg = arg_rest.strip()[:10] if arg_rest.strip() and len(arg_rest.strip()) >= 10 else ""
            pdf_b, d, saved_p = report.render_daily_report_pdf(day=day_arg, window_hours=24, save_copy=True)
            msg = (
                f"📋 Laporan Keamanan PDF ({d['period_label']})\n"
                f"• Total: {d['total_events']} | Mencurigakan: {d['suspicious_events']} | Orang: {d['person_events']} | Kendaraan: {d['vehicle_events']}\n"
                f"• Kamera: {'Online' if d['camera_online'] else 'Offline'} | Perekam: {'Aktif' if d['recorder_running'] else 'Standby'} | Disk Bebas: {d['disk_free_gb']} GB\n\n"
                f"Ringkasan ({d['ai_provider']}):\n{d['ai_summary']}"
            )
            _send_txt(msg, self._events_markup())
            fname = f"Laporan_CCTV_{d['day']}.pdf"
            _send_doc(pdf_b, fname, f"📄 Laporan Keamanan Lengkap PDF ({d['period_label']})")
            if cfg.DISCORD_WEBHOOK_URL:
                try:
                    notifier.send_discord_document(pdf_b, fname, f"📄 Laporan Keamanan Harian ({d['day']})", msg)
                except Exception:
                    pass
            return msg

        if cmd == "/plat":
            q = arg_rest.strip().upper()
            rows = db.list_plates(limit=300 if q else 25)
            if q:
                rows = [r for r in rows if q in str(r.get("plate") or "").upper()]
            rows = rows[:10]
            if not rows:
                msg = "Belum ada plat nomor yang cocok dengan pencarian." if q else "Belum ada plat nomor yang terbaca oleh OCR lokal."
            else:
                lines = [f"{i}. {r['plate']} ({r['vehicle_type']}) — {r['seen_count']}x · {r['last_seen']}" for i, r in enumerate(rows, 1)]
                msg = "🚗 Top Plat Nomor Terbanyak:\n" + "\n".join(lines)
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/ai":
            res = deepseek_pool.test_all_keys()
            det = ", ".join(f"Key#{x['key_index']}:{'OK' if x['ok'] else 'Gagal'}" for x in (res.get("results") or []))
            msg = f"🧪 Pool DeepSeek 2×5 ({res.get('model')}): {res.get('keys_active', 0)}/{res.get('keys_total', 0)} Key aktif [{det}]"
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/audit":
            logs = db.list_audit(limit=8)
            if not logs:
                msg = "📜 Log audit masih kosong."
            else:
                lines = [f"• [{l['ts']}] {l['action']} ({l['actor']}) — {l['detail']}" for l in logs]
                msg = "📜 8 Log Audit Terakhir:\n" + "\n".join(lines)
            _send_txt(msg, self._settings_markup())
            _send_doc(db.export_audit_csv(limit=500), "cctv_audit.csv", "📜 Ekspor Log Audit Keamanan (CSV)")
            return msg

        if cmd in ("/sirine", "/siren", "/stop", "/matikan"):
            if cmd in ("/stop", "/matikan") or arg in ("off", "0", "mati", "stop", "berhenti"):
                siren_svc.siren.stop_alarm(by="telegram", turn_off_auto_light=True)
                msg = "✅ Sirine darurat & lampu otomatis telah DIMATIKAN."
            elif arg in ("on", "1", "aktif", "nyala", "bunyi"):
                siren_svc.siren.trigger_alarm(reason="Dibunyikan manual lewat Telegram", by="telegram", mode="manual", turn_on_light=True)
                msg = "🚨🚨 Sirine darurat DIBUNYIKAN TERUS-MENERUS & lampu CCTV dinyalakan!\nKetik `/stop` atau tekan tombol di bawah untuk mematikan."
            elif arg == "auto":
                cfg.update_env({"SIREN_AUTO_ENABLED": "1"})
                msg = "🚨 Sirine Otomatis Malam/Bahaya: **AKTIF** (berbunyi terus sampai Anda hentikan)."
            elif arg == "manual":
                cfg.update_env({"SIREN_AUTO_ENABLED": "0"})
                msg = "🕹️ Sirine diubah ke mode **Manual Saja** (tidak bunyi otomatis)."
            else:
                st = siren_svc.siren.status()
                msg = (
                    f"🚨 Status Sirine Darurat\n"
                    f"• Kondisi: {'🔴 BERBUNYI (' + st['reason'] + ')' if st['active'] else '🟢 Standby'}\n"
                    f"• Mode: {'Otomatis Malam/Bahaya' if st['auto_enabled'] else 'Manual Saja'}\n"
                    f"• Lampu CCTV: {'💡 MENYALA' if st['light_active'] else 'Standby'}\n"
                    "Perintah: `/sirine on`, `/sirine off` (`/stop`), `/sirine auto`, `/sirine manual`."
                )
            _send_txt(msg, notifier.siren_stop_markup() if siren_svc.siren.status()["active"] else self._menu_markup())
            return msg

        if cmd in ("/lampu", "/light"):
            if arg in ("on", "1", "nyala", "aktif"):
                r_l = siren_svc.siren.set_light(True, by="telegram")
                msg = f"💡 Lampu CCTV: {r_l['message']}"
            elif arg in ("off", "0", "mati"):
                r_l = siren_svc.siren.set_light(False, by="telegram")
                msg = f"🌑 Lampu CCTV: {r_l['message']}"
            elif arg == "auto":
                cfg.update_env({"CAMERA_LIGHT_MODE": "auto", "SIREN_LIGHT_AUTO": "1"})
                msg = "💡 Lampu CCTV disetel ke mode **AUTO** (menyala saat sirine/bahaya malam)."
            else:
                st = siren_svc.siren.status()
                msg = f"💡 Status Lampu CCTV: {'MENYALA' if st['light_active'] else 'OFF'} (mode: {cfg.CAMERA_LIGHT_MODE}). Gunakan `/lampu on|off|auto`."
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd == "/ezviz":
            parts = arg_rest.split()
            sub = parts[0].lower() if parts else "status"
            if sub == "set" and len(parts) >= 3:
                acc = parts[1].strip()
                pwd = parts[2].strip()
                reg = ezviz_svc.normalize_region(parts[3] if len(parts) >= 4 else "apiisgp.ezvizlife.com")
                cfg.update_env({
                    "EZVIZ_ENABLED": "1",
                    "EZVIZ_ACCOUNT": acc,
                    "EZVIZ_PASSWORD": pwd,
                    "EZVIZ_REGION": reg,
                })
                ezviz_svc.ezviz_cloud.clear_session(delete_token=True)
                res = ezviz_svc.ezviz_cloud.test_connection()
                msg = (
                    f"☁️ Akun EZVIZ Cloud disimpan (`{acc[:3]}***`, region `{reg}`).\n"
                    f"• Status uji login: {'✅ ' if res.get('ok') else '⚠️ '}{res.get('message')}"
                )
                if res.get("mfa_required"):
                    msg += "\n\nKirim kode OTP dari SMS/Email EZVIZ dengan: `/ezviz otp <kode>`"
            elif sub == "otp" and len(parts) >= 2:
                res = ezviz_svc.ezviz_cloud.test_connection(mfa_code=parts[1].strip())
                msg = f"🔐 Verifikasi OTP EZVIZ: {'✅ ' if res.get('ok') else '⚠️ '}{res.get('message')}"
            elif sub == "test":
                res = ezviz_svc.ezviz_cloud.test_connection()
                devs = "\n".join(f"  - {d['name']} (`{d['serial']}`) {'🟢' if d['online'] else '🔴'}" for d in res.get("devices", [])[:5])
                msg = f"☁️ Tes EZVIZ Cloud: {'✅ ' if res.get('ok') else '⚠️ '}{res.get('message')}" + (f"\n{devs}" if devs else "")
            elif sub == "lampu" and len(parts) >= 2:
                want_on = parts[1].lower() in ("on", "1", "nyala", "aktif")
                ok_l, lmsg = ezviz_svc.ezviz_cloud.set_light(want_on)
                msg = f"{'💡' if ok_l else '⚠️'} {lmsg}"
            elif sub == "sirine" and len(parts) >= 2:
                want_on = parts[1].lower() in ("on", "1", "nyala", "aktif")
                ok_s, smsg = ezviz_svc.ezviz_cloud.set_alarm_sound(want_on)
                msg = f"{'🚨' if ok_s else '⚠️'} {smsg}"
            elif sub in ("diam", "mute", "senyap", "beep"):
                ok_m, mmsg = ezviz_svc.ezviz_cloud.silence_camera_beep()
                msg = f"{'🔇' if ok_m else '⚠️'} {mmsg}"
            else:
                st = ezviz_svc.ezviz_cloud.status()
                msg = (
                    "☁️ Status EZVIZ Cloud API\n"
                    f"• Library pyezvizapi: {'✅ Terpasang' if st['library_installed'] else '❌ Belum terpasang'}\n"
                    f"• Akun: {st['account'] or 'Belum diisi'}\n"
                    f"• Region: `{st['region']}`\n"
                    f"• Kamera Serial: `{st['serial'] or '-'}` ({st['device_name'] or '-'})\n"
                    f"• Koneksi: {'🟢 Terhubung' if st['connected'] else '⚪ Standby'}\n"
                    + (f"• Error terakhir: {st['last_error']}\n" if st.get("last_error") else "")
                    + "\nPerintah:\n"
                    "• `/ezviz set <email> <password> [id|eu|us]`\n"
                    "• `/ezviz test` · `/ezviz otp <kode>`\n"
                    "• `/ezviz lampu on|off` · `/ezviz sirine on|off`"
                )
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd in ("/malam", "/night"):
            if arg in ("auto", "enhance", "ir", "color", "off"):
                cfg.update_env({"NIGHT_VISION_MODE": arg})
                _, nmsg = siren_svc.apply_camera_night_vision(arg)
                msg = f"🌙 Mode Penglihatan Malam disetel ke **{arg.upper()}**.\n{nmsg}"
            elif arg in ("siaga", "alert"):
                cfg.update_env({"NIGHT_PERSON_ACTION": "siaga"})
                msg = "🚨 Aksi saat orang terdeteksi di mode malam: **LANGSUNG MODE SIAGA & SIRINE**."
            elif arg in ("biasa", "normal"):
                cfg.update_env({"NIGHT_PERSON_ACTION": "normal"})
                msg = "📌 Aksi saat orang terdeteksi di mode malam: **NORMAL** (notifikasi biasa tanpa sirine otomatis)."
            else:
                msg = (
                    f"🌙 Mode Penglihatan Malam\n"
                    f"• Filter: **{cfg.NIGHT_VISION_MODE.upper()}** ({cfg.NIGHT_START}–{cfg.NIGHT_END})\n"
                    f"• Orang terdeteksi malam: **{cfg.NIGHT_PERSON_ACTION.upper()}**\n"
                    "Ubah: `/malam auto|enhance|ir|color|off` atau `/malam siaga|biasa`."
                )
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/dengar":
            sec = int(arg) if arg.isdigit() else 10
            sec = max(3, min(30, sec))
            _send_txt(f"🎧 Merekam suara jernih CCTV {sec} detik (filter anti-noise: {cfg.AUDIO_DENOISE_LEVEL})...")
            src = hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL
            ok, mp3_b, info = audio_svc.capture_clean_audio_clip(src, seconds=sec, level=cfg.AUDIO_DENOISE_LEVEL)
            if ok and mp3_b:
                notifier.send_telegram_audio(
                    mp3_b,
                    filename=f"cctv_jernih_{sec}s.mp3",
                    caption=f"🎧 Audio Jernih CCTV ({sec}s · filter {cfg.AUDIO_DENOISE_LEVEL})",
                    chat_id=chat_id,
                    title="Suara Jernih CCTV (Anti-Noise)",
                )
                return info
            _send_txt(f"⚠️ {info}", self._menu_markup())
            return info

        if cmd == "/audio":
            if arg in ("off", "light", "strong", "voice"):
                cfg.update_env({"AUDIO_DENOISE_LEVEL": arg})
                if hub.is_api_up(0.5):
                    hub.reload_config()
                db.record_audit("telegram", "admin", "audio_config", f"denoise={arg} via Telegram")
                msg = f"🎧 Filter Anti-Noise diubah ke: {audio_svc.DENOISE_PROFILES[arg]['label']} (`{arg}`)."
            else:
                st = audio_svc.get_audio_settings()
                msg = (
                    f"🎧 Status Audio & Interkom v13.0\n"
                    f"• Filter aktif: {st['denoise_label']} (`{st['denoise_level']}`)\n"
                    f"• Gain / Boost: {st['gain']}x\n"
                    f"• Rekaman anti-noise: {'ON' if st['denoise_record'] else 'OFF'}\n"
                    f"• Komunikasi 2-arah: {'ON' if st['two_way_enabled'] else 'OFF'}\n"
                    "Ubah filter: `/audio strong`, `/audio voice`, `/audio light`, atau `/audio off`.\n"
                    "Kirim **Voice Note** di chat ini untuk bicara langsung ke speaker CCTV!"
                )
            _send_txt(msg, self._settings_markup())
            return msg

        if cmd == "/tanya" or (raw and not cmd.startswith("/")):
            question = arg_rest if cmd == "/tanya" else raw
            if not question:
                msg = "Ketik pertanyaan Anda setelah `/tanya`, contoh: `/tanya apakah ada orang mencurigakan hari ini?`"
                _send_txt(msg, self._menu_markup())
                return msg
            ctx = {
                "camera_online": detector.is_stream_online(),
                "fps": detector.fps,
                "recorder_running": recorder.running,
                "instant_alarm": cfg.INSTANT_ALARM,
                "privacy_mode": cfg.PRIVACY_MODE,
                "recent_events": db.list_events(limit=8),
            }
            ok, txt, mod = deepseek_pool.chat([
                {"role": "system", "content": "Anda Asisten Keamanan CCTV Satpam v12.3 berbahasa Indonesia. Jawab singkat & faktual berdasarkan data."},
                {"role": "user", "content": f"Data:\n{ctx}\n\nPertanyaan: {question}"},
            ], max_tokens=400)
            msg = f"🤖 DeepSeek ({mod}):\n{txt}" if ok else f"🤖 DeepSeek sedang sibuk ({mod}). Kamera {'Online' if ctx['camera_online'] else 'Offline'} ({ctx['fps']} FPS)."
            _send_txt(msg, self._menu_markup())
            return msg

        if cmd.startswith("/"):
            msg = "Perintah belum dikenal. Ketik /menu untuk Panel Kontrol atau /help untuk daftar perintah."
            _send_txt(msg, self._menu_markup())
            return msg
        return ""

    def handle_callback(
        self,
        cb_data: str,
        chat_id: str = "",
        message_id: int = 0,
        *,
        send_text_fn=None,
        send_photo_fn=None,
        grab_photo_fn=None,
        send_video_fn=None,
        send_doc_fn=None,
        reply_markup_sink: list | None = None,
    ) -> str:
        """Tangani klik tombol Inline Keyboard Telegram agar setara penuh dengan tab & tombol Aplikasi."""
        data = (cb_data or "").strip()
        kw = {
            "chat_id": chat_id,
            "message_id": message_id,
            "send_text_fn": send_text_fn,
            "send_photo_fn": send_photo_fn,
            "grab_photo_fn": grab_photo_fn,
            "send_video_fn": send_video_fn,
            "send_doc_fn": send_doc_fn,
            "reply_markup_sink": reply_markup_sink,
        }
        simple_map = {
            "cb:menu": ("/menu", True),
            "cb:siren_on": ("/sirine on", False),
            "cb:siren_stop": ("/sirine off", False),
            "cb:light_on": ("/lampu on", True),
            "cb:light_off": ("/lampu off", True),
            "cb:foto": ("/foto", False),
            "cb:live": ("/live", False),
            "cb:video": ("/video", False),
            "cb:analisa": ("/analisa", False),
            "cb:dengar": ("/dengar 10", False),
            "cb:klip": ("/klip", False),
            "cb:ptz_up": ("/putar atas", True),
            "cb:ptz_down": ("/putar bawah", True),
            "cb:ptz_left": ("/putar kiri", True),
            "cb:ptz_right": ("/putar kanan", True),
            "cb:ptz_stop": ("/putar stop", True),
            "cb:ptz_home": ("/home", True),
            "cb:sweep_now": ("/sweep now", False),
            "cb:ptz_patrol": ("/putar patroli", True),
            "cb:events": ("/kejadian", True),
            "cb:events_sus": ("/kejadian bahaya", True),
            "cb:analytics": ("/analitik", True),
            "cb:report": ("/laporan", False),
            "cb:drive": ("/drive", True),
            "cb:sync": ("/sync", True),
            "cb:timelapse": ("/timelapse", False),
            "cb:plates": ("/plat", True),
            "cb:ringkas": ("/ringkas", True),
            "cb:heal": ("/cari", False),
            "cb:ai_test": ("/ai", True),
            "cb:audit": ("/audit", False),
            "cb:link": ("/link", True),
        }
        if data in simple_map:
            cmd_str, p_edit = simple_map[data]
            return self.handle_command(cmd_str, prefer_edit=p_edit, **kw)

        def _panel(txt: str, kb: dict) -> str:
            self.last_command = data
            self.last_command_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if reply_markup_sink is not None:
                reply_markup_sink.append(kb)
            if send_text_fn is not None:
                send_text_fn(txt)
            elif message_id > 0:
                notifier.edit_telegram_text(chat_id, message_id, txt, reply_markup=kb)
            else:
                notifier.send_telegram_text(txt, chat_id=chat_id, reply_markup=kb)
            return txt

        if data == "cb:ptz":
            return _panel("🕹️ Panel PTZ & Posisi Tersimpan (Kamera Diam Sampai Diperintah):", self._ptz_markup())

        if data.startswith("cb:preset_"):
            pid = data.replace("cb:preset_", "", 1)
            res = ptz.goto_named_preset(int(pid) if pid.isdigit() else pid)
            return _panel(f"🎯 {res.get('message') or res.get('error')}", self._ptz_markup())

        if data == "cb:settings":
            pat = ptz.ptz_patrol.status()
            txt = (
                "⚙️ Pengaturan & Keamanan Sistem\n"
                f"• Mode Siaga Penuh: {'🔔 ON' if cfg.INSTANT_ALARM else 'OFF'}\n"
                f"• Mode Privasi: {'🙈 ON' if cfg.PRIVACY_MODE else 'OFF'}\n"
                f"• Patroli Malam ({pat['time_start']}–{pat['time_end']}): {'🟢 ON' if pat['enabled'] else 'OFF'}\n"
                f"• Zona Terlarang ROI: {cfg.DANGER_ROI or 'Belum disetel'}"
            )
            return _panel(txt, self._settings_markup())

        if data == "cb:toggle_alarm":
            return self.handle_command("/alarm off" if cfg.INSTANT_ALARM else "/alarm on", prefer_edit=True, **kw)

        if data == "cb:toggle_privasi":
            return self.handle_command("/privasi off" if cfg.PRIVACY_MODE else "/privasi on", prefer_edit=True, **kw)

        if data == "cb:toggle_patrol":
            return self.handle_command("/patroli off" if cfg.PTZ_PATROL_ENABLED else "/patroli on", prefer_edit=True, **kw)

        if data == "cb:toggle_siren_auto":
            return self.handle_command("/sirine manual" if cfg.SIREN_AUTO_ENABLED else "/sirine auto", prefer_edit=True, **kw)

        if data == "cb:toggle_night_action":
            return self.handle_command("/malam biasa" if cfg.NIGHT_PERSON_ACTION == "siaga" else "/malam siaga", prefer_edit=True, **kw)

        if data == "cb:cleanup":
            res = storage.cleanup_drive_quota(force=True)
            txt = f"🧹 Pembersihan Kuota Drive: -{res.get('deleted', 0)} file ({res.get('freed_mb', 0)} MB)" if res.get("ok") else f"⚠️ {res.get('error', 'Drive belum aktif')}"
            return _panel(txt, self._drive_markup())

        return ""

    def start(self):
        if IS_VERCEL:
            return
        if self._poll_thread and self._poll_thread.is_alive():
            return
        self._stop.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True, name="v11-tg-bot")
        self._poll_thread.start()

    def start_daily_report(self):
        if IS_VERCEL:
            return
        if self._daily_thread and self._daily_thread.is_alive():
            return
        self._daily_thread = threading.Thread(target=self._daily_loop, daemon=True, name="v11-daily-report")
        self._daily_thread.start()

    def stop(self):
        self._stop.set()
        self.running = False

    @staticmethod
    def _offset_path() -> pathlib.Path:
        return cfg.DATA_DIR / "tg_offset.txt"

    def _load_offset(self) -> int:
        try:
            return int(self._offset_path().read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            return 0

    def _save_offset(self, offset: int):
        # Disimpan sebelum perintah dijalankan: /update now mematikan server, dan tanpa ini Telegram
        # akan mengirim ulang perintah yang sama setiap kali server menyala (update berulang tanpa henti).
        try:
            self._offset_path().write_text(str(offset), encoding="utf-8")
        except OSError:
            pass

    @staticmethod
    def _is_stale(msg: dict, max_age: float = 600.0) -> bool:
        """Perintah lama yang menumpuk saat laptop mati tidak dijalankan (mis. /sirine on dari tadi siang)."""
        ts = float(msg.get("edit_date") or msg.get("date") or 0)
        return ts > 0 and time.time() - ts > max_age

    def _poll_loop(self):
        offset = self._load_offset()
        registered_token = ""
        synced_menu_url = ""
        while not self._stop.is_set():
            if not (cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID):
                self.running = False
                self._stop.wait(10.0)
                continue
            if registered_token != cfg.TELEGRAM_TOKEN:
                self._register_commands()
                registered_token = cfg.TELEGRAM_TOKEN
            live_u = self._tg_live_url()
            if live_u and live_u.split("?")[0] != synced_menu_url:
                self._sync_chat_menu_button(live_u)
                synced_menu_url = live_u.split("?")[0]
            self.running = True
            try:
                allowed = urllib.parse.quote(json.dumps(["message", "edited_message", "callback_query"]))
                url = f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/getUpdates?timeout=25&offset={offset}&allowed_updates={allowed}"
                with urllib.request.urlopen(url, timeout=32.0) as r:
                    data = json.loads(r.read().decode("utf-8", "ignore"))
                allowed_cid = str(cfg.TELEGRAM_CHAT_ID).strip()
                updates = data.get("result", [])
                if updates:
                    offset = max(offset, *(int(u["update_id"]) + 1 for u in updates))
                    self._save_offset(offset)
                for upd in updates:
                    cbq = upd.get("callback_query")
                    if cbq:
                        cb_id = str(cbq.get("id") or "")
                        cb_msg = cbq.get("message") or {}
                        cid = str((cb_msg.get("chat") or {}).get("id") or "")
                        mid = int(cb_msg.get("message_id") or 0)
                        cb_data = str(cbq.get("data") or "").strip()

                        def _handle_cb(_cb_id=cb_id, _cid=cid, _mid=mid, _data=cb_data):
                            notifier.answer_callback_query(_cb_id, text="⏳ Memproses...")
                            if _cid == allowed_cid and _data:
                                try:
                                    self.handle_callback(_data, chat_id=_cid, message_id=_mid)
                                except Exception as ex:
                                    self.last_error = str(ex)
                                    notifier.send_telegram_text(
                                        f"⚠️ Gagal menjalankan tombol ({ex}).",
                                        chat_id=_cid,
                                        reply_markup=self._menu_markup(),
                                    )

                        self._dispatch_async(_handle_cb)
                        continue
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    cid = str((msg.get("chat") or {}).get("id") or "")
                    if self._is_stale(msg):
                        continue
                    txt = str(msg.get("text") or "").strip()
                    voice = msg.get("voice") or msg.get("audio") or {}
                    if cid == allowed_cid and voice and voice.get("file_id"):
                        fid = str(voice["file_id"])

                        def _handle_voice(_fid=fid, _cid=cid):
                            notifier.send_telegram_text("🎙️ Meneruskan pesan suara Anda ke speaker CCTV...", chat_id=_cid)
                            raw_b, ext = notifier.download_telegram_file(_fid)
                            res = audio_svc.send_talk_audio_to_camera(raw_b, ext=ext, rtsp_url=cfg.RTSP_URL)
                            icon = "✅" if res.get("ok") else "⚠️"
                            notifier.send_telegram_text(f"{icon} Interkom 2-Arah: {res.get('message')}", chat_id=_cid, reply_markup=self._menu_markup())

                        self._dispatch_async(_handle_voice)
                        continue
                    if cid == allowed_cid and txt:
                        self._dispatch_async(lambda _txt=txt, _cid=cid: self.handle_command(_txt, chat_id=_cid))
            except Exception as e:
                self.last_error = str(e)
                print(f"[v12-tg] poll error: {type(e).__name__}", flush=True)
                self._stop.wait(3.0)

    @staticmethod
    def _report_due(now: datetime.datetime, marker: pathlib.Path) -> bool:
        """Jatuh tempo mulai jam laporan sampai 6 jam sesudahnya, supaya tetap terkirim bila laptop baru menyala."""
        try:
            if marker.read_text(encoding="utf-8").strip() == now.strftime("%Y-%m-%d"):
                return False
        except OSError:
            pass
        hh, mm = (cfg.DAILY_REPORT_TIME or "06:00").split(":")[:2]
        late_min = now.hour * 60 + now.minute - (int(hh) * 60 + int(mm))
        return 0 <= late_min <= 360

    def _daily_loop(self):
        marker = cfg.DATA_DIR / "daily_report_sent.txt"
        while not self._stop.is_set():
            try:
                has_channel = bool((cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID) or cfg.DISCORD_WEBHOOK_URL)
                now = datetime.datetime.now()
                if cfg.DAILY_REPORT_ENABLED and has_channel and self._report_due(now, marker):
                    marker.write_text(now.strftime("%Y-%m-%d"), encoding="utf-8")
                    self.handle_command("/laporan")
            except Exception as e:
                self.last_error = f"Laporan harian: {str(e)[:140]}"
            self._stop.wait(25.0)


tg_bot = TelegramBotService()
