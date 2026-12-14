"""Bot Telegram interaktif 2 arah: balas perintah /foto, /live, /status, /terakhir, /alarm dari pemilik."""
import json
import shutil
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
import cv2
import config as C
import supa


def send_text(text: str):
    if not (C.TG_TOKEN and C.TG_CHAT):
        return
    try:
        body = json.dumps({"chat_id": C.TG_CHAT, "text": text}).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{C.TG_TOKEN}/sendMessage",
            data=body, headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print("[tg-bot] kirim pesan gagal:", e, flush=True)


def send_photo_bytes(jpg_bytes: bytes, caption: str):
    if not (C.TG_TOKEN and C.TG_CHAT and jpg_bytes):
        return
    try:
        b = uuid.uuid4().hex
        fld = lambda n, v: f'--{b}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n{v}\r\n'.encode()
        body = fld("chat_id", C.TG_CHAT) + fld("caption", caption)
        body += (f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="live.jpg"\r\n'
                 f'Content-Type: image/jpeg\r\n\r\n').encode() + jpg_bytes + f"\r\n--{b}--\r\n".encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{C.TG_TOKEN}/sendPhoto",
            data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"},
        )
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        print("[tg-bot] kirim foto gagal:", e, flush=True)


def _handle_command(cmd_text: str, get_frame_fn):
    parts = cmd_text.strip().split()
    cmd = parts[0].lower().split("@")[0] if parts else ""
    arg = parts[1].lower() if len(parts) > 1 else ""

    if cmd in ("/start", "/bantuan", "/help"):
        send_text(
            "🤖 Bot CCTV Satpam Aktif!\n\n"
            "Perintah:\n"
            "/foto atau /live - Ambil foto kamera saat ini\n"
            "/analisis - Analisis AI langsung kondisi kamera sekarang\n"
            "/ringkas - Ringkasan keamanan rumah hari ini dari AI\n"
            "/status - Cek status kamera, perekam, disk, & link akses\n"
            "/terakhir - Lihat kejadian AI terakhir\n"
            "/alarm on / off - Nyalakan / matikan Mode Siaga Penuh"
        )
        return

    if cmd in ("/analisis", "/cek"):
        import ai_client
        frame = get_frame_fn()
        jpg_b = b""
        if frame is not None:
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if ok:
                jpg_b = jpg.tobytes()
        elif (C.DATA / "live.jpg").is_file():
            jpg_b = (C.DATA / "live.jpg").read_bytes()
        if not jpg_b:
            send_text("⚠️ Kamera belum mengirim gambar saat ini.")
            return
        res = ai_client.analyze_event_photo(jpg_b, "Permintaan analisis langsung via Telegram")
        if not res:
            send_text("⚠️ Analisis AI gagal atau belum dikonfigurasi.")
            return
        cap = (
            f"🤖 Analisis AI ({res.get('provider', 'AI')})\n"
            f"• Risiko: {str(res.get('risk_level', 'normal')).upper()}\n"
            f"• Ringkasan: {res.get('summary', '-')}\n"
        )
        if res.get("clothing_desc") and res["clothing_desc"] != "-":
            cap += f"• Pakaian: {res['clothing_desc']}\n"
        if res.get("vehicle_desc") and res["vehicle_desc"] != "-":
            cap += f"• Kendaraan: {res['vehicle_desc']}\n"
        send_photo_bytes(jpg_b, cap.strip())
        return

    if cmd in ("/ringkas", "/summary"):
        import ai_client
        ev = supa.query_events(limit=25)
        an = supa.compute_analytics(days=7)
        ctx = {"recent_events": ev.get("items", [])[:15], "analytics_7d": an}
        ans = ai_client.ask_security_assistant("Ringkas keamanan rumah hari ini & tren 7 hari terakhir dengan singkat dan jelas.", ctx)
        send_text(f"🛡️ Ringkasan AI Satpam:\n\n{ans.get('answer', 'Tidak ada data.')}")
        return

    if cmd in ("/foto", "/live"):
        frame = get_frame_fn()
        jpg_b = b""
        if frame is not None:
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                jpg_b = jpg.tobytes()
        elif (C.DATA / "live.jpg").is_file():
            jpg_b = (C.DATA / "live.jpg").read_bytes()
        if jpg_b:
            send_photo_bytes(jpg_b, f"📸 Live CCTV ({datetime.now().strftime('%d-%m-%Y %H:%M:%S')})")
        else:
            send_text("⚠️ Kamera belum mengirim gambar saat ini.")
        return

    if cmd == "/status":
        du = shutil.disk_usage(C.DATA)
        rec_ok = False
        try:
            rs = json.loads((C.DATA / "rec_status.json").read_text())
            rec_ok = (time.time() - rs.get("ts", 0) < 25) and bool(rs.get("recording"))
        except Exception:
            pass
        tun = ""
        try:
            if (C.DATA / "tunnel_url.txt").is_file():
                tun = (C.DATA / "tunnel_url.txt").read_text().strip()
        except Exception:
            pass
        ts_ip = C.tailscale_ip()
        msg = (
            f"📊 Status CCTV Satpam\n"
            f"• Perekam 24 Jam: {'🟢 Aktif' if rec_ok else '🔴 Berhenti'}\n"
            f"• Mode Siaga Penuh: {'🔔 ON' if C.INSTANT_ALARM else 'OFF (Jadwal Normal)'}\n"
            f"• Disk Kosong: {round(du.free / 1e9, 1)} GB / {round(du.total / 1e9, 1)} GB\n"
        )
        if ts_ip:
            msg += f"• Tailscale: http://{ts_ip}:{C.WEB_PORT}\n"
        if tun:
            msg += f"• Tunnel Cloud: {tun}\n"
        send_text(msg)
        return

    if cmd == "/terakhir":
        ev = supa.query_events(limit=1)
        if not ev["items"]:
            send_text("Belum ada kejadian yang tercatat.")
            return
        it = ev["items"][0]
        cap = (
            f"{'⚠️ MENCURIGAKAN' if it['suspicious'] else '📌 ' + it['label']}\n"
            f"Waktu: {it['detected_at']}\n"
        )
        if it["colors"]:
            cap += f"Ciri: {', '.join(it['colors'])}\n"
        if it["reasons"]:
            cap += f"Alasan: {', '.join(it['reasons'])}\n"
        if it["ai_summary"]:
            cap += f"AI: {it['ai_summary']}"
        p = C.DATA / "foto" / it["local_photo"] if it["local_photo"] else None
        if p and p.is_file():
            send_photo_bytes(p.read_bytes(), cap)
        else:
            send_text(cap)
        return

    if cmd == "/alarm":
        if arg in ("on", "1", "aktif"):
            C.update_env({"INSTANT_ALARM": "1"})
            send_text("🔔 Mode Siaga Penuh AKTIF! Setiap orang yang terdeteksi langsung ditandai MENCURIGAKAN.")
        elif arg in ("off", "0", "mati"):
            C.update_env({"INSTANT_ALARM": "0"})
            send_text("✅ Mode Siaga Penuh dimatikan (kembali ke aturan jam rawan & zona normal).")
        else:
            send_text("Gunakan `/alarm on` atau `/alarm off`.")


def poll_forever(get_frame_fn):
    offset = 0
    while True:
        if not (C.TG_TOKEN and C.TG_CHAT):
            time.sleep(15)
            continue
        try:
            url = f"https://api.telegram.org/bot{C.TG_TOKEN}/getUpdates?timeout=25&offset={offset}"
            with urllib.request.urlopen(url, timeout=32) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            for upd in data.get("result", []):
                offset = max(offset, int(upd["update_id"]) + 1)
                msg = upd.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = (msg.get("text") or "").strip()
                if chat_id == str(C.TG_CHAT).strip() and text.startswith("/"):
                    _handle_command(text, get_frame_fn)
        except Exception:
            time.sleep(8)
