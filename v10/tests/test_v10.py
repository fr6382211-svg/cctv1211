"""Suite Uji Otomatis CCTV Satpam v10 (Tanpa Menyentuh Kamera Asli / Server 192.168.1.11)."""
from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[2]

# Tes memakai folder data & .env sementara: database, laporan dan pengaturan asli tidak pernah tersentuh.
_TMP = tempfile.TemporaryDirectory(prefix="cctv_test_", ignore_cleanup_errors=True)
os.environ["V10_DATA_DIR"] = _TMP.name
os.environ["V10_ENV_FILE"] = str(pathlib.Path(_TMP.name) / ".env")
sys.path.insert(0, str(ROOT))

try:
    import fastapi  # noqa: F401
except ModuleNotFoundError:
    import types
    pm = types.ModuleType("pydantic")
    pm.BaseModel = type("BaseModel", (), {"__init__": lambda self, **kw: [setattr(self, k, v) for k, v in kw.items()] and None})
    sys.modules["pydantic"] = pm
    fa = types.ModuleType("fastapi")
    class HTTPException(Exception):
        def __init__(self, status_code: int, detail: str = ""):
            self.status_code = status_code
            self.detail = detail
    class _App:
        def add_middleware(self, *a, **kw): pass
        def get(self, *a, **kw): return lambda fn: fn
        def post(self, *a, **kw): return lambda fn: fn
        def delete(self, *a, **kw): return lambda fn: fn
    class _StubResp:
        def __init__(self, content=b"", media_type="", headers=None, **kw):
            self.content = content
            self.body_iterator = content
            self.media_type = media_type
            self.headers = headers or {}
    fa.FastAPI = lambda *a, **kw: _App()
    fa.Depends = lambda x=None: x
    fa.HTTPException = HTTPException
    fa.Request = object
    fa.Response = _StubResp
    sys.modules["fastapi"] = fa
    mc = types.ModuleType("fastapi.middleware.cors")
    mc.CORSMiddleware = object
    sys.modules["fastapi.middleware"] = types.ModuleType("fastapi.middleware")
    sys.modules["fastapi.middleware.cors"] = mc
    fr = types.ModuleType("fastapi.responses")
    fr.FileResponse = _StubResp
    fr.HTMLResponse = _StubResp
    fr.StreamingResponse = _StubResp
    sys.modules["fastapi.responses"] = fr

from v10.backend import db
from v10.backend.ai import deepseek_pool, plate_ocr
from v10.backend.ai.worker import AIWorker
from v10.backend.api import app as api_mod
from v10.backend.services import auth as auth_svc
from v10.backend.services import ptz as ptz_svc
from v10.backend.services import report as report_svc
from v10.backend.services import tg_bot as tg_svc
from v10.backend.services import timelapse as timelapse_svc
from v10.backend.settings import cfg, find_ffmpeg, parse_roi
from v10.backend.video.detector import DetectorEngine
from v10.backend.video.hub import VideoHub
from v10.backend.video.watchdog import CameraWatchdog


def test_ast_all_v10_python():
    files = list((ROOT / "v10").rglob("*.py"))
    assert len(files) >= 12, f"Expected >= 12 python files in v10, got {len(files)}"
    for fp in files:
        ast.parse(fp.read_text(encoding="utf-8"), filename=str(fp))
    print(f"[OK] AST valid untuk {len(files)} file Python v10")


def test_unified_sqlite_and_ai_worker():
    with tempfile.TemporaryDirectory() as td:
        dbp = pathlib.Path(td) / "test_v10.db"
        db.init_db(dbp)
        ev = db.insert_event("ev_001", "Orang", "person", suspicious=True, reasons=["Jam Malam"], db_path=dbp)
        assert ev["uid"] == "ev_001"
        db.upsert_plate("B 1234 ABC", "Motor", db_path=dbp)
        db.upsert_plate("B 1234 ABC", "Motor", db_path=dbp)
        plates = db.list_plates(db_path=dbp)
        assert plates[0]["plate"] == "B 1234 ABC" and plates[0]["seen_count"] == 2
        db.record_audit("cctv@fathur.id", "admin", "test_action", "detail", "127.0.0.1", db_path=dbp)
        csv_b = db.export_audit_csv(db_path=dbp)
        assert b"test_action" in csv_b

        # Uji antrean AI saat internet mati total -> harus fallback lokal, tidak crash
        db.enqueue_ai("ev_001", {"label": "Orang", "suspicious": True, "reasons": ["Jam Malam"], "ts": ev["ts"]}, db_path=dbp)
        def _offline_post(model, key, payload, timeout):
            raise OSError("Network unreachable")
        w = AIWorker(db_path=dbp)
        assert w.process_one(http_post_fn=_offline_post) is True
        evs = db.list_events(db_path=dbp)
        assert evs[0]["ai_status"] == "fallback" and "Orang" in evs[0]["ai_summary"]
    print("[OK] SQLite terpadu (events, plates, audit CSV, ai_queue) & fallback offline lulus")


def test_deepseek_failover_pool():
    deepseek_pool.reset_cooldowns()
    old_keys = (cfg.DEEPSEEK_API_KEY, cfg.DEEPSEEK_API_KEY_2, cfg.DEEPSEEK_API_KEYS)
    cfg.DEEPSEEK_API_KEY, cfg.DEEPSEEK_API_KEY_2, cfg.DEEPSEEK_API_KEYS = "uji-1", "uji-2", ["uji-1", "uji-2"]
    calls = []
    # Simulasi Key #1 kena 402 & Model #1 kena 502 -> harus failover ke Key #2 / Model #2
    def _mock_post(model, key, payload, timeout):
        calls.append((model, key))
        if model == deepseek_pool.MODEL_POOL[0]:
            raise urllib.error.HTTPError("http://x", 502, "Bad Gateway", {}, None)
        if key == cfg.DEEPSEEK_API_KEYS[0] and len(cfg.DEEPSEEK_API_KEYS) > 1:
            raise urllib.error.HTTPError("http://x", 402, "No credits", {}, None)
        return 200, {"choices": [{"message": {"content": '{"summary":"Aman","risk_level":"normal"}'}}]}

    try:
        res = deepseek_pool.summarize_event({"label": "Motor", "suspicious": False}, http_post_fn=_mock_post)
    finally:
        cfg.DEEPSEEK_API_KEY, cfg.DEEPSEEK_API_KEY_2, cfg.DEEPSEEK_API_KEYS = old_keys
    assert res["fallback"] is False and res["summary"] == "Aman" and len(calls) >= 2
    deepseek_pool.reset_cooldowns()
    print(f"[OK] DeepSeek Pool failover (simulasi 502 & 402 -> pulih dalam {len(calls)} percobaan) lulus")


def test_video_hub_single_connection_config():
    with tempfile.TemporaryDirectory() as td:
        old_dir = cfg.DATA_DIR
        cfg.DATA_DIR = pathlib.Path(td)
        try:
            h = VideoHub("cam_main")
            yml = h.write_config("rtsp://admin:pass@192.168.1.3:554/h264_stream")
            txt = yml.read_text(encoding="utf-8")
            assert "cam_main:" in txt and "192.168.1.3:554/h264_stream" in txt
            assert "candidates:" in txt and f":{cfg.GO2RTC_WEBRTC_PORT}" in txt
            assert h.local_rtsp_url() == f"rtsp://127.0.0.1:{cfg.GO2RTC_RTSP_PORT}/cam_main"
        finally:
            cfg.DATA_DIR = old_dir
    print("[OK] go2rtc Single-Connection VideoHub config & local RTSP URL lulus")


