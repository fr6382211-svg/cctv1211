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
import shutil
import threading
import time
import urllib.request
from .. import db
from ..ai import deepseek_pool
from ..settings import BASE_DIR, IS_VERCEL, cfg
from ..video.detector import detector
from ..video.hub import hub
from ..video.recorder import recorder
from ..video.watchdog import watchdog
from . import notifier, ptz, report, storage, timelapse, tunnel

_BOT_COMMANDS = [
    {"command": "foto", "description": "Ambil foto live kamera sekarang"},
    {"command": "link", "description": "Dapatkan link akses CCTV dari luar rumah (4G/5G)"},
    {"command": "status", "description": "Status kamera, perekam, disk & link"},
    {"command": "terakhir", "description": "Kejadian terakhir yang terekam"},
    {"command": "ringkas", "description": "Ringkasan keamanan AI DeepSeek hari ini"},
    {"command": "laporan", "description": "Statistik + ringkasan keamanan hari ini"},
    {"command": "timelapse", "description": "Buat & lihat status video Timelapse hari ini"},
    {"command": "alarm", "description": "Mode Siaga Penuh: /alarm on atau /alarm off"},
    {"command": "privasi", "description": "Mode Privasi (jeda deteksi): /privasi on|off"},
    {"command": "putar", "description": "Putar kamera PTZ: /putar kiri|kanan|atas|bawah|patroli"},
    {"command": "cari", "description": "Cari & pulihkan kamera di Wi-Fi + DeepSeek"},
    {"command": "sync", "description": "Upload & bersihkan lokal ke Google Drive"},
    {"command": "plat", "description": "Daftar plat nomor tersering"},
    {"command": "help", "description": "Bantuan semua perintah bot"},
]


