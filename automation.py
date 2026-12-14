"""Mesin Otomasi Smart Home (Fase 4): Rules Engine (trigger -> aksi lampu/sirine/webhook/backup R2),
sirine audio lokal laptop, dan Laporan Keamanan Harian AI terjadwal otomatis."""
import datetime
import json
import os
import threading
import time
import urllib.request
import ai_client
import config as C
import integrations
import r2_backup

_last_rule_fire: dict[str, float] = {}
_siren_lock = threading.Lock()

DEFAULT_RULES = [
    {
        "id": "night_intruder",
        "name": "Penyusup Malam -> Sirine & Lampu Teras",
        "enabled": False,
        "trigger": "suspicious",
        "time_start": "22:00",
        "time_end": "05:00",
        "cooldown_s": 60,
        "laptop_siren": True,
        "webhook_url": "",
        "webhook_payload": '{"state": "ON", "source": "cctv_satpam", "reason": "intruder"}',
        "r2_backup": True,
    },
    {
        "id": "unknown_person_alert",
        "name": "Orang Tidak Dikenal -> Backup Cloud R2",
        "enabled": True,
        "trigger": "unknown_person",
        "time_start": "00:00",
        "time_end": "23:59",
        "cooldown_s": 45,
        "laptop_siren": False,
        "webhook_url": "",
        "webhook_payload": "",
        "r2_backup": True,
    },
]


def _rules_path():
    return C.DATA / "automation_rules.json"


def _default_patrol() -> dict:
    return {
        "enabled": C.PTZ_PATROL_ENABLED,
        "time_start": C.PTZ_PATROL_START,
        "time_end": C.PTZ_PATROL_END,
        "interval_min": C.PTZ_PATROL_INTERVAL_MIN,
        "mode": C.PTZ_PATROL_MODE,
        "step_sec": C.PTZ_PATROL_STEP_SEC,
        "pause_on_person": True,
    }