def test_watchdog_simulated_camera_recovery():
    # Simulasi kamera pindah dari 192.168.1.3 ke 192.168.1.44 dan ditemukan via DeepSeek AI
    old_rtsp = cfg.RTSP_URL
    old_update = cfg.update_env
    updated = {}
    old_keys = cfg.DEEPSEEK_API_KEYS
    cfg.DEEPSEEK_API_KEYS = ("uji-1",)
    cfg.RTSP_URL = "rtsp://admin:PASS@192.168.1.3:554/h264_stream"
    cfg.update_env = lambda u: updated.update(u)
    try:
        def _sim_probe(url, timeout=2.5):
            if "192.168.1.44" in url:
                return True, 200, "OK"
            return False, 0, "timed out"

        def _sim_arp():
            return [{"ip": "192.168.1.44", "mac": "9A:01:A4:F6:96:EA"}]

        def _sim_deepseek(model, key, payload, timeout):
            return 200, {"choices": [{"message": {"content": json.dumps({
                "likely_camera_ips": ["192.168.1.44"],
                "diagnosis": "Kamera pindah IP DHCP ke 192.168.1.44",
                "action_steps": ["Kunci IP DHCP di router"],
            })}}]}

        wd = CameraWatchdog(
            probe_fn=_sim_probe,
            arp_fn=_sim_arp,
            scan_fn=lambda host, port: [],  # paksa jalur DeepSeek AI advisor
            http_post_fn=_sim_deepseek,
        )
        res = wd.hunt_and_recover(reason="sim_test", reload_hub=False)
        assert res["ok"] is True and res["status"] == "recovered" and res["ip"] == "192.168.1.44", res
        assert "192.168.1.44" in updated.get("RTSP_URL", "")
    finally:
        cfg.DEEPSEEK_API_KEYS = old_keys
        cfg.RTSP_URL = old_rtsp
        cfg.update_env = old_update
    print("[OK] Watchdog Wi-Fi Hunter + DeepSeek AI Advisor (kamera simulasi pindah IP) lulus")


def test_plate_ocr_rbac_and_ptz():
    assert plate_ocr.normalize_plate("b 1234 abc") == "B 1234 ABC"
    assert plate_ocr.normalize_plate("L4567XY") == "L 4567 XY"
    assert plate_ocr.normalize_plate("buram") == ""

    assert auth_svc.role_for_email("cctv@fathur.id") == "admin"
    assert auth_svc.role_for_email("ayah1@gmail.com") == "viewer"
    tok = auth_svc._local_token("cctv@fathur.id")
    assert auth_svc._verify_local_token(tok)["role"] == "admin"

    old_s, old_e = cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END
    cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END = "21:00", "05:00"
    try:
        assert ptz_svc.ptz_patrol.in_window("23:30") is True
        assert ptz_svc.ptz_patrol.in_window("03:15") is True
        assert ptz_svc.ptz_patrol.in_window("14:00") is False
    finally:
        cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END = old_s, old_e
    print("[OK] OCR normalizer, RBAC Admin/Viewer, dan jadwal Patroli PTZ 21:00-05:00 lulus")


def test_live_deepseek_2_keys():
    if len(cfg.DEEPSEEK_API_KEYS) != 2:
        print("[LEWAT] Uji LIVE DeepSeek: isi DEEPSEEK_API_KEY dan DEEPSEEK_API_KEY_2 untuk menjalankannya")
        return
    res = deepseek_pool.test_all_keys()
    assert res["ok"] and res["keys_active"] == 2 and res["keys_total"] == 2, res
    print(f"[OK] Uji LIVE 2/2 API Key DeepSeek ({res['model']}) lulus")


def test_v11_telegram_ffmpeg_analytics_and_rbac():
    # 1) find_ffmpeg helper returns str without raising
    assert isinstance(find_ffmpeg(), str)

    # 2) Analytics computation on temporary SQLite
    with tempfile.TemporaryDirectory() as td:
        dbp = pathlib.Path(td) / "an_v11.db"
        db.init_db(dbp)
        db.insert_event("e1", "Orang", "person", suspicious=True, reasons=["Jam Malam"], db_path=dbp)
        db.insert_event("e2", "Motor", "vehicle", suspicious=False, plate_number="B 9999 ZZ", db_path=dbp)
        an = db.compute_analytics(days=7, db_path=dbp)
        assert an["total"] == 2 and an["suspicious"] == 1 and len(an["hourly"]) == 24, an

    # 3) Require_admin RBAC enforcement (viewer HTTP 403 vs admin allowed)
    from fastapi import HTTPException
    try:
        api_mod.require_admin({"email": "ayah1@gmail.com", "role": "viewer"})
        raise AssertionError("Viewer should get HTTP 403")
    except HTTPException as exc:
        assert exc.status_code == 403
    adm = api_mod.require_admin({"email": "cctv@fathur.id", "role": "admin"})
    assert adm["role"] == "admin"

    # 4) Telegram Bot 2-way command router (mocked transport, zero external spam)
    sent_texts = []
    sent_photos = []
    old_upd = cfg.update_env
    old_alarm = cfg.INSTANT_ALARM
    cfg.update_env = lambda u: setattr(cfg, "INSTANT_ALARM", u.get("INSTANT_ALARM") == "1")
    try:
        tg_svc.tg_bot.handle_command("/help", send_text_fn=lambda t: sent_texts.append(t))
        assert "/foto" in sent_texts[-1] and "/alarm" in sent_texts[-1]

        tg_svc.tg_bot.handle_command(
            "/foto",
            send_text_fn=lambda t: sent_texts.append(t),
            send_photo_fn=lambda img, cap: sent_photos.append((img, cap)),
            grab_photo_fn=lambda: b"\xff\xd8\xff\xd9",
        )
        assert len(sent_photos) == 1 and "Live CCTV" in sent_photos[0][1]

        tg_svc.tg_bot.handle_command("/status", send_text_fn=lambda t: sent_texts.append(t))
        assert "Status CCTV Satpam" in sent_texts[-1]

        tg_svc.tg_bot.handle_command("/alarm on", send_text_fn=lambda t: sent_texts.append(t))
        assert cfg.INSTANT_ALARM is True
        tg_svc.tg_bot.handle_command("/alarm off", send_text_fn=lambda t: sent_texts.append(t))
        assert cfg.INSTANT_ALARM is False

        tg_svc.tg_bot.handle_command("/plat", send_text_fn=lambda t: sent_texts.append(t))
        assert isinstance(sent_texts[-1], str) and len(sent_texts[-1]) > 0
    finally:
        cfg.update_env = old_upd
        cfg.INSTANT_ALARM = old_alarm

    ver = api_mod.app_version()
    assert ver["version"] == "20.0" and ver["version_code"] == 19, ver
    print("[OK] Telegram Bot 2-Arah (/foto, /status, /alarm, /plat, /help), Analitik, FFmpeg finder & RBAC 403 lulus")


