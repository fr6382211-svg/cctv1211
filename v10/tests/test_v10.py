"""Suite Uji Otomatis CCTV Satpam v10 (Tanpa Menyentuh Kamera Asli / Server 192.168.1.11)."""
from __future__ import annotations

import ast
import json
import pathlib
import sys
import tempfile
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from v10.backend import db
from v10.backend.ai import deepseek_pool, plate_ocr
from v10.backend.ai.worker import AIWorker
from v10.backend.services import auth as auth_svc
from v10.backend.services import ptz as ptz_svc
from v10.backend.settings import cfg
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
    calls = []
    # Simulasi Key #1 kena 402 & Model #1 kena 502 -> harus failover ke Key #2 / Model #2
    def _mock_post(model, key, payload, timeout):
        calls.append((model, key))
        if model == deepseek_pool.MODEL_POOL[0]:
            raise urllib.error.HTTPError("http://x", 502, "Bad Gateway", {}, None)
        if key == cfg.DEEPSEEK_API_KEYS[0] and len(cfg.DEEPSEEK_API_KEYS) > 1:
            raise urllib.error.HTTPError("http://x", 402, "No credits", {}, None)
        return 200, {"choices": [{"message": {"content": '{"summary":"Aman","risk_level":"normal"}'}}]}

    res = deepseek_pool.summarize_event({"label": "Motor", "suspicious": False}, http_post_fn=_mock_post)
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
            assert h.local_rtsp_url() == f"rtsp://127.0.0.1:{cfg.GO2RTC_RTSP_PORT}/cam_main"
        finally:
            cfg.DATA_DIR = old_dir
    print("[OK] go2rtc Single-Connection VideoHub config & local RTSP URL lulus")


def test_watchdog_simulated_camera_recovery():
    # Simulasi kamera pindah dari 192.168.1.3 ke 192.168.1.44 dan ditemukan via DeepSeek AI
    old_rtsp = cfg.RTSP_URL
    old_update = cfg.update_env
    updated = {}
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

    assert ptz_svc.ptz_patrol.in_window("23:30") is True
    assert ptz_svc.ptz_patrol.in_window("03:15") is True
    assert ptz_svc.ptz_patrol.in_window("14:00") is False
    print("[OK] OCR normalizer, RBAC Admin/Viewer, dan jadwal Patroli PTZ 21:00-05:00 lulus")


def test_live_deepseek_2_keys():
    res = deepseek_pool.test_all_keys()
    assert res["ok"] and res["keys_active"] == 2 and res["keys_total"] == 2, res
    print(f"[OK] Uji LIVE 2/2 API Key DeepSeek ({res['model']}) lulus")


if __name__ == "__main__":
    test_ast_all_v10_python()
    test_unified_sqlite_and_ai_worker()
    test_deepseek_failover_pool()
    test_video_hub_single_connection_config()
    test_watchdog_simulated_camera_recovery()
    test_plate_ocr_rbac_and_ptz()
    test_live_deepseek_2_keys()
    print("\nALL V10 BACKEND VERIFICATION CHECKS PASSED!")