def load_config() -> dict:
    base = {
        "daily_report_enabled": C.DAILY_REPORT_ENABLED,
        "daily_report_time": C.DAILY_REPORT_TIME,
        "ptz_patrol": _default_patrol(),
        "rules": DEFAULT_RULES,
    }
    if C.IS_VERCEL:
        return base
    try:
        raw = json.loads(_rules_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base["daily_report_enabled"] = bool(raw.get("daily_report_enabled", base["daily_report_enabled"]))
            base["daily_report_time"] = str(raw.get("daily_report_time") or base["daily_report_time"])
            if isinstance(raw.get("ptz_patrol"), dict):
                p = raw["ptz_patrol"]
                pm = str(p.get("mode") or base["ptz_patrol"]["mode"]).lower()
                base["ptz_patrol"] = {
                    "enabled": bool(p.get("enabled", base["ptz_patrol"]["enabled"])),
                    "time_start": str(p.get("time_start") or base["ptz_patrol"]["time_start"])[:5],
                    "time_end": str(p.get("time_end") or base["ptz_patrol"]["time_end"])[:5],
                    "interval_min": max(1, min(240, int(p.get("interval_min") or base["ptz_patrol"]["interval_min"]))),
                    "mode": pm if pm in ("sweep", "presets", "step") else "sweep",
                    "step_sec": max(0.3, min(4.0, float(p.get("step_sec") or base["ptz_patrol"]["step_sec"]))),
                    "pause_on_person": bool(p.get("pause_on_person", True)),
                }
            if isinstance(raw.get("rules"), list):
                base["rules"] = raw["rules"]
    except Exception:
        pass
    return base


def save_config(cfg: dict) -> dict:
    clean_rules = []
    for i, r in enumerate(cfg.get("rules") or []):
        if not isinstance(r, dict):
            continue
        clean_rules.append({
            "id": str(r.get("id") or f"rule_{i + 1}")[:32],
            "name": str(r.get("name") or f"Aturan {i + 1}").strip()[:60],
            "enabled": bool(r.get("enabled", False)),
            "trigger": str(r.get("trigger") or "suspicious") if r.get("trigger") in ("suspicious", "unknown_person", "any_person", "vehicle") else "suspicious",
            "time_start": str(r.get("time_start") or "00:00")[:5],
            "time_end": str(r.get("time_end") or "23:59")[:5],
            "cooldown_s": max(10, int(r.get("cooldown_s") or 60)),
            "laptop_siren": bool(r.get("laptop_siren", False)),
            "webhook_url": str(r.get("webhook_url") or "").strip(),
            "webhook_payload": str(r.get("webhook_payload") or "").strip(),
            "r2_backup": bool(r.get("r2_backup", False)),
        })
    p_in = cfg.get("ptz_patrol") if isinstance(cfg.get("ptz_patrol"), dict) else _default_patrol()
    pm = str(p_in.get("mode") or "sweep").lower()
    patrol = {
        "enabled": bool(p_in.get("enabled", True)),
        "time_start": str(p_in.get("time_start") or "21:00")[:5],
        "time_end": str(p_in.get("time_end") or "05:00")[:5],
        "interval_min": max(1, min(240, int(p_in.get("interval_min") or 25))),
        "mode": pm if pm in ("sweep", "presets", "step") else "sweep",
        "step_sec": max(0.3, min(4.0, float(p_in.get("step_sec") or 1.2))),
        "pause_on_person": bool(p_in.get("pause_on_person", True)),
    }
    out = {
        "daily_report_enabled": bool(cfg.get("daily_report_enabled", False)),
        "daily_report_time": str(cfg.get("daily_report_time") or "07:00")[:5],
        "ptz_patrol": patrol,
        "rules": clean_rules[:10],
    }
    if not C.IS_VERCEL:
        C.atomic_write(_rules_path(), json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8"))
    C.update_env({
        "DAILY_REPORT_ENABLED": "1" if out["daily_report_enabled"] else "0",
        "DAILY_REPORT_TIME": out["daily_report_time"],
        "PTZ_PATROL_ENABLED": "1" if patrol["enabled"] else "0",
        "PTZ_PATROL_START": patrol["time_start"],
        "PTZ_PATROL_END": patrol["time_end"],
        "PTZ_PATROL_INTERVAL_MIN": str(patrol["interval_min"]),
        "PTZ_PATROL_MODE": patrol["mode"],
        "PTZ_PATROL_STEP_SEC": f"{patrol['step_sec']:.2f}",
    })
    return out


def sound_laptop_siren(pulses: int = 3):
    """Bunyikan alarm sirine keras di speaker laptop server Windows (tanpa dependensi eksternal)."""
    if os.name != "nt" or C.IS_VERCEL:
        return
    if not _siren_lock.acquire(blocking=False):
        return
    try:
        import winsound
        for _ in range(max(1, min(6, pulses))):
            winsound.Beep(1480, 220)
            winsound.Beep(980, 220)
    except Exception:
        pass
    finally:
        _siren_lock.release()


def _parse_hhmm(raw: str, default_min: int) -> int:
    try:
        h, m = str(raw).strip().split(":")[:2]
        return max(0, min(1440, int(h) * 60 + int(m)))
    except Exception:
        return default_min


def _in_window(now_dt: datetime.datetime, start_s: str, end_s: str) -> bool:
    if start_s == "00:00" and end_s in ("23:59", "24:00"):
        return True
    cur = now_dt.hour * 60 + now_dt.minute
    s = _parse_hhmm(start_s, 0)
    e = _parse_hhmm(end_s, 1439)
    if s <= e:
        return s <= cur <= e
    return cur >= s or cur <= e


def _fire_rule_webhook(url: str, raw_payload: str, event: dict):
    try:
        if raw_payload:
            try:
                body_obj = json.loads(raw_payload)
                if isinstance(body_obj, dict):
                    body_obj.setdefault("cctv_event", event)
                data = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
            except Exception:
                data = raw_payload.encode("utf-8")
        else:
            data = json.dumps(event, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=data,
            headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-Auto/6.0"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=12).read()
    except Exception as e:
        print(f"[otomasi] webhook aturan gagal ({url[:40]}): {e}", flush=True)


def evaluate_event(event: dict, photo_path=None):
    """Evaluasi seluruh aturan otomasi saat deteksi terjadi."""
    cfg = load_config()
    now_ts = time.time()
    now_dt = datetime.datetime.now()
    is_sus = bool(event.get("suspicious"))
    cat = str(event.get("category") or "")
    face_name = str(event.get("face_name") or "")
    is_known = bool(event.get("face_whitelisted"))

    for rule in cfg.get("rules") or []:
        if not rule.get("enabled"):
            continue
        trig = rule.get("trigger", "suspicious")
        matched = (
            (trig == "suspicious" and is_sus)
            or (trig == "unknown_person" and cat == "person" and not is_known)
            or (trig == "any_person" and cat == "person")
            or (trig == "vehicle" and cat == "vehicle")
        )
        if not matched or not _in_window(now_dt, rule.get("time_start", "00:00"), rule.get("time_end", "23:59")):
            continue
        rid = rule.get("id", "rule")
        cd = max(10, int(rule.get("cooldown_s") or 60))
        if now_ts - _last_rule_fire.get(rid, 0.0) < cd:
            continue
        _last_rule_fire[rid] = now_ts
        print(f"[otomasi] Menjalankan aturan '{rule.get('name')}' (wajah={face_name or '-'})", flush=True)

        if rule.get("laptop_siren"):
            threading.Thread(target=sound_laptop_siren, args=(3,), daemon=True).start()
        if rule.get("webhook_url"):
            threading.Thread(
                target=_fire_rule_webhook,
                args=(rule["webhook_url"], rule.get("webhook_payload", ""), event),
                daemon=True,
            ).start()
        if rule.get("r2_backup") and photo_path is not None:
            if r2_backup.is_configured():
                threading.Thread(
                    target=r2_backup.backup_file,
                    args=(photo_path, f"photos/{photo_path.name}", "image/jpeg"),
                    daemon=True,
                ).start()
            import gdrive_backup
            if gdrive_backup.is_configured():
                threading.Thread(
                    target=gdrive_backup.backup_file,
                    args=(photo_path, "photos", "image/jpeg"),
                    daemon=True,
                ).start()


# ---------- Patroli Putar Kamera PTZ Otomatis (misal 21:00 - 05:00 tiap 20-30 menit) ----------
_patrol_lock = threading.Lock()
_patrol_state = {
    "last_ts": 0.0,
    "last_time": "",
    "last_ok": None,
    "last_msg": "Menunggu jadwal patroli",
    "cycles": 0,
    "step_idx": 0,
}
_STEP_SEQ = ("left", "right", "right", "left", "up", "down")


def patrol_status() -> dict:
    cfg = load_config().get("ptz_patrol") or _default_patrol()
    now_dt = datetime.datetime.now()
    in_win = bool(cfg.get("enabled")) and _in_window(now_dt, cfg.get("time_start", "21:00"), cfg.get("time_end", "05:00"))
    return {
        **cfg,
        "in_active_hours": in_win,
        "last_time": _patrol_state["last_time"],
        "last_ok": _patrol_state["last_ok"],
        "last_msg": _patrol_state["last_msg"],
        "cycles": _patrol_state["cycles"],
    }


def run_patrol_cycle_once(camera_id: str = "") -> dict:
    """Jalankan 1 siklus putaran patroli kamera ONVIF PTZ (sapuan Kiri-Kanan-Tengah / Preset / Langkah)."""
    if C.IS_VERCEL:
        return {"ok": False, "message": "Patroli PTZ harus dijalankan di laptop server rumah."}
    if not _patrol_lock.acquire(blocking=False):
        return {"ok": False, "message": "Patroli kamera sedang berlangsung, tunggu beberapa detik."}
    try:
        import cameras_cfg
        import ptz_onvif

        cfg = load_config().get("ptz_patrol") or _default_patrol()
        mode = cfg.get("mode", "sweep")
        dur = max(0.3, min(3.0, float(cfg.get("step_sec") or 1.2)))
        rtsp = cameras_cfg.get_camera_rtsp(camera_id or C.CAMERA_ID)
        if not rtsp:
            res = {"ok": False, "message": "RTSP kamera belum diatur."}
        else:
            res = None
            if mode == "presets":
                pr = ptz_onvif.ptz_list_presets(rtsp)
                presets = pr.get("presets") or []
                if pr.get("ok") and len(presets) >= 2:
                    for p in presets[:6]:
                        ptz_onvif.ptz_goto_preset(rtsp, p["token"])
                        time.sleep(4.0)
                    r0 = ptz_onvif.ptz_goto_preset(rtsp, presets[0]["token"])
                    res = {"ok": bool(r0.get("ok")), "message": f"Patroli keliling {len(presets[:6])} preset selesai."}
            if res is None and mode == "step":
                d = _STEP_SEQ[_patrol_state["step_idx"] % len(_STEP_SEQ)]
                _patrol_state["step_idx"] += 1
                r1 = ptz_onvif.ptz_move(rtsp, d, speed=0.5, duration=dur)
                res = {"ok": bool(r1.get("ok")), "message": r1.get("message") or r1.get("error") or f"Langkah patroli {d}"}
            if res is None:
                # Default "sweep": Kiri -> tahan 3.5d -> Kanan penuh -> tahan 3.5d -> Kembali Tengah
                r_left = ptz_onvif.ptz_move(rtsp, "left", speed=0.5, duration=dur)
                if not r_left.get("ok"):
                    res = {"ok": False, "message": r_left.get("error") or "Kamera belum merespons ONVIF PTZ."}
                else:
                    time.sleep(3.5)
                    ptz_onvif.ptz_move(rtsp, "right", speed=0.5, duration=min(3.0, dur * 2.0))
                    time.sleep(3.5)
                    ptz_onvif.ptz_move(rtsp, "left", speed=0.5, duration=dur)
                    res = {"ok": True, "message": "Sapuan patroli Kiri → Kanan → Tengah selesai!"}

        now = time.time()
        _patrol_state["last_ts"] = now
        _patrol_state["last_time"] = datetime.datetime.now().strftime("%H:%M:%S")
        _patrol_state["last_ok"] = bool(res.get("ok"))
        _patrol_state["last_msg"] = str(res.get("message") or "")
        if res.get("ok"):
            _patrol_state["cycles"] += 1
        print(f"[patroli-ptz] {res.get('message')}", flush=True)
        return res
    finally:
        _patrol_lock.release()


def ptz_patrol_loop(is_person_active_fn=None):
    """Thread latar belakang: putar kamera otomatis sesuai jam patroli (mis. 21:00-05:00 tiap 20-30 menit)."""
    while True:
        time.sleep(15)
        try:
            C.reload_settings()
            cfg = load_config().get("ptz_patrol") or _default_patrol()
            if not cfg.get("enabled"):
                continue
            now_dt = datetime.datetime.now()
            if not _in_window(now_dt, cfg.get("time_start", "21:00"), cfg.get("time_end", "05:00")):
                continue
            interval_s = max(60, int(cfg.get("interval_min") or 25) * 60)
            if time.time() - _patrol_state["last_ts"] < interval_s:
                continue
            if cfg.get("pause_on_person", True) and callable(is_person_active_fn) and is_person_active_fn():
                _patrol_state["last_msg"] = "Ditunda sementara karena ada orang di depan kamera"
                continue
            run_patrol_cycle_once(C.CAMERA_ID)
        except Exception as e:
            print("[patroli-ptz] loop error:", e, flush=True)


def send_daily_briefing(supa_mod) -> tuple[bool, str]:
    """Buat & kirim ringkasan keamanan harian otomatis (DeepSeek Hemat) ke seluruh kanal aktif."""
    ev = supa_mod.query_events(limit=30)
    an = supa_mod.compute_analytics(days=1)
    an7 = supa_mod.compute_analytics(days=7)
    ctx = {
        "tanggal": datetime.datetime.now().strftime("%d-%m-%Y %H:%M"),
        "hari_ini": {"total": an.get("total", 0), "mencurigakan": an.get("suspicious", 0), "kategori": an.get("by_category", {})},
        "ringkasan_7_hari": {"total": an7.get("total", 0), "mencurigakan": an7.get("suspicious", 0), "tag_teratas": an7.get("top_tags", [])[:5]},
        "kejadian_terbaru": [
            {"waktu": e.get("detected_at"), "objek": e.get("label"), "mencurigakan": e.get("suspicious"), "ai": e.get("ai_summary")}
            for e in (ev.get("items") or [])[:12]
        ],
    }
    ans = ai_client.ask_security_assistant(
        "Susun Laporan Keamanan Pagi CCTV Rumah yang ringkas, ramah, dan informatif (maks 6 poin): "
        "kondisi semalam, jumlah kejadian, ada/tidaknya aktivitas mencurigakan, dan saran singkat.",
        ctx,
    )
    text = ans.get("answer") or f"Laporan Harian: {an.get('total', 0)} kejadian ({an.get('suspicious', 0)} mencurigakan)."
    title = f"Laporan Harian CCTV ({datetime.datetime.now().strftime('%d/%m/%Y')})"
    integrations.dispatch_alert(title, text, {"event": "daily_report", "summary": text}, suspicious=False)
    return True, text


def daily_report_loop(supa_mod):
    """Thread latar belakang: kirim laporan pagi otomatis tepat pada DAILY_REPORT_TIME (1x per hari)."""
    sent_day = ""
    while True:
        time.sleep(30)
        try:
            cfg = load_config()
            if not cfg.get("daily_report_enabled"):
                continue
            now_dt = datetime.datetime.now()
            today = now_dt.strftime("%Y-%m-%d")
            hhmm = now_dt.strftime("%H:%M")
            target = cfg.get("daily_report_time", "07:00")
            if hhmm == target and sent_day != today:
                sent_day = today
                print(f"[otomasi] Mengirim laporan harian AI ({target})...", flush=True)
                send_daily_briefing(supa_mod)
        except Exception as e:
            print("[otomasi] daily report error:", e, flush=True)