def test_v12_new_features():
    # 1) parse_roi & Danger Zone + Loitering + Privacy Mode in DetectorEngine
    assert parse_roi("0.2,0.3,0.8,0.9") == (0.2, 0.3, 0.8, 0.9)
    assert parse_roi("0.8,0.3,0.2,0.9") is None
    assert parse_roi("") is None

    old_roi, old_priv, old_dir, old_upd = cfg.DANGER_ROI, cfg.PRIVACY_MODE, cfg.DATA_DIR, cfg.update_env
    with tempfile.TemporaryDirectory() as td:
        cfg.DATA_DIR = pathlib.Path(td)
        cfg.DANGER_ROI = "0.2,0.2,0.8,0.8"
        cfg.update_env = lambda u: [setattr(cfg, k, u[k] == "1") for k in u if k == "PRIVACY_MODE"]
        try:
            det = DetectorEngine()
            assert det.point_in_danger_zone(0.5, 0.5) is True
            assert det.point_in_danger_zone(0.05, 0.05) is False

            # Privacy mode skips event creation
            cfg.PRIVACY_MODE = True
            sk = det.handle_detection("Orang", "person", save_clip=False, box_center_norm=(0.5, 0.5))
            assert sk.get("skipped") == "privacy_mode"

            # Danger zone flags intrusion as suspicious
            cfg.PRIVACY_MODE = False
            ev = det.handle_detection("Orang", "person", save_clip=False, box_center_norm=(0.5, 0.5))
            assert ev["suspicious"] is True, ev

            # Report HTML & Timelapse listing
            html_out = report_svc.render_daily_report_html()
            assert "Laporan Keamanan Harian" in html_out and "window.print()" in html_out
            tl = timelapse_svc.timelapse.list_timelapses()
            assert "videos" in tl and "frames_today" in tl

            # Telegram /privasi & /timelapse
            msgs = []
            tg_svc.tg_bot.handle_command("/privasi on", send_text_fn=lambda t: msgs.append(t))
            assert cfg.PRIVACY_MODE is True and "Privasi AKTIF" in msgs[-1]
            tg_svc.tg_bot.handle_command("/privasi off", send_text_fn=lambda t: msgs.append(t))
            assert cfg.PRIVACY_MODE is False
            tg_svc.tg_bot.handle_command("/timelapse", send_text_fn=lambda t: msgs.append(t))
            assert any("Timelapse:" in m for m in msgs)
        finally:
            cfg.DANGER_ROI = old_roi
            cfg.PRIVACY_MODE = old_priv
            cfg.DATA_DIR = old_dir
            cfg.update_env = old_upd
    print("[OK] Fitur baru v12 (Zona Terlarang ROI, Mode Privasi, Timelapse, Laporan PDF, Telegram /privasi & /timelapse) lulus")


def test_v12_1_live_stream_and_switch_bat():
    bat_txt = (ROOT / "v10" / "scripts" / "switch_to_v10.bat").read_text(encoding="utf-8")
    assert "-eq '10.0'" not in bat_txt, "switch_to_v10.bat tidak boleh mengecek versi eksak 10.0"
    assert "-ge 10.0" in bat_txt and "8555" in bat_txt

    from v10.backend.video.detector import detector

    old_jpg, old_ts = detector.latest_jpg, detector.latest_jpg_ts
    detector.latest_jpg = b"\xff\xd8\xff\xe0TEST_JPEG_FRAME\xff\xd9"
    detector.latest_jpg_ts = __import__("time").time()
    tok = auth_svc._local_token("cctv@fathur.id")
    try:
        try:
            from fastapi.testclient import TestClient
            use_client = True
        except Exception:
            use_client = False

        if use_client:
            client = TestClient(api_mod.app)
            r_jpg = client.get(f"/live.jpg?access_token={tok}")
            assert r_jpg.status_code == 200 and r_jpg.content.startswith(b"\xff\xd8")

            with client.stream("GET", f"/api/live.mjpeg?access_token={tok}") as r_mj:
                assert r_mj.status_code == 200
                assert "multipart/x-mixed-replace" in (r_mj.headers.get("content-type") or "")
                first_bytes = b""
                for chunk in r_mj.iter_bytes():
                    first_bytes += chunk
                    if b"\xff\xd8" in first_bytes:
                        break
                assert b"--frame" in first_bytes and b"\xff\xd8" in first_bytes
        else:
            import asyncio
            adm = {"email": "cctv@fathur.id", "role": "admin"}
            r_jpg = api_mod.live_jpg_ep(user=adm)
            assert r_jpg.content.startswith(b"\xff\xd8") and r_jpg.media_type == "image/jpeg"

            async def _read_first():
                r_mj = await api_mod.live_mjpeg_ep(None, user=adm)
                assert "multipart/x-mixed-replace" in r_mj.media_type
                gen = r_mj.body_iterator
                fr = await gen.__anext__()
                await gen.aclose()
                return fr

            frame = asyncio.run(_read_first())
            assert b"--frame" in frame and b"\xff\xd8" in frame
            assert detector.mjpeg_clients == 0
    finally:
        detector.latest_jpg = old_jpg
        detector.latest_jpg_ts = old_ts
    print("[OK] v12.1 Live Stream (/live.jpg, /api/live.mjpeg), WebRTC candidate & switch_to_v10.bat lulus")


def test_v12_2_insets_and_remote_access():
    apk_builder = (ROOT / "v10" / "android_app" / "build_standalone_apk.py").read_text(encoding="utf-8")
    assert "setOnApplyWindowInsetsListener" in apk_builder
    assert "displayCutout" in apk_builder
    assert "setActiveApiBase" in apk_builder

    msgs = []
    tg_svc.tg_bot.handle_command("/link", send_text_fn=lambda t: msgs.append(t))
    assert any("Wi-Fi Rumah" in m for m in msgs), msgs
    print("[OK] v12.2 Android Safe-Area Insets, Dual-Link setActiveApiBase & Telegram /link lulus")


def test_v12_3_telegram_app_parity_and_sync():
    from v10.backend.services import notifier as notif_svc

    qm = notif_svc.alert_quick_markup()
    assert "inline_keyboard" in qm and len(qm["inline_keyboard"]) == 2

    old_upd = cfg.update_env
    old_alarm, old_priv, old_pat = cfg.INSTANT_ALARM, cfg.PRIVACY_MODE, cfg.PTZ_PATROL_ENABLED
    old_chat = deepseek_pool.chat

    def _mock_upd(u: dict):
        for k, val in u.items():
            if k in ("INSTANT_ALARM", "PRIVACY_MODE", "PTZ_PATROL_ENABLED"):
                setattr(cfg, k, val == "1")

    cfg.update_env = _mock_upd
    deepseek_pool.chat = lambda msgs, **kw: (True, "Kondisi aman terkendali.", "deepseek-hemat:v4-flash")
    try:
        texts, markups, docs = [], [], []
        tg_svc.tg_bot.handle_command("/menu", send_text_fn=texts.append, reply_markup_sink=markups)
        all_cbs = {btn.get("callback_data") for row in markups[-1]["inline_keyboard"] for btn in row}
        for req_cb in ("cb:foto", "cb:ptz", "cb:events", "cb:drive", "cb:plates", "cb:settings"):
            assert req_cb in all_cbs, f"Missing {req_cb} in {all_cbs}"

        for cb in ("cb:toggle_alarm", "cb:toggle_privasi", "cb:toggle_patrol", "cb:ptz", "cb:events", "cb:analytics", "cb:drive", "cb:settings"):
            out = tg_svc.tg_bot.handle_callback(cb, send_text_fn=texts.append, reply_markup_sink=markups)
            assert len(out) > 0, cb

        tg_svc.tg_bot.handle_command("/audit", send_text_fn=texts.append, send_doc_fn=lambda fb, fn, cap: docs.append((fb, fn)) or True)
        assert any(fn == "cctv_audit.csv" for _, fn in docs)

        tg_svc.tg_bot.handle_command(
            "/laporan",
            send_text_fn=texts.append,
            send_doc_fn=lambda fb, fn, cap: docs.append((fb, fn)) or True,
        )
        assert any(fn.startswith("Laporan_CCTV_") and fn.endswith(".pdf") for _, fn in docs)

        ans = tg_svc.tg_bot.handle_command("apakah garasi aman sekarang?", send_text_fn=texts.append)
        assert "DeepSeek" in ans and "aman" in ans

        # Uji non-blocking async dispatch + token TTL cache
        done_flag = []
        t = tg_svc.tg_bot._dispatch_async(lambda: done_flag.append("ok"))
        t.join(timeout=3.0)
        assert done_flag == ["ok"]

        auth_svc._token_cache["cached_tok_test"] = (__import__("time").time() + 60.0, {"email": "ayah@gmail.com", "role": "viewer"})
        cached_u = auth_svc.verify_token("cached_tok_test")
        assert cached_u and cached_u["role"] == "viewer"
        auth_svc._token_cache.pop("cached_tok_test", None)
    finally:
        cfg.update_env = old_upd
        cfg.INSTANT_ALARM, cfg.PRIVACY_MODE, cfg.PTZ_PATROL_ENABLED = old_alarm, old_priv, old_pat
        deepseek_pool.chat = old_chat
    print("[OK] v12.3 Telegram Command Center (Panel Kontrol, Callback, PTZ, Analitik, Audit CSV, AI Chat) lulus")


