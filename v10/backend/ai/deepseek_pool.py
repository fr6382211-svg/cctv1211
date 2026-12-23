"""Pool DeepSeek Tahan Banting v10 (2 API Key x 5 Model Auto-Failover, Tanpa Gemini).
- Rotasi Round-Robin antar API Key
- Cascading failover antar 5 model DeepSeek
- Batas waktu pendek (default 12 detik) & circuit breaker per key/model
- Fallback teks lokal deterministik jika semua API mati / internet putus"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from ..settings import cfg

MODEL_POOL = (
    "deepseek-hemat:v4-flash",
    "deepseek-hemat:flash",
    "deepseek-hemat",
    "deepseek-hemat:fast",
    "deepseek-hemat:night",
)

_lock = threading.Lock()
_rr_idx = 0
_key_cooldown: dict[str, float] = {}
_model_cooldown: dict[str, float] = {}
_metrics = {
    "calls_ok": 0,
    "calls_fail": 0,
    "failovers": 0,
    "last_model": "",
    "last_latency_ms": 0.0,
    "last_error": "",
}


def parse_json_obj(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        lines = [ln for ln in s.splitlines() if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    try:
        d = json.loads(s)
        return d if isinstance(d, dict) else None
    except Exception:
        a, b = s.find("{"), s.rfind("}")
        if a >= 0 and b > a:
            try:
                d = json.loads(s[a:b + 1])
                return d if isinstance(d, dict) else None
            except Exception:
                pass
    return None


def get_status() -> dict:
    now = time.time()
    keys = list(cfg.DEEPSEEK_API_KEYS)
    with _lock:
        m = dict(_metrics)
        kc = {f"key_{i+1}": max(0, int(_key_cooldown.get(k, 0) - now)) for i, k in enumerate(keys)}
        mc = {mod: max(0, int(_model_cooldown.get(mod, 0) - now)) for mod in MODEL_POOL}
    return {
        "keys_total": len(keys),
        "primary_model": cfg.DEEPSEEK_MODEL,
        "models": list(MODEL_POOL),
        "key_cooldown_sec": kc,
        "model_cooldown_sec": mc,
        "metrics": m,
    }


def reset_cooldowns():
    with _lock:
        _key_cooldown.clear()
        _model_cooldown.clear()


def chat(
    messages: list[dict],
    *,
    json_mode: bool = False,
    max_tokens: int = 350,
    timeout: float | None = None,
    api_key_override: str = "",
    model_override: str = "",
    http_post_fn=None,
) -> tuple[bool, str, str]:
    """Kirim permintaan teks ke Pool DeepSeek (2 Key x 5 Model).
    Mengembalikan (ok, content_text, model_or_error)."""
    global _rr_idx
    keys = [api_key_override] if api_key_override else list(cfg.DEEPSEEK_API_KEYS)
    if not keys:
        return False, "", "DEEPSEEK_API_KEY belum diisi"

    now = time.time()
    with _lock:
        if len(keys) > 1 and not api_key_override:
            start = _rr_idx % len(keys)
            _rr_idx = (start + 1) % len(keys)
            ordered_keys = keys[start:] + keys[:start]
        else:
            ordered_keys = keys
        active_keys = [k for k in ordered_keys if now >= _key_cooldown.get(k, 0.0)] or ordered_keys

        primary = model_override or cfg.DEEPSEEK_MODEL or MODEL_POOL[0]
        models = [primary]
        if not model_override and not api_key_override:
            for m in MODEL_POOL:
                if m not in models:
                    models.append(m)
        active_models = [m for m in models if now >= _model_cooldown.get(m, 0.0)] or models

    req_timeout = float(timeout or cfg.AI_TIMEOUT_SECONDS)
    last_err = "Semua kombinasi key & model DeepSeek gagal"
    attempts = 0

    for model_name in active_models:
        eff_tokens = max(max_tokens, 600) if not model_name.endswith(":fast") else max_tokens
        payload: dict = {
            "model": model_name,
            "max_tokens": eff_tokens,
            "messages": messages,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if model_name.endswith(":fast"):
            payload["thinking"] = {"type": "disabled"}

        for key in active_keys:
            attempts += 1
            t0 = time.time()
            try:
                if http_post_fn is not None:
                    code, body_dict = http_post_fn(model_name, key, payload, req_timeout)
                else:
                    req = urllib.request.Request(
                        f"{cfg.DEEPSEEK_BASE_URL}/chat/completions",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={
                            "Authorization": f"Bearer {key}",
                            "Content-Type": "application/json",
                            "User-Agent": "CCTVSatpam-v10",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                        code = resp.status
                        body_dict = json.loads(resp.read().decode("utf-8", "ignore"))

                if code == 200 and isinstance(body_dict, dict):
                    msg_obj = ((body_dict.get("choices") or [{}])[0].get("message") or {})
                    txt = (msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                    if txt:
                        lat = round((time.time() - t0) * 1000.0, 1)
                        with _lock:
                            _metrics["calls_ok"] += 1
                            if attempts > 1:
                                _metrics["failovers"] += 1
                            _metrics["last_model"] = model_name
                            _metrics["last_latency_ms"] = lat
                            _metrics["last_error"] = ""
                        return True, txt, model_name
                last_err = f"HTTP {code} kosong ({model_name})"
            except urllib.error.HTTPError as e:
                code = e.code
                last_err = f"HTTP {code} ({model_name})"
                with _lock:
                    if code in (401, 402, 429):
                        _key_cooldown[key] = time.time() + (90.0 if code == 429 else 300.0)
                    elif code in (500, 502, 503):
                        _model_cooldown[model_name] = time.time() + 180.0
                        break  # langsung lompat ke model berikutnya
            except Exception as e:
                last_err = f"{type(e).__name__}: {str(e)[:120]}"
                with _lock:
                    _key_cooldown[key] = time.time() + 30.0

    with _lock:
        _metrics["calls_fail"] += 1
        _metrics["last_error"] = last_err
    return False, "", last_err


def summarize_event(context: dict, http_post_fn=None) -> dict:
    """Ringkas kejadian CCTV & perkaya profil orang (sedang apa, pakaian, ciri-ciri, bahaya) via DeepSeek Pool."""
    label = str(context.get("label") or "Aktivitas")
    sus = bool(context.get("suspicious"))
    reasons = context.get("reasons") or []
    plate = str(context.get("plate_number") or "").strip()
    ts = str(context.get("ts") or "")
    base_profile = dict(context.get("person_profile") or {}) if isinstance(context.get("person_profile"), dict) else {}

    if base_profile:
        prompt = (
            "Anda analis keamanan CCTV rumah Indonesia. Berdasarkan data detektor CV lokal berikut "
            "(JANGAN mengarang detail visual yang tidak ada di data), susun penilaian intelijen orang:\n"
            f"Data: {json.dumps(context, ensure_ascii=False)}\n"
            'Balas HANYA JSON: {"summary": "ringkasan 1-2 kalimat", "activity": "sedang apa", '
            '"clothing": "pakaian & warna", "traits": "ciri-ciri fisik & bawaan", '
            '"behavior": "penilaian gerak-gerik & saran", "danger_verdict": "AMAN"|"WASPADA"|"BERBAHAYA"|"KRITIS", '
            '"danger_reason": "alasan bahaya/aman", "threat_score": 0-100, '
            '"risk_level": "normal"|"waspada"|"mencurigakan"}'
        )
        max_tok = 360
    else:
        prompt = (
            "Anda asisten keamanan CCTV rumah Indonesia. Buat ringkasan singkat (1-2 kalimat) & tingkat risiko "
            "dari data detektor lokal berikut. Jangan mengarang detail visual yang tidak ada.\n"
            f"Data: {json.dumps(context, ensure_ascii=False)}\n"
            'Balas HANYA JSON: {"summary": "...", "risk_level": "normal"|"waspada"|"mencurigakan"}'
        )
        max_tok = 220

    ok, txt, mod = chat([{"role": "user", "content": prompt}], json_mode=True, max_tokens=max_tok, http_post_fn=http_post_fn)
    if ok:
        parsed = parse_json_obj(txt) or {}
        if parsed.get("summary"):
            risk = str(parsed.get("risk_level") or ("mencurigakan" if sus else "normal")).lower()
            if risk not in ("normal", "waspada", "mencurigakan"):
                risk = "mencurigakan" if sus else "normal"
            refined = dict(base_profile)
            if base_profile:
                for k in ("activity", "clothing", "traits", "behavior", "danger_reason"):
                    if parsed.get(k):
                        refined[k] = str(parsed[k])[:240]
                vd = str(parsed.get("danger_verdict") or refined.get("danger_verdict") or "AMAN").upper()
                if vd in ("AMAN", "WASPADA", "BERBAHAYA", "KRITIS"):
                    refined["danger_verdict"] = vd
                if isinstance(parsed.get("threat_score"), (int, float)):
                    refined["threat_score"] = max(0, min(100, int(parsed["threat_score"])))
                refined["ai_refined"] = True
            return {
                "summary": str(parsed["summary"])[:450],
                "risk_level": risk,
                "provider": f"DeepSeek ({mod})",
                "fallback": False,
                "person_profile": refined,
                "threat_score": int(refined.get("threat_score") or 0),
            }

    # Fallback lokal deterministik (tidak pernah gagal walau internet putus)
    alasan = f" ({', '.join(reasons)})" if reasons else ""
    plat_txt = f" [Plat: {plate}]" if plate else ""
    if base_profile:
        summary = (
            f"[{base_profile.get('danger_verdict', 'AMAN')} {base_profile.get('threat_score', 0)}/100] "
            f"{base_profile.get('activity', label)} · {base_profile.get('clothing', '')}. "
            f"{base_profile.get('behavior', '')}"
        )[:450]
        risk_fb = str(base_profile.get("risk_level") or ("mencurigakan" if sus else "normal"))
    else:
        summary = f"Terdeteksi {label}{plat_txt}{alasan} pada {ts or 'baru saja'}."
        if sus:
            summary += " Status mencurigakan — periksa rekaman segera."
        risk_fb = "mencurigakan" if sus else "normal"
    return {
        "summary": summary,
        "risk_level": risk_fb,
        "provider": "Lokal CV (Cadangan Otomatis)" if base_profile else "Lokal (Cadangan Otomatis)",
        "fallback": True,
        "person_profile": base_profile,
        "threat_score": int(base_profile.get("threat_score") or 0),
    }


def test_all_keys(http_post_fn=None) -> dict:
    keys = list(cfg.DEEPSEEK_API_KEYS)
    results = []
    ok_cnt = 0
    for idx, k in enumerate(keys, 1):
        ok, txt, mod = chat(
            [{"role": "user", "content": "Balas OK saja."}],
            max_tokens=64,
            timeout=12.0,
            api_key_override=k,
            model_override=cfg.DEEPSEEK_MODEL,
            http_post_fn=http_post_fn,
        )
        if ok:
            ok_cnt += 1
        results.append({"key_index": idx, "ok": ok, "detail": f"OK ({mod})" if ok else mod})
    return {
        "ok": ok_cnt > 0,
        "keys_active": ok_cnt,
        "keys_total": len(keys),
        "model": cfg.DEEPSEEK_MODEL,
        "results": results,
    }