class TelegramBotService:
    def __init__(self):
        self._stop = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._daily_thread: threading.Thread | None = None
        self.running = False
        self.last_command_ts = ""
        self.last_command = ""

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

    def handle_command(
        self,
        cmd_text: str,
        chat_id: str = "",
        *,
        send_text_fn=None,
        send_photo_fn=None,
        grab_photo_fn=None,
    ) -> str:
        """Proses satu perintah Telegram. Mengembalikan string ringkas (untuk log & unit test)."""
        send_txt = send_text_fn or (lambda txt: notifier.send_telegram_text(txt, chat_id=chat_id))
        send_pic = send_photo_fn or (lambda img, cap: notifier.send_telegram_photo(img, cap, chat_id=chat_id))
        grab_pic = grab_photo_fn or self._grab_live_jpg

        parts = (cmd_text or "").strip().split()
        cmd = parts[0].lower().split("@")[0] if parts else ""
        arg = parts[1].lower() if len(parts) > 1 else ""
        self.last_command = cmd_text.strip()[:80]
        self.last_command_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if cmd in ("/start", "/help", "/bantuan", "menu"):
            reply = (
                "🤖 Bot CCTV Satpam v12 Aktif!\n\n"
                "Perintah siap pakai:\n"
                "/foto — Ambil foto live kamera saat ini\n"
                "/link — Dapatkan link akses CCTV dari luar rumah (4G/5G)\n"
                "/status — Cek FPS, perekam, disk, DeepSeek & link tunnel\n"
                "/terakhir — Lihat kejadian AI terakhir\n"
                "/ringkas atau /laporan — Ringkasan keamanan & PDF hari ini\n"
                "/timelapse — Buat video Timelapse 24 jam hari ini\n"
                "/alarm on / off — Mode Siaga Penuh\n"
                "/privasi on / off — Mode Privasi (jeda deteksi)\n"
                "/putar kiri|kanan|atas|bawah|patroli — Geser PTZ\n"
                "/cari — Cari & pulihkan kamera di Wi-Fi\n"
                "/sync — Sync & hapus lokal ke Google Drive\n"
                "/plat — Top 10 plat nomor terbaca"
            )
            send_txt(reply)
            return reply

        if cmd in ("/foto", "/live", "/cek"):
            jpg = grab_pic()
            if jpg:
                cap = (
                    f"📸 Live CCTV ({datetime.datetime.now().strftime('%d-%m-%Y %H:%M:%S')})\n"
                    f"• Stream: {'🟢 Aktif' if detector.is_stream_online() else '🟡 Standby'} ({detector.fps} FPS)\n"
                    f"• Perekam: {'🟢 Merekam' if recorder.running else '⏸️ Menunggu'}"
                )
                send_pic(jpg, cap)
                return cap
            msg = "⚠️ Kamera belum mengirim gambar saat ini. Ketik /cari untuk memindai kamera di Wi-Fi."
            send_txt(msg)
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
            send_txt(msg)
            return msg

        if cmd == "/status":
            du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
            ai_m = deepseek_pool.get_status()["metrics"]
            tun_url = tunnel.tunnel.get_url()
            msg = (
                f"📊 Status CCTV Satpam v11\n"
                f"• Kamera EZVIZ: {'🟢 Online' if detector.is_stream_online() else '🔴 Offline'} ({detector.fps} FPS)\n"
                f"• go2rtc Hub: {'🟢 Aktif (1 Koneksi)' if hub.is_api_up(0.5) else '🔴 Mati'}\n"
                f"• Perekam 24 Jam: {'🟢 Merekam' if recorder.running else '🔴 Berhenti'}\n"
                f"• Mode Siaga Penuh: {'🔔 ON' if cfg.INSTANT_ALARM else 'OFF'}\n"
                f"• Disk Bebas: {round(du.free / (1024**3), 1)} / {round(du.total / (1024**3), 1)} GB\n"
                f"• DeepSeek AI: {ai_m['calls_ok']} OK · {ai_m['last_model'] or cfg.DEEPSEEK_MODEL}"
            )
            if tun_url:
                msg += f"\n• Akses Luar (Direct): {tun_url}"
            lan = cfg.lan_ips()
            if lan:
                msg += f"\n• Akses Wi-Fi Rumah: http://{lan[0]}:{cfg.V10_PORT}"
            send_txt(msg)
            return msg

        if cmd == "/terakhir":
            evs = db.list_events(limit=1)
            if not evs:
                msg = "Belum ada kejadian yang tercatat di v11."
                send_txt(msg)
                return msg
            it = evs[0]
            reasons = ", ".join(it.get("reasons") or [])
            cap = (
                f"{'🚨 MENCURIGAKAN' if it['suspicious'] else '📌 ' + it['label']}\n"
                f"Waktu: {it['ts']}\n"
                f"{('Alasan: ' + reasons + '\n') if reasons else ''}"
                f"{('Plat: ' + it['plate_number'] + '\n') if it.get('plate_number') else ''}"
                f"AI: {it.get('ai_summary') or '-'}"
            ).strip()
            p = cfg.DATA_DIR / it["photo_path"] if it.get("photo_path") else None
            if p and p.is_file():
                send_pic(p.read_bytes(), cap)
            else:
                send_txt(cap)
            return cap

        if cmd in ("/ringkas", "/summary"):
            evs = db.list_events(limit=15)
            ctx = {"total_recent": len(evs), "events": evs[:10], "camera_online": detector.is_stream_online()}
            ok, ans, mod = deepseek_pool.chat([
                {"role": "system", "content": "Ringkas kondisi keamanan rumah hari ini dalam 4-6 baris singkat bahasa Indonesia berdasarkan data nyata."},
                {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)},
            ], max_tokens=450)
            msg = f"🛡️ Ringkasan DeepSeek ({mod}):\n\n{ans}" if ok else f"🛡️ Ringkasan Lokal: tercatat {len(evs)} kejadian terakhir."
            send_txt(msg)
            return msg

        if cmd == "/alarm":
            if arg in ("on", "1", "aktif", "nyala"):
                cfg.update_env({"INSTANT_ALARM": "1"})
                db.record_audit("telegram", "admin", "alarm_on", "Mode Siaga Penuh diaktifkan via Telegram")
                msg = "🔔 Mode Siaga Penuh AKTIF! Setiap orang yang terdeteksi langsung ditandai MENCURIGAKAN."
            elif arg in ("off", "0", "mati"):
                cfg.update_env({"INSTANT_ALARM": "0"})
                db.record_audit("telegram", "admin", "alarm_off", "Mode Siaga Penuh dimatikan via Telegram")
                msg = "✅ Mode Siaga Penuh dimatikan (kembali ke jadwal normal)."
            else:
                msg = f"Mode Siaga Penuh saat ini: {'ON' if cfg.INSTANT_ALARM else 'OFF'}. Gunakan `/alarm on` atau `/alarm off`."
            send_txt(msg)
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
            elif arg in ("patroli", "tes", ""):
                res = ptz.ptz_patrol.run_cycle_once()
            else:
                res = {"ok": False, "message": "Gunakan `/putar kiri|kanan|atas|bawah|patroli`."}
            db.record_audit("telegram", "admin", "ptz_move", f"arg={arg or 'patroli'}: {res.get('message')}")
            msg = f"🎥 PTZ: {res.get('message', '-')}"
            send_txt(msg)
            return msg

        if cmd == "/cari":
            send_txt("🔍 Memindai Wi-Fi rumah & berkonsultasi dengan DeepSeek AI untuk mencari kamera...")
            res = watchdog.hunt_and_recover(reason="telegram")
            msg = f"🔍 Hasil: {res.get('message') or res.get('diagnosis') or 'Selesai'}"
            send_txt(msg)
            return msg

        if cmd == "/sync":
            res = storage.sync_local_to_drive()
            msg = (
                f"☁️ Google Drive Sync: +{res.get('uploaded', 0)} upload, -{res.get('deleted', 0)} file lokal dihapus ({res.get('freed_mb', 0)} MB bebas)."
                if res.get("ok") else f"⚠️ Sync gagal: {res.get('error', 'Google Drive belum aktif')}"
            )
            send_txt(msg)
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
            send_txt(msg)
            return msg

        if cmd == "/timelapse":
            send_txt("🎞️ Memproses Timelapse hari ini...")
            res = timelapse.timelapse.build_timelapse()
            msg = f"🎞️ Timelapse: {res.get('message', '-')}"
            send_txt(msg)
            return msg

        if cmd == "/laporan":
            d = report.build_report_data()
            msg = (
                f"📋 Laporan Keamanan ({d['day']})\n"
                f"• Total kejadian: {d['total_events']} (Mencurigakan: {d['suspicious_events']})\n"
                f"• Kamera: {'Online' if d['camera_online'] else 'Offline'} | Perekam: {'Aktif' if d['recorder_running'] else 'Standby'}\n\n"
                f"Ringkasan ({d['ai_provider']}):\n{d['ai_summary']}"
            )
            send_txt(msg)
            return msg

        if cmd == "/plat":
            rows = db.list_plates(limit=10)
            if not rows:
                msg = "Belum ada plat nomor yang terbaca oleh OCR lokal."
            else:
                lines = [f"{i}. {r['plate']} ({r['vehicle_type']}) — {r['seen_count']}x · {r['last_seen']}" for i, r in enumerate(rows, 1)]
                msg = "🚗 Top Plat Nomor Terbanyak:\n" + "\n".join(lines)
            send_txt(msg)
            return msg

        if cmd.startswith("/"):
            msg = "Perintah belum dikenal. Ketik /help untuk melihat semua perintah."
            send_txt(msg)
            return msg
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

    def _poll_loop(self):
        offset = 0
        registered_token = ""
        while not self._stop.is_set():
            if not (cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID):
                self.running = False
                self._stop.wait(10.0)
                continue
            if registered_token != cfg.TELEGRAM_TOKEN:
                self._register_commands()
                registered_token = cfg.TELEGRAM_TOKEN
            self.running = True
            try:
                url = f"https://api.telegram.org/bot{cfg.TELEGRAM_TOKEN}/getUpdates?timeout=25&offset={offset}"
                with urllib.request.urlopen(url, timeout=32.0) as r:
                    data = json.loads(r.read().decode("utf-8", "ignore"))
                for upd in data.get("result", []):
                    offset = max(offset, int(upd["update_id"]) + 1)
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    cid = str((msg.get("chat") or {}).get("id") or "")
                    txt = str(msg.get("text") or "").strip()
                    if cid == str(cfg.TELEGRAM_CHAT_ID).strip() and txt:
                        self.handle_command(txt, chat_id=cid)
            except Exception:
                self._stop.wait(4.0)

    def _daily_loop(self):
        last_sent_day = ""
        while not self._stop.is_set():
            try:
                if cfg.DAILY_REPORT_ENABLED and cfg.TELEGRAM_TOKEN and cfg.TELEGRAM_CHAT_ID:
                    now = datetime.datetime.now()
                    today = now.strftime("%Y-%m-%d")
                    if now.strftime("%H:%M") == cfg.DAILY_REPORT_TIME and last_sent_day != today:
                        last_sent_day = today
                        self.handle_command("/ringkas")
            except Exception:
                pass
            self._stop.wait(25.0)


tg_bot = TelegramBotService()