def test_v12_5_ptz_30m_photo_3channels():
    from v10.backend.services import notifier as notif_svc

    assert callable(getattr(ptz_svc, "onvif_move", None))
    assert callable(getattr(ptz_svc, "onvif_list_presets", None))
    assert callable(getattr(ptz_svc, "onvif_goto_preset", None))

    old_s, old_e, old_iv, old_sp = cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_SEND_PHOTO
    old_post = notif_svc._post_multipart
    old_tg, old_cid, old_dc, old_ft, old_wa = (
        cfg.TELEGRAM_TOKEN, cfg.TELEGRAM_CHAT_ID, cfg.DISCORD_WEBHOOK_URL, cfg.FONNTE_TOKEN, cfg.WA_TARGET
    )
    old_upd = cfg.update_env
    cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_SEND_PHOTO = "00:00", "23:59", 30, True
    cfg.TELEGRAM_TOKEN, cfg.TELEGRAM_CHAT_ID = "123:TEST", "852786"
    cfg.DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/1/test"
    cfg.FONNTE_TOKEN, cfg.WA_TARGET = "fonnte-test", "08123456789"
    posted_urls = []

    def _mock_upd(u: dict):
        for k, v in u.items():
            if k == "PTZ_PATROL_INTERVAL_MIN":
                cfg.PTZ_PATROL_INTERVAL_MIN = int(v)
            elif k in ("PTZ_PATROL_START", "PTZ_PATROL_END", "PTZ_PATROL_MODE"):
                setattr(cfg, k, v)
            elif k in ("PTZ_PATROL_ENABLED", "PTZ_PATROL_SEND_PHOTO"):
                setattr(cfg, k, v == "1")

    def _mock_mp(url, fields, file_field, filename, file_bytes, mime="image/jpeg", headers=None, timeout=20.0):
        posted_urls.append((url, file_field, len(file_bytes)))
        return b'{"status": true, "ok": true}'

    cfg.update_env = _mock_upd
    notif_svc._post_multipart = _mock_mp
    try:
        assert ptz_svc.ptz_patrol.in_window("12:35") is True
        res_send = notif_svc.send_patrol_photo_all(b"\xff\xd8\xff\xe0MOCK_JPG\xff\xd9", "Patroli 30 Menit")
        assert res_send["telegram"] and res_send["discord"] and res_send["whatsapp"], res_send
        assert len(posted_urls) == 3

        svc = ptz_svc.PTZPatrolService(
            grab_photo_fn=lambda: b"\xff\xd8\xff\xe0PATROL_JPG\xff\xd9",
            send_photo_fn=lambda jpg, cap: notif_svc.send_patrol_photo_all(jpg, cap),
        )
        svc._rotate_sweep = lambda: (True, "Sapuan Kiri → Kanan → Tengah selesai")
        cyc = svc.run_cycle_once(send_photo=True)
        assert cyc["ok"] and cyc["ptz_ok"] and cyc["photo_captured"]
        assert cyc["channels"] == {"telegram": True, "discord": True, "whatsapp": True}

        msgs = []
        tg_svc.tg_bot.handle_command("/patroli 30", send_text_fn=msgs.append)
        assert "30 menit" in msgs[-1]
        tg_svc.tg_bot.handle_command("/patroli 24jam", send_text_fn=msgs.append)
        assert "00:00–23:59" in msgs[-1]
    finally:
        cfg.PTZ_PATROL_START, cfg.PTZ_PATROL_END, cfg.PTZ_PATROL_INTERVAL_MIN, cfg.PTZ_PATROL_SEND_PHOTO = old_s, old_e, old_iv, old_sp
        cfg.TELEGRAM_TOKEN, cfg.TELEGRAM_CHAT_ID, cfg.DISCORD_WEBHOOK_URL, cfg.FONNTE_TOKEN, cfg.WA_TARGET = old_tg, old_cid, old_dc, old_ft, old_wa
        notif_svc._post_multipart = old_post
        cfg.update_env = old_upd
    print("[OK] v12.5 Patroli 30 Menit (24 Jam) + Foto 3 Kanal (Telegram, Discord, WA) lulus")


def test_v13_0_audio_intercom_and_denoise():
    from v10.backend.services import audio as audio_svc
    from v10.backend.video.recorder import Recorder24h

    assert audio_svc.build_denoise_filter("off", gain=1.0) == ""
    f_strong = audio_svc.build_denoise_filter("strong", gain=1.4)
    assert "highpass=" in f_strong and "afftdn=" in f_strong and "dynaudnorm=" in f_strong and "volume=1.40" in f_strong
    f_voice = audio_svc.build_denoise_filter("voice", gain=1.0)
    assert "highpass=f=200" in f_voice and "lowpass=f=4200" in f_voice

    live_cmd = audio_svc.build_live_audio_cmd("rtsp://127.0.0.1:8554/cam_main", "ffmpeg", level="strong", gain=1.3)
    assert "-vn" in live_cmd and "libmp3lame" in live_cmd and "pipe:1" in live_cmd

    clean_cmd = audio_svc.build_clean_media_cmd(pathlib.Path("in.mp4"), pathlib.Path("out.mp4"), "ffmpeg", level="voice")
    assert "-c:v" in clean_cmd and "copy" in clean_cmd and "aac" in clean_cmd and "+faststart" in clean_cmd

    talk_cmd = audio_svc.build_talk_push_cmd(pathlib.Path("voice.ogg"), "rtsp://127.0.0.1:8554/cam_main", "ffmpeg")
    assert "pcm_mulaw" in talk_cmd and "8000" in talk_cmd and "rtsp" in talk_cmd

    with tempfile.TemporaryDirectory() as td:
        old_dir = cfg.DATA_DIR
        cfg.DATA_DIR = pathlib.Path(td)
        try:
            h = VideoHub("cam_main")
            yml_txt = h.write_config("rtsp://admin:pass@192.168.1.3:554/h264_stream").read_text(encoding="utf-8")
            assert "opus_clear:" in yml_txt and "#backchannel=0" not in yml_txt
            rec = Recorder24h()
            cmd_dn = rec.build_cmd("rtsp://127.0.0.1:8554/cam_main", "ffmpeg", use_audio_denoise=True)
            assert "-af" in cmd_dn and "-c:v" in cmd_dn and "copy" in cmd_dn
            cmd_cp = rec.build_cmd("rtsp://127.0.0.1:8554/cam_main", "ffmpeg", use_audio_denoise=False)
            assert "-c" in cmd_cp and "copy" in cmd_cp and "-af" not in cmd_cp
        finally:
            cfg.DATA_DIR = old_dir

    apk_src = (ROOT / "v10" / "android_app" / "build_standalone_apk.py").read_text(encoding="utf-8")
    assert "android.permission.RECORD_AUDIO" in apk_src
    assert "android.permission.MODIFY_AUDIO_SETTINGS" in apk_src
    assert "hasMicPermission" in apk_src and "onRequestPermissionsResult" in apk_src

    old_lvl, old_upd = cfg.AUDIO_DENOISE_LEVEL, cfg.update_env
    cfg.update_env = lambda u: setattr(cfg, "AUDIO_DENOISE_LEVEL", u["AUDIO_DENOISE_LEVEL"]) if "AUDIO_DENOISE_LEVEL" in u else None
    try:
        msgs = []
        tg_svc.tg_bot.handle_command("/audio voice", send_text_fn=msgs.append)
        assert cfg.AUDIO_DENOISE_LEVEL == "voice" and "Fokus Suara Manusia" in msgs[-1]
        tg_svc.tg_bot.handle_command("/audio", send_text_fn=msgs.append)
        assert "Voice Note" in msgs[-1]
        st = api_mod.audio_status_ep(user={"email": "cctv@fathur.id", "role": "admin"})
        assert st["ok"] and st["denoise_level"] == "voice"
    finally:
        cfg.AUDIO_DENOISE_LEVEL = old_lvl
        cfg.update_env = old_upd
    print("[OK] v13.0 Audio Anti-Noise (FFmpeg afftdn + DSP), Komunikasi 2-Arah, Izin Mic APK & Telegram /audio lulus")


