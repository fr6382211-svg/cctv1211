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


def load_config() -> dict:
    base = {
        "daily_report_enabled": C.DAILY_REPORT_ENABLED,
        "daily_report_time": C.DAILY_REPORT_TIME,
        "rules": DEFAULT_RULES,
    }
    if C.IS_VERCEL:
        return base
    try:
        raw = json.loads(_rules_path().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base["daily_report_enabled"] = bool(raw.get("daily_report_enabled", base["daily_report_enabled"]))
            base["daily_report_time"] = str(raw.get("daily_report_time") or base["daily_report_time"])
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
    out = {
        "daily_report_enabled": bool(cfg.get("daily_report_enabled", False)),
        "daily_report_time": str(cfg.get("daily_report_time") or "07:00")[:5],
        "rules": clean_rules[:10],
    }
    if not C.IS_VERCEL:
        C.atomic_write(_rules_path(), json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8"))
    C.update_env({
        "DAILY_REPORT_ENABLED": "1" if out["daily_report_enabled"] else "0",
        "DAILY_REPORT_TIME": out["daily_report_time"],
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
            headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-Auto/4.0"},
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