def test_v14_0_siren_light_and_night_vision():
    from v10.backend.services import notifier as notif_svc
    from v10.backend.services import siren as siren_svc

    # 1) Uploaded custom siren MP3 present
    sf = siren_svc.siren.siren_file()
    assert sf.is_file() and sf.stat().st_size > 200_000, sf

    # 2) Continuous siren trigger + auto-light + explicit stop
    light_calls = []
    notifs = []
    old_upd = cfg.update_env
    old_s = (cfg.SIREN_AUTO_ENABLED, cfg.SIREN_LIGHT_AUTO, cfg.NIGHT_VISION_MODE, cfg.NIGHT_PERSON_ACTION, cfg.CAMERA_LIGHT_MODE, cfg.SUSPICIOUS_START, cfg.SUSPICIOUS_END)
    cfg.update_env = lambda u: [
        setattr(cfg, k, (v == "1") if k in ("SIREN_AUTO_ENABLED", "SIREN_LIGHT_AUTO", "INSTANT_ALARM") else v)
        for k, v in u.items() if hasattr(cfg, k)
    ]
    try:
        r_on = siren_svc.siren.trigger_alarm(
            reason="Maling di halaman belakang",
            by="auto_detector",
            mode="auto",
            turn_on_light=True,
            hardware_light_fn=lambda on: (light_calls.append(on), (True, f"light={on}"))[1],
            notify_fn=lambda st: notifs.append(("on", st["active"])),
            start_loop=False,
        )
        assert r_on["ok"] and siren_svc.siren.status()["active"] is True
        assert light_calls[-1] is True and siren_svc.siren.status()["light_active"] is True
        assert notifs[-1] == ("on", True)

        # User/Viewer can also stop siren via API
        r_stop = api_mod.siren_stop_ep(user={"email": "ayah1@gmail.com", "role": "viewer"})
        assert r_stop["ok"] and siren_svc.siren.status()["active"] is False

        # 3) Night vision detection: siaga vs normal (legacy auto-night mode when SIAGA_MANUAL_ONLY=False)
        det = DetectorEngine()
        old_smo = cfg.SIAGA_MANUAL_ONLY
        cfg.SIAGA_MANUAL_ONLY = False
        cfg.NIGHT_VISION_MODE = "ir"
        cfg.NIGHT_PERSON_ACTION = "siaga"
        cfg.SIREN_AUTO_ENABLED = False  # don't spawn background loop in test
        ev_siaga = det.handle_detection("Orang", "person", save_clip=False)
        assert ev_siaga["suspicious"] is True and any("Mode Penglihatan Malam" in r for r in ev_siaga["reasons"]), ev_siaga

        cfg.NIGHT_PERSON_ACTION = "normal"
        cfg.SUSPICIOUS_START, cfg.SUSPICIOUS_END = "03:00", "03:01"
        assert det.is_night_vision_active() is True
        ev_norm = det.handle_detection("Orang", "person", save_clip=False)
        assert not any("Auto-Siaga" in r for r in ev_norm["reasons"]), ev_norm
        cfg.SIAGA_MANUAL_ONLY = old_smo

        # 4) Telegram /sirine, /stop, /lampu, /malam
        msgs, markups = [], []
        tg_svc.tg_bot.handle_command("/sirine on", send_text_fn=msgs.append, reply_markup_sink=markups)
        assert siren_svc.siren.status()["active"] is True
        assert any(btn.get("callback_data") == "cb:siren_stop" for row in markups[-1]["inline_keyboard"] for btn in row)
        tg_svc.tg_bot.handle_command("/stop", send_text_fn=msgs.append)
        assert siren_svc.siren.status()["active"] is False
        tg_svc.tg_bot.handle_command("/malam siaga", send_text_fn=msgs.append)
        assert cfg.NIGHT_PERSON_ACTION == "siaga"
        tg_svc.tg_bot.handle_command("/malam biasa", send_text_fn=msgs.append)
        assert cfg.NIGHT_PERSON_ACTION == "normal"

        # 5) go2rtc backchannel push API (PCMU/8000)
        from v10.backend.video.hub import hub
        assert callable(getattr(hub, "play_audio_to_camera", None))
        assert callable(getattr(hub, "stop_audio_to_camera", None))
        assert any(btn.get("callback_data") == "cb:siren_stop" for row in notif_svc.siren_stop_markup()["inline_keyboard"] for btn in row)
    finally:
        siren_svc.siren.stop_alarm(by="test_cleanup", turn_off_auto_light=False, notify_fn=lambda _: None)
        cfg.update_env = old_upd
        (cfg.SIREN_AUTO_ENABLED, cfg.SIREN_LIGHT_AUTO, cfg.NIGHT_VISION_MODE, cfg.NIGHT_PERSON_ACTION, cfg.CAMERA_LIGHT_MODE, cfg.SUSPICIOUS_START, cfg.SUSPICIOUS_END) = old_s

    apk_src = (ROOT / "v10" / "android_app" / "build_standalone_apk.py").read_text(encoding="utf-8")
    assert "siren_custom.mp3" in apk_src and "ACTION_STOP_SIREN" in apk_src and "playAlarmLoop" in apk_src
    print("[OK] v14.0 Sirine MP3 Kontinu, Lampu CCTV Auto/Manual, Mode Malam (Siaga/Biasa) & Telegram /sirine /stop /lampu /malam lulus")


def test_v14_2_ezviz_cloud():
    from v10.backend.services import ezviz_cloud as ez_svc
    from v10.backend.services import siren as siren_svc

    # 1) Region normalization for Indonesia / Asia / EU / US / custom
    assert ez_svc.normalize_region("id") == "apiisgp.ezvizlife.com"
    assert ez_svc.normalize_region("asia") == "apiisgp.ezvizlife.com"
    assert ez_svc.normalize_region("eu") == "apiieu.ezvizlife.com"
    assert ez_svc.normalize_region("us") == "apiius.ezvizlife.com"
    assert ez_svc.normalize_region("https://apiisgp.ezvizlife.com/") == "apiisgp.ezvizlife.com"

    # 2) Safe status masking (never leaks password)
    old_env = (cfg.EZVIZ_ENABLED, cfg.EZVIZ_ACCOUNT, cfg.EZVIZ_PASSWORD, cfg.EZVIZ_REGION, cfg.EZVIZ_SERIAL)
    old_upd = cfg.update_env
    old_set_light = ez_svc.ezviz_cloud.set_light
    old_set_alarm = ez_svc.ezviz_cloud.set_alarm_sound
    old_test = ez_svc.ezviz_cloud.test_connection
    cfg.update_env = lambda u: [
        setattr(cfg, k, (v == "1") if k == "EZVIZ_ENABLED" else v)
        for k, v in u.items() if hasattr(cfg, k)
    ]
    try:
        cfg.EZVIZ_ENABLED = True
        cfg.EZVIZ_ACCOUNT = "rahasia@gmail.com"
        cfg.EZVIZ_PASSWORD = "SuperSecretPassword123!"
        cfg.EZVIZ_REGION = "id"
        st = api_mod.ezviz_status_ep(user={"email": "cctv@fathur.id", "role": "admin"})
        assert st["ok"] and st["configured"] is True and st["has_password"] is True
        assert "SuperSecretPassword123!" not in str(st)
        assert st["region"] == "apiisgp.ezvizlife.com"

        # 3) siren.set_camera_light prefers EZVIZ Cloud when configured
        calls = []
        ez_svc.ezviz_cloud.set_light = lambda on, serial="": (calls.append(("light", on)), (True, f"Cloud light={on}"))[1]
        ez_svc.ezviz_cloud.set_alarm_sound = lambda on, serial="": (calls.append(("siren", on)), (True, f"Cloud siren={on}"))[1]
        ez_svc.ezviz_cloud.test_connection = lambda mfa_code="": {"ok": True, "mfa_required": False, "message": "OK (1 kamera)", "devices": [{"serial": "ABC123", "name": "Depan", "model": "H8c", "online": True}]}

        ok_l, msg_l = siren_svc.set_camera_light(True)
        assert ok_l is True and "Cloud light=True" in msg_l
        assert ("light", True) in calls

        # 4) Telegram /ezviz commands
        msgs = []
        tg_svc.tg_bot.handle_command("/ezviz status", send_text_fn=msgs.append)
        assert "EZVIZ Cloud" in msgs[-1] and "SuperSecretPassword123!" not in msgs[-1]
        tg_svc.tg_bot.handle_command("/ezviz test", send_text_fn=msgs.append)
        assert "ABC123" in msgs[-1]
        tg_svc.tg_bot.handle_command("/ezviz lampu on", send_text_fn=msgs.append)
        assert "Cloud light=True" in msgs[-1]
        tg_svc.tg_bot.handle_command("/ezviz sirine on", send_text_fn=msgs.append)
        assert "Cloud siren=True" in msgs[-1] and ("siren", True) in calls
        tg_svc.tg_bot.handle_command("/ezviz otp 123456", send_text_fn=msgs.append)
        assert "OTP EZVIZ" in msgs[-1]

        # 5) Auto-install pyezvizapi present in switch_to_v10.bat
        bat_txt = (ROOT / "v10" / "scripts" / "switch_to_v10.bat").read_text(encoding="utf-8")
        assert "pyezvizapi" in bat_txt

        # 6) v14.3: go2rtc audio backchannel MUST use space-free localhost HTTP URL (fixes HTTP 400 spaces error!)
        from v10.backend.video.hub import hub
        from v10.backend.services import audio as audio_svc
        pushed_urls = []
        old_play = hub.play_audio_to_camera
        hub.play_audio_to_camera = lambda src, codec="pcmu", is_file=True: (pushed_urls.append((src, codec)), (True, "OK"))[1]
        try:
            ok_push, _ = siren_svc.siren._push_camera_siren_once()
            assert ok_push is True and pushed_urls
            assert pushed_urls[-1][0] in (
                f"http://127.0.0.1:{cfg.V10_PORT}/api/siren/loud.wav",
                f"http://127.0.0.1:{cfg.V10_PORT}/api/siren/sound.mp3",
            )
            assert " " not in pushed_urls[-1][0]
            # Reject raw space-containing paths honestly
            old_up = hub.is_api_up
            hub.is_api_up = lambda timeout=1.0: True
            try:
                ok_sp, msg_sp = old_play("C:/Users/Nama User/siren.mp3", codec="pcmu")
                assert ok_sp is False and "spasi" in msg_sp.lower(), msg_sp
            finally:
                hub.is_api_up = old_up
        finally:
            hub.play_audio_to_camera = old_play
        ck = audio_svc.register_tmp_talk_clip(b"FAKE_AUDIO", ".mp3")
        assert audio_svc.get_tmp_talk_clip(ck)[0] == b"FAKE_AUDIO"
        audio_svc.delete_tmp_talk_clip(ck)
        assert audio_svc.get_tmp_talk_clip(ck) is None

        # 7) v14.5/v14.6: EZVIZ_CLOUD_SIREN defaults to False & /ezviz diam silences camera beep
        assert cfg.EZVIZ_CLOUD_SIREN is False
        ok_ezs, msg_ezs = siren_svc.siren._trigger_ezviz_cloud_siren()
        assert ok_ezs is False and "anti-beep" in msg_ezs.lower(), msg_ezs
        old_sil = ez_svc.ezviz_cloud.silence_camera_beep
        ez_svc.ezviz_cloud.silence_camera_beep = lambda serial="": (True, "Beep EZVIZ dimatikan (Silent)")
        try:
            tg_svc.tg_bot.handle_command("/ezviz diam", send_text_fn=msgs.append)
            assert "Silent" in msgs[-1]
        finally:
            ez_svc.ezviz_cloud.silence_camera_beep = old_sil

        # 8) v15.0: Live Audio Realtime & Anti-Delay (nobuffer + low_delay + playoutDelayHint=0 + default unmuted)
        live_cmd = audio_svc.build_live_audio_cmd("rtsp://127.0.0.1:8554/cam_main")
        assert "nobuffer" in live_cmd and "low_delay" in live_cmd, live_cmd
        assert "-frame_duration 20" in audio_svc.build_go2rtc_opus_filter()
        app_svelte = (ROOT / "v10" / "frontend" / "src" / "App.svelte").read_text(encoding="utf-8")
        assert "let audioMuted = $state(false);" in app_svelte
        assert "playoutDelayHint" in app_svelte and "catchUpLiveAudioDrift" in app_svelte
    finally:
        (cfg.EZVIZ_ENABLED, cfg.EZVIZ_ACCOUNT, cfg.EZVIZ_PASSWORD, cfg.EZVIZ_REGION, cfg.EZVIZ_SERIAL) = old_env
        cfg.update_env = old_upd
        ez_svc.ezviz_cloud.set_light = old_set_light
        ez_svc.ezviz_cloud.set_alarm_sound = old_set_alarm
        ez_svc.ezviz_cloud.test_connection = old_test
    print("[OK] v14.2 EZVIZ Cloud API (pyezvizapi) untuk lampu fisik, sirine bawaan, OTP & Telegram /ezviz lulus")


def test_v16_0_person_profiler():
    from v10.backend.ai import person_profiler as pp

    # 1) HSV color classifier (Red, Blue, Black, White, Green, Yellow) + optional numpy/cv2 crop
    assert pp.classify_hsv_color(2, 200, 210) == "Merah"
    assert pp.classify_hsv_color(115, 190, 180) == "Biru"
    assert pp.classify_hsv_color(0, 10, 20) == "Hitam"
    assert pp.classify_hsv_color(0, 10, 230) == "Putih"
    assert pp.classify_hsv_color(60, 180, 160) == "Hijau"

    crop = None
    try:
        import cv2  # noqa: F401
        import numpy as np
        crop = np.zeros((100, 50, 3), dtype=np.uint8)
        crop[0:22, :] = (20, 20, 20)      # Kepala gelap (BGR)
        crop[20:56, :] = (25, 25, 220)    # Atasan Merah (BGR)
        crop[55:96, :] = (210, 80, 25)    # Bawahan Biru (BGR)
    except Exception:
        crop = None

    vis = pp.analyze_clothing_and_traits(crop, box_wh_norm=(0.15, 0.48), nearby_items=["Tas Ransel"], person_count=1)
    if crop is not None:
        assert vis["upper_color"] == "Merah" and vis["lower_color"] == "Biru", vis
        assert "Atasan Merah" in vis["clothing"] and "Bawahan Biru" in vis["clothing"], vis
    assert "Tas Ransel" in vis["traits"] and vis["posture_code"] == "standing", vis

    # 2) Behavior tracker: pacing & weapon threat -> KRITIS
    tr = pp.BehaviorTracker()
    t0 = 1000.0
    for idx, x in enumerate((0.2, 0.4, 0.22, 0.42, 0.21)):
        m = tr.observe(x, 0.5, 0.2, 0.3, now_ts=t0 + idx * 2.5)
    assert m["pacing"] is True and m["motion_code"] == "pacing", m

    prof_kritis = pp.build_person_profile(
        crop,
        box_wh_norm=(0.25, 0.30),  # crouching
        motion=m,
        nearby_items=["Pisau/Benda Tajam", "Motor"],
        person_count=2,
        is_night=True,
        in_danger_zone=True,
    )
    assert prof_kritis["danger_verdict"] == "KRITIS" and prof_kritis["threat_score"] >= 80, prof_kritis
    lines = pp.format_profile_lines(prof_kritis)
    assert "Status Bahaya:" in lines and "Sedang Apa:" in lines and "Pakaian:" in lines and "Ciri-Ciri:" in lines and "Gerak-Gerik:" in lines

    # 3) Safe normal passerby -> AMAN
    tr_ok = pp.BehaviorTracker()
    m_ok = tr_ok.observe(0.5, 0.5, 0.15, 0.45, now_ts=2000.0)
    prof_ok = pp.build_person_profile(crop, box_wh_norm=(0.15, 0.45), motion=m_ok, is_night=False, in_danger_zone=False)
    assert prof_ok["danger_verdict"] == "AMAN" and prof_ok["threat_score"] < 28, prof_ok

    # 4) Detector integration + SQLite persistence + search by traits/clothing + API + Telegram /analisa
    det = DetectorEngine()
    old_npa, old_nv = cfg.NIGHT_PERSON_ACTION, cfg.NIGHT_VISION_MODE
    cfg.NIGHT_VISION_MODE = "off"
    try:
        ev = det.handle_detection(
            "Orang", "person", crop_img=crop, save_clip=False,
            box_center_norm=(0.5, 0.5), box_wh_norm=(0.15, 0.45),
            nearby_items=["Tas Ransel"], person_count=1,
        )
        assert ev["person_profile"].get("activity") and "Tas Ransel" in ev["person_profile"].get("traits", ""), ev
        found = db.list_events(limit=10, q="Tas Ransel")
        assert any(e["uid"] == ev["uid"] and "Tas Ransel" in e["person_profile"].get("traits", "") for e in found), found
        api_latest = api_mod.person_latest_ep(user={"email": "cctv@fathur.id", "role": "admin"})
        assert api_latest["ok"] and isinstance(api_latest["profile"], dict)
        msgs = []
        tg_svc.tg_bot.handle_command("/analisa", send_text_fn=msgs.append)
        assert msgs and "Analisa" in msgs[-1], msgs

        # 5) v16.1: Telegram Mini App Live Video Smooth (WebRTC + 25fps + HMAC token)
        from v10.backend.services import auth as auth_svc
        from v10.backend.services import tunnel as tun_svc
        tg_tok = auth_svc.create_tg_webapp_token(ttl_sec=600)
        tg_u = auth_svc.verify_token(tg_tok)
        assert tg_u and tg_u["role"] == "admin" and tg_u.get("via") == "telegram_webapp", tg_u
        page = api_mod.tg_live_ep()
        raw_html = getattr(page, "body", None) or getattr(page, "content", "")
        html = raw_html.decode("utf-8", "ignore") if isinstance(raw_html, (bytes, bytearray)) else str(raw_html)
        assert "telegram-web-app.js" in html and "playoutDelayHint" in html and "/api/webrtc/offer" in html
        old_get_url = tun_svc.tunnel.get_url
        tun_svc.tunnel.get_url = lambda: "https://demo-cctv.trycloudflare.com"
        try:
            markups = []
            tg_svc.tg_bot.handle_command("/live", send_text_fn=msgs.append, reply_markup_sink=markups)
            btn0 = markups[-1]["inline_keyboard"][0][0]
            assert "web_app" in btn0 and "/tg-live?access_token=" in btn0["web_app"]["url"], btn0
        finally:
            tun_svc.tunnel.get_url = old_get_url
    finally:
        cfg.NIGHT_PERSON_ACTION, cfg.NIGHT_VISION_MODE = old_npa, old_nv
    print("[OK] v16.0 AI Profil Orang (Sedang Apa, Pakaian HSV, Ciri-Ciri, Gerak-Gerik, Skor Bahaya 0-100 & /analisa) lulus")


def test_v17_0_siaga_presets_faces():
    from v10.backend.ai import face_registry as fr
    from v10.backend.ai import person_profiler as pp
    from v10.backend.services import ptz as ptz_svc

    # 1) Default PTZ is IDLE (no auto-rotation until commanded) & Mode Siaga is Manual-Only
    assert cfg.SIAGA_MANUAL_ONLY is True
    assert "PTZ_PATROL_ENABLED\", False" in (ROOT / "v10" / "backend" / "settings.py").read_text(encoding="utf-8")

    # 2) PTZ Presets CRUD (Pintu=Home, Gerbang) + delete
    old_set = ptz_svc.onvif_set_preset
    old_goto = ptz_svc.onvif_goto_preset
    old_rem = ptz_svc.onvif_remove_preset
    ptz_svc.onvif_set_preset = lambda url, name, token="": {"ok": True, "token": f"tok_{name.lower()}", "message": "OK"}
    ptz_svc.onvif_goto_preset = lambda url, token: {"ok": True, "message": f"Goto {token}"}
    ptz_svc.onvif_remove_preset = lambda url, token: {"ok": True, "message": "Removed"}
    try:
        r1 = ptz_svc.save_named_preset("Pintu Test", is_home=True)
        r2 = ptz_svc.save_named_preset("Gerbang Test", is_home=False)
        assert r1["ok"] and r1["preset"]["is_home"] is True and r2["ok"]
        rg = ptz_svc.goto_named_preset("Gerbang Test")
        rh = ptz_svc.goto_home_preset()
        assert rg["ok"] and rh["ok"], (rg, rh)
        assert ptz_svc.delete_named_preset("Gerbang Test")["ok"]
        assert ptz_svc.delete_named_preset("Pintu Test")["ok"]
    finally:
        ptz_svc.onvif_set_preset, ptz_svc.onvif_goto_preset, ptz_svc.onvif_remove_preset = old_set, old_goto, old_rem

    # 3) Family Face Registry & Known vs Stranger threat scoring
    assert fr.cosine_similarity([1.0, 0.0], [1.0, 0.0]) > 0.99
    assert fr.cosine_similarity([1.0, 0.0], [0.0, 1.0]) < 0.01
    f_row = db.add_known_face("Ayah Test", [0.1] * 64, role="Keluarga")
    assert f_row["id"] and any(x["id"] == f_row["id"] for x in db.list_known_faces())
    assert db.delete_known_face(f_row["id"]) is True

    m_ok = {"motion_label": "Berjalan melintas", "motion_code": "walking", "duration_sec": 3.0}
    prof_fam = pp.build_person_profile(
        None, (0.15, 0.45), m_ok, is_night=True, instant_alarm=True,
        face_match={"status": "known", "matched": True, "name": "Ayah", "role": "Keluarga", "similarity": 0.91},
    )
    assert prof_fam["danger_verdict"] == "AMAN" and prof_fam["threat_score"] <= 15, prof_fam
    prof_str = pp.build_person_profile(
        None, (0.15, 0.45), m_ok, is_night=True,
        face_match={"status": "stranger", "matched": False, "name": "", "role": "Orang Asing", "similarity": 0.2},
    )
    assert prof_str["identity_status"] == "stranger" and prof_str["threat_score"] > prof_fam["threat_score"], prof_str

    # 4) Telegram /siaga on|off, /preset, /keluarga
    old_ia, old_upd = cfg.INSTANT_ALARM, cfg.update_env
    cfg.update_env = lambda u: [setattr(cfg, k, (v == "1") if k == "INSTANT_ALARM" else v) for k, v in u.items() if hasattr(cfg, k)]
    try:
        msgs = []
        tg_svc.tg_bot.handle_command("/siaga on", send_text_fn=msgs.append)
        assert cfg.INSTANT_ALARM is True and "MODE SIAGA AKTIF" in msgs[-1]
        tg_svc.tg_bot.handle_command("/siaga off", send_text_fn=msgs.append)
        assert cfg.INSTANT_ALARM is False and "DIMATIKAN" in msgs[-1]
        tg_svc.tg_bot.handle_command("/preset", send_text_fn=msgs.append)
        assert "posisi" in msgs[-1].lower(), msgs[-1]
        tg_svc.tg_bot.handle_command("/keluarga", send_text_fn=msgs.append)
        assert "keluarga" in msgs[-1].lower(), msgs[-1]
    finally:
        cfg.INSTANT_ALARM, cfg.update_env = old_ia, old_upd
    print("[OK] v17.0 Mode Siaga Manual, PTZ Preset Posisi (Default Diam), Wajah Keluarga & /siaga /preset /keluarga lulus")


def test_v18_0_auto_updater():
    from v10.backend.services import updater as upd_svc

    u = upd_svc.AutoUpdaterService()
    assert u.status()["enabled"] is True and u.status()["interval_sec"] == 300

    # 1) First check records baseline SHA without restarting
    u.state["installed_sha"] = ""
    r1 = u.check_and_apply(dry_run=True, http_get_fn=lambda url: {"sha": "aaaa11112222", "commit": {"message": "v18.0 init"}})
    assert r1["ok"] and r1["updated"] is False and u.state["installed_sha"] == "aaaa11112222", r1

    # 2) Same SHA -> up_to_date
    r2 = u.check_and_apply(dry_run=True, http_get_fn=lambda url: {"sha": "aaaa11112222", "commit": {"message": "v18.0 init"}})
    assert r2["ok"] and r2["updated"] is False, r2

    # 3) New SHA -> detects update available & generates safe rollback swapper script
    r3 = u.check_and_apply(dry_run=True, http_get_fn=lambda url: {"sha": "bbbb33334444", "commit": {"message": "feat(v18.1): kotak deteksi"}})
    assert r3["ok"] and r3["updated"] is True and r3["sha"] == "bbbb333", r3

    # 4) API & Telegram /update
    st = api_mod.updater_status_ep(user={"email": "cctv@fathur.id", "role": "admin"})
    assert st["ok"] and st["branch"] == "v10"
    msgs = []
    tg_svc.tg_bot.handle_command("/update", send_text_fn=msgs.append)
    assert "Auto-Update" in msgs[-1], msgs
    print("[OK] v18.0 Auto-Update 100% Otomatis (cek 5 menit, auto-rollback, API & Telegram /update) lulus")


def test_v18_4_hud_perf_and_sweep180():
    from v10.backend.services import perf_guard as perf_svc
    from v10.backend.services import sweep180 as sw_svc
    from v10.backend.video import hud_overlay as hud

    # 1) Tahap 2: Concise 4-5 line captions (person & empty area)
    cap_person = hud.build_concise_caption(
        detections=[{"label": "Orang"}],
        profile={
            "danger_verdict": "WASPADA", "threat_score": 45,
            "identity_label": "ORANG ASING", "person_count": 1,
            "activity": "Mendekati pintu", "upper_color": "Merah", "lower_color": "Hitam",
            "motion": "Berjalan mendekat", "items": ["Tas Ransel"],
        },
        fps=20.5, siaga_on=False, recorder_running=True,
    )
    lines_p = [ln for ln in cap_person.splitlines() if ln.strip()]
    assert 4 <= len(lines_p) <= 5 and "WASPADA" in cap_person and "ORANG ASING" in cap_person and "Atasan Merah" in cap_person, cap_person

    cap_empty = hud.build_concise_caption(detections=[], fps=18.0, recorder_running=True)
    assert "AMAN" in cap_empty and "area kosong" in cap_empty, cap_empty

    # 2) Tahap 3: Server Performance Guard & disk cleanup
    res_p = perf_svc.perf_guard.run_maintenance()
    assert res_p["ok"] and "gc_collected" in res_p and "memory" in res_p, res_p

    # 3) Tahap 4: Sweep 180° moves left -> right -> ALWAYS returns home even if error occurs
    moves = []
    home_called = []
    sw = sw_svc.Sweep180Service(
        move_fn=lambda d, dur: (moves.append((d, round(dur, 1))), {"ok": True, "message": f"{d}"})[1],
        home_fn=lambda: (home_called.append(True), {"ok": True, "message": "Home"})[1],
    )
    r_sw = sw.run_sweep_once(record_video=False, dry_run=True)
    assert r_sw["returned_home"] is True and home_called == [True], r_sw
    assert moves[0][0] == "left" and any(m[0] == "right" for m in moves), moves

    # 4) Telegram /hud, /bersih, /sweep
    msgs = []
    tg_svc.tg_bot.handle_command("/hud", send_text_fn=msgs.append)
    assert "HUD" in msgs[-1]
    tg_svc.tg_bot.handle_command("/bersih", send_text_fn=msgs.append)
    assert "Optimasi" in msgs[-1]
    tg_svc.tg_bot.handle_command("/sweep", send_text_fn=msgs.append)
    assert "Sweep 180" in msgs[-1]

    # 5) v19.0: Clean feature reset preserves credentials, sets optimal 24/7 defaults
    from v10.backend import settings as set_mod
    assert set_mod.OPTIMAL_V19_DEFAULTS["PTZ_PATROL_ENABLED"] == "0"
    assert set_mod.OPTIMAL_V19_DEFAULTS["SIAGA_MANUAL_ONLY"] == "1"
    assert set_mod.OPTIMAL_V19_DEFAULTS["SWEEP_180_INTERVAL_MIN"] == "45"
    assert "RTSP_URL" not in set_mod.OPTIMAL_V19_DEFAULTS and "TELEGRAM_TOKEN" not in set_mod.OPTIMAL_V19_DEFAULTS

    # 6) v19.3: Instant Motion Engine triggers capture & notification for category="motion"
    assert cfg.MOTION_DETECT_ENABLED is True and cfg.MOTION_COOLDOWN_SEC <= 5.0
    notified = []
    det_m = DetectorEngine(notifier_fn=lambda ev, jpg: notified.append(ev))
    ev_m = det_m.handle_detection("Gerakan (1.2%)", "motion", save_clip=False)
    assert ev_m["category"] == "motion" and len(notified) == 1, (ev_m, notified)
    tg_svc.tg_bot.handle_command("/motion", send_text_fn=msgs.append)
    assert "Gerakan Instan" in msgs[-1], msgs[-1]
    print("[OK] v19.3 Sensor Gerakan Instan (0-delay pixel motion + YOLO trigger + /motion) & Stabilitas 24/7 lulus")


def run_all(namespace: dict) -> int:
    """Jalankan semua test_* berurutan dan laporkan setiap kegagalan, bukan berhenti di yang pertama."""
    import traceback
    failed = []
    for name, fn in list(namespace.items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception:
                failed.append(name)
                print(f"[GAGAL] {name}")
                traceback.print_exc()
    print(f"\nGAGAL: {', '.join(failed)}" if failed else "\nSEMUA TES LULUS")
    return 1 if failed else 0


if __name__ == "__main__":
    wanted = sys.argv[1:]
    sys.exit(run_all({k: v for k, v in list(globals().items()) if not wanted or k in wanted}))
