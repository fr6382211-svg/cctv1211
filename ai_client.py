"""Klien AI ringan (tanpa OpenCV/NumPy, aman untuk laptop lokal & Vercel):
mendukung DeepSeek Vision/Chat (OpenAI-compatible) dan Gemini API dengan fallback otomatis."""
import base64
import json
import re
import time
import urllib.error
import urllib.request
import config as C

_genai_client = {"key": "", "client": None}
_deepseek_vision_blocked_until = 0.0
_deepseek_rr_idx = 0
_deepseek_key_cooldown: dict[str, float] = {}
DEEPSEEK_MODEL_POOL = (
    "deepseek-hemat:v4-flash",
    "deepseek-hemat:flash",
    "deepseek-hemat",
    "deepseek-hemat:fast",
    "deepseek-hemat:night",
)

VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "Ringkasan singkat 1-2 kalimat dalam bahasa Indonesia tentang kejadian di gambar."},
        "clothing_desc": {"type": "string", "description": "Warna/jenis pakaian orang jika terlihat, atau '-' jika tidak ada orang."},
        "vehicle_desc": {"type": "string", "description": "Jenis, merek/model, dan warna kendaraan jika terlihat (mis. 'Motor Honda Vario Hitam' atau 'Mobil Toyota Avanza Putih'), atau '-'."},
        "plate_number": {"type": "string", "description": "Nomor plat kendaraan Indonesia jika terlihat jelas (mis. 'B 1234 ABC'), atau '-' jika tidak terlihat/buram."},
        "age_range": {"type": "string", "description": "Perkiraan kasar kelompok umur (mis. Anak-anak / Remaja / Dewasa 25-40 th / Lansia) atau 'Tidak jelas'."},
        "risk_level": {"type": "string", "enum": ["normal", "waspada", "mencurigakan"]},
    },
    "required": ["summary", "clothing_desc", "vehicle_desc", "age_range", "risk_level"],
}

PLATE_SCHEMA = {
    "type": "object",
    "properties": {
        "has_vehicle": {"type": "boolean"},
        "plate_number": {"type": "string", "description": "Plat nomor Indonesia persis jika terbaca jelas (mis. 'B 1234 ABC', 'L 4567 XY'), atau '' jika buram/tidak terlihat. JANGAN mengarang."},
        "vehicle_type": {"type": "string", "enum": ["Motor", "Mobil", "Truk/Pick-up", "Bus", "Sepeda", "Tidak ada"]},
        "vehicle_brand": {"type": "string", "description": "Merek kendaraan (Honda, Yamaha, Suzuki, Kawasaki, Vespa, Toyota, Daihatsu, Mitsubishi, Wuling, Hyundai, Nissan, Isuzu, dll.) atau ''."},
        "vehicle_model": {"type": "string", "description": "Model/tipe spesifik (Vario 125/160, Beat, Scoopy, PCX, NMAX, Aerox, Mio, Avanza, Xenia, Brio, Innova, Xpander, Sigra, Calya, Agya, Rush, Pajero, Carry, dll.) atau ''."},
        "vehicle_color": {"type": "string", "description": "Warna utama kendaraan (Hitam, Putih, Merah, Silver, Biru, Abu-abu, Hijau, dll.) atau ''."},
        "confidence": {"type": "string", "enum": ["tinggi", "sedang", "rendah"]},
        "notes": {"type": "string", "description": "Ciri singkat tambahan (mis. box kurir, jaket ojol, stiker) atau ''."},
    },
    "required": ["has_vehicle", "plate_number", "vehicle_type", "vehicle_brand", "vehicle_model", "vehicle_color", "confidence", "notes"],
}

_PLATE_RE = re.compile(r"^([A-Z]{1,2})\s?(\d{1,4})\s?([A-Z]{0,3})$")
_NOISE_PLATES = {"", "-", "NONE", "NULL", "NA", "N/A", "TIDAK", "BURAM", "UNKNOWN", "TIDAKADA", "TIDAKTERLIHAT", "TIDAKJELAS"}


def normalize_plate(raw: str) -> str:
    """Normalisasi plat nomor Indonesia menjadi format rapi 'B 1234 ABC'. Mengembalikan '' jika tidak valid."""
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", str(raw or "")).upper().strip()
    s = re.sub(r"\s+", " ", s)
    compact = s.replace(" ", "")
    if not compact or compact in _NOISE_PLATES or len(compact) < 3 or len(compact) > 10:
        return ""
    m = _PLATE_RE.match(s) or _PLATE_RE.match(compact)
    if not m:
        return ""
    p1, p2, p3 = m.group(1), m.group(2), m.group(3)
    return f"{p1} {p2} {p3}".strip()


def parse_json_reply(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        data = json.loads(s)
        return data if isinstance(data, dict) else None
    except Exception:
        m_start, m_end = s.find("{"), s.rfind("}")
        if m_start >= 0 and m_end > m_start:
            try:
                data = json.loads(s[m_start:m_end + 1])
                return data if isinstance(data, dict) else None
            except Exception:
                pass
    return None


def _deepseek_keys() -> list[str]:
    keys = list(getattr(C, "DEEPSEEK_API_KEYS", ()) or ())
    if not keys and getattr(C, "DEEPSEEK_API_KEY", ""):
        keys = [C.DEEPSEEK_API_KEY]
    return keys


def _deepseek_post(payload: dict, timeout: float = 30.0, is_vision: bool = False, api_key_override: str = "") -> dict | None:
    global _deepseek_vision_blocked_until, _deepseek_rr_idx
    if is_vision and time.time() < _deepseek_vision_blocked_until:
        return None
    keys = [api_key_override] if api_key_override else _deepseek_keys()
    if not keys:
        return None
    if len(keys) > 1 and not api_key_override:
        start = _deepseek_rr_idx % len(keys)
        _deepseek_rr_idx = (start + 1) % len(keys)
        ordered = keys[start:] + keys[:start]
    else:
        ordered = keys

    now = time.time()
    active = [k for k in ordered if now >= _deepseek_key_cooldown.get(k, 0.0)] or ordered
    primary_model = str(payload.get("model") or C.DEEPSEEK_MODEL or "deepseek-hemat:v4-flash")
    models_to_try = [primary_model]
    if not api_key_override and not is_vision:
        for m in DEEPSEEK_MODEL_POOL:
            if m not in models_to_try:
                models_to_try.append(m)

    for model_name in models_to_try:
        req_payload = dict(payload)
        req_payload["model"] = model_name
        if not model_name.endswith(":fast"):
            req_payload.pop("thinking", None)
        for idx_k, key in enumerate(active):
            req = urllib.request.Request(
                f"{C.DEEPSEEK_BASE_URL}/chat/completions",
                data=json.dumps(req_payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "User-Agent": "CCTVSatpam/8.0",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8", "ignore"))
            except urllib.error.HTTPError as e:
                err_txt = e.read().decode("utf-8", "ignore")[:180]
                if is_vision and e.code in (400, 404, 422):
                    _deepseek_vision_blocked_until = time.time() + 3600.0
                    print(f"[ai] deepseek vision nonaktif 1 jam (HTTP {e.code}): {err_txt}", flush=True)
                    return None
                if e.code in (401, 402, 429, 500, 502, 503):
                    if e.code in (401, 402, 429):
                        _deepseek_key_cooldown[key] = time.time() + (120.0 if e.code == 429 else 300.0)
                    print(f"[ai] deepseek {model_name} key #{idx_k + 1} gagal (HTTP {e.code}), failover: {err_txt}", flush=True)
                    continue
                print(f"[ai] deepseek HTTP {e.code}: {err_txt}", flush=True)
                return None
            except Exception as e:
                print(f"[ai] deepseek {model_name} key #{idx_k + 1} error, failover: {e}", flush=True)
                continue
    return None


def analyze_context_with_deepseek(context_note: str) -> dict | None:
    """Analisis kejadian CCTV 100% via DeepSeek Teks berbasis telemetri YOLO/detektor lokal
    (dipakai otomatis saat model DeepSeek adalah text-only seperti deepseek-hemat:fast)."""
    if not C.has_deepseek():
        return None
    prompt = (
        "Anda adalah asisten keamanan CCTV rumah di Indonesia. Berdasarkan data deteksi lokal berikut, "
        "buat ringkasan keamanan singkat, objektif, dan jelas dalam bahasa Indonesia.\n"
        f"Data detektor lokal: {context_note or 'Aktivitas terdeteksi di kamera CCTV'}.\n"
        'Balas HANYA JSON valid dengan kunci: "summary" (1-2 kalimat ringkasan kejadian & saran singkat), '
        '"clothing_desc" ("-" jika tidak ada data visual), "vehicle_desc" (jenis kendaraan jika disebut di data atau "-"), '
        '"plate_number" ("-"), "age_range" ("Tidak jelas"), '
        '"risk_level" ("mencurigakan" jika ada kata mencurigakan/zona terlarang/malam, "waspada" jika orang/kendaraan tak dikenal, atau "normal").'
    )
    is_fast = C.DEEPSEEK_MODEL.endswith(":fast")
    payload = {
        "model": C.DEEPSEEK_MODEL,
        "max_tokens": 280 if is_fast else 500,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    }
    if is_fast:
        payload["thinking"] = {"type": "disabled"}
    body = _deepseek_post(payload, timeout=20.0, is_vision=False)
    if not body:
        return None
    msg = (body.get("choices") or [{}])[0].get("message") or {}
    res = parse_json_reply(msg.get("content") or "")
    if res:
        res["plate_number"] = normalize_plate(res.get("plate_number", "")) or "-"
        res["provider"] = f"DeepSeek ({C.DEEPSEEK_MODEL})"
    return res


def analyze_with_deepseek(jpg_bytes: bytes, context_note: str) -> dict | None:
    """Analisis foto kejadian CCTV menggunakan DeepSeek (Vision bila didukung, otomatis fallback ke DeepSeek Teks)."""
    if not C.has_deepseek():
        return None
    if jpg_bytes and time.time() >= _deepseek_vision_blocked_until:
        b64 = base64.b64encode(jpg_bytes).decode("utf-8")
        prompt = (
            "Anda adalah asisten keamanan CCTV rumah di Indonesia. Analisis gambar CCTV ini secara singkat dan objektif dalam bahasa Indonesia. "
            f"Konteks detektor lokal: {context_note}. "
            "Jika ada motor/mobil, sebutkan merek & modelnya (mis. Honda Vario, Toyota Avanza) pada vehicle_desc, dan tulis plat nomor persis di plate_number (atau '-' jika buram/tidak terlihat, JANGAN mengarang). "
            "Jika wajah tidak jelas/buram/mode malam IR, tulis 'Tidak jelas' pada age_range. "
            'Balas HANYA JSON valid dengan kunci: "summary" (1-2 kalimat), "clothing_desc" (warna/jenis pakaian atau "-"), '
            '"vehicle_desc" (jenis/merek/model/warna kendaraan atau "-"), "plate_number" (plat nomor atau "-"), '
            '"age_range" (perkiraan usia atau "Tidak jelas"), "risk_level" ("normal" / "waspada" / "mencurigakan").'
        )
        is_fast = C.DEEPSEEK_MODEL.endswith(":fast")
        payload = {
            "model": C.DEEPSEEK_MODEL,
            "max_tokens": 380 if is_fast else 750,
            "response_format": {"type": "json_object"},
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                ],
            }],
        }
        if is_fast:
            payload["thinking"] = {"type": "disabled"}
        body = _deepseek_post(payload, timeout=30.0, is_vision=True)
        if body:
            msg = (body.get("choices") or [{}])[0].get("message") or {}
            res = parse_json_reply(msg.get("content") or "")
            if res:
                res["plate_number"] = normalize_plate(res.get("plate_number", "")) or "-"
                res["provider"] = f"DeepSeek ({C.DEEPSEEK_MODEL})"
                return res
    return analyze_context_with_deepseek(context_note)


def analyze_with_gemini(jpg_bytes: bytes, context_note: str) -> dict | None:
    """Analisis foto kejadian penting menggunakan Gemini Interactions API (google-genai)."""
    if not (C.has_gemini() and jpg_bytes):
        return None
    try:
        from google import genai
        if _genai_client["key"] != C.GEMINI_API_KEY or _genai_client["client"] is None:
            _genai_client["key"] = C.GEMINI_API_KEY
            _genai_client["client"] = genai.Client(api_key=C.GEMINI_API_KEY)
        client = _genai_client["client"]
        prompt = (
            "Anda adalah asisten keamanan CCTV rumah di Indonesia. Analisis gambar CCTV ini secara singkat dan objektif dalam bahasa Indonesia. "
            f"Konteks detektor lokal: {context_note}. "
            "Jika ada mobil/motor, identifikasi merek dan modelnya (mis. Honda Vario, Toyota Avanza) serta baca plat nomor jika jelas (JANGAN mengarang plat jika buram). "
            "Jika wajah tidak jelas atau terlalu kecil/buram atau mode malam hitam-putih, tulis 'Tidak jelas' pada age_range."
        )
        interaction = client.interactions.create(
            model=C.GEMINI_MODEL,
            input=[
                {"type": "text", "text": prompt},
                {"type": "image", "data": base64.b64encode(jpg_bytes).decode("utf-8"), "mime_type": "image/jpeg"},
            ],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": VISION_SCHEMA,
            },
            store=False,
        )
        res = parse_json_reply(interaction.output_text or "")
        if res:
            res["plate_number"] = normalize_plate(res.get("plate_number", "")) or "-"
            res["provider"] = f"Gemini ({C.GEMINI_MODEL})"
        return res
    except Exception as e:
        print("[ai] gemini vision gagal:", e, flush=True)
        return None


def analyze_event_photo(jpg_bytes: bytes, context_note: str) -> dict | None:
    """Router AI Vision otomatis: Gemini Vision diprioritaskan pada mode auto agar stabil, DeepSeek sebagai cadangan."""
    if not jpg_bytes or C.AI_PROVIDER == "off":
        return None
    if C.AI_PROVIDER == "deepseek":
        return analyze_with_deepseek(jpg_bytes, context_note)
    if C.AI_PROVIDER == "gemini":
        return analyze_with_gemini(jpg_bytes, context_note)
    if C.has_gemini():
        res = analyze_with_gemini(jpg_bytes, context_note)
        if res:
            return res
    if C.has_deepseek():
        return analyze_with_deepseek(jpg_bytes, context_note)
    return None


def _clean_vehicle_result(res: dict | None, provider: str) -> dict | None:
    if not isinstance(res, dict):
        return None
    vtype = str(res.get("vehicle_type") or "").strip()
    if vtype not in ("Motor", "Mobil", "Truk/Pick-up", "Bus", "Sepeda", "Tidak ada"):
        low = vtype.lower()
        if "motor" in low or "sepeda motor" in low:
            vtype = "Motor"
        elif "mobil" in low or "car" in low or "suv" in low or "mpv" in low:
            vtype = "Mobil"
        elif "truk" in low or "pick" in low or "truck" in low:
            vtype = "Truk/Pick-up"
        elif "bus" in low:
            vtype = "Bus"
        elif "sepeda" in low:
            vtype = "Sepeda"
        else:
            vtype = "Tidak ada" if not res.get("has_vehicle") else "Kendaraan"

    def _clean_s(val: str) -> str:
        s = str(val or "").strip()
        return "" if s.lower() in ("-", "none", "null", "n/a", "tidak jelas", "tidak ada", "unknown") else s[:48]

    plate = normalize_plate(res.get("plate_number", ""))
    brand = _clean_s(res.get("vehicle_brand", ""))
    model = _clean_s(res.get("vehicle_model", ""))
    color = _clean_s(res.get("vehicle_color", ""))
    notes = _clean_s(res.get("notes", ""))
    conf = str(res.get("confidence") or "sedang").strip().lower()
    if conf not in ("tinggi", "sedang", "rendah"):
        conf = "sedang"
    has_v = bool(res.get("has_vehicle", vtype != "Tidak ada" or bool(plate) or bool(brand)))
    return {
        "has_vehicle": has_v,
        "plate_number": plate,
        "vehicle_type": vtype if has_v else "Tidak ada",
        "vehicle_brand": brand,
        "vehicle_model": model,
        "vehicle_color": color,
        "confidence": conf,
        "notes": notes,
        "provider": provider,
    }


def analyze_vehicle_plate(jpg_bytes: bytes, context_note: str = "") -> dict | None:
    """Identifikasi khusus Plat Nomor Indonesia + Jenis/Merek/Model Mobil & Motor (DeepSeek Vision / Gemini)."""
    if not jpg_bytes or C.AI_PROVIDER == "off" or not C.has_ai_vision():
        return None
    prompt = (
        "Anda adalah ahli ANPR (pembaca plat nomor) dan pengenal merek/model mobil & motor di Indonesia. "
        f"Konteks kamera: {context_note or 'CCTV rumah'}. "
        "Periksa apakah ada kendaraan (Motor, Mobil, Truk/Pick-up, Bus, Sepeda) di gambar ini. "
        "1) Baca plat nomor Indonesia persis seperti terlihat (format kode daerah + angka + huruf, mis. 'B 1234 ABC', 'L 4567 XY'). "
        "Jika plat buram/terpotong/terlalu jauh/tidak terlihat, WAJIB kosongkan ('') dan JANGAN mengarang! "
        "2) Kenali merek (mis. Honda, Yamaha, Suzuki, Kawasaki, Vespa, Toyota, Daihatsu, Mitsubishi, Wuling, Hyundai, Isuzu) "
        "dan model spesifiknya (mis. Vario 125, Beat, Scoopy, PCX, NMAX, Aerox, Mio, Avanza, Xenia, Brio, Innova, Xpander, Sigra, Calya, Rush, Carry) berdasarkan bentuk lampu, bodi, dan gril. "
        'Balas HANYA JSON valid dengan kunci: "has_vehicle" (boolean), "plate_number", "vehicle_type" ("Motor"|"Mobil"|"Truk/Pick-up"|"Bus"|"Sepeda"|"Tidak ada"), '
        '"vehicle_brand", "vehicle_model", "vehicle_color", "confidence" ("tinggi"|"sedang"|"rendah"), "notes".'
    )

    if C.AI_PROVIDER != "deepseek" and C.has_gemini():
        try:
            from google import genai
            if _genai_client["key"] != C.GEMINI_API_KEY or _genai_client["client"] is None:
                _genai_client["key"] = C.GEMINI_API_KEY
                _genai_client["client"] = genai.Client(api_key=C.GEMINI_API_KEY)
            interaction = _genai_client["client"].interactions.create(
                model=C.GEMINI_MODEL,
                input=[
                    {"type": "text", "text": prompt},
                    {"type": "image", "data": base64.b64encode(jpg_bytes).decode("utf-8"), "mime_type": "image/jpeg"},
                ],
                response_format={"type": "text", "mime_type": "application/json", "schema": PLATE_SCHEMA},
                store=False,
            )
            parsed = _clean_vehicle_result(parse_json_reply(interaction.output_text or ""), f"Gemini ({C.GEMINI_MODEL})")
            if parsed:
                return parsed
        except Exception as e:
            print("[ai] gemini plate vision gagal:", e, flush=True)

    if C.AI_PROVIDER != "gemini" and C.has_deepseek():
        b64 = base64.b64encode(jpg_bytes).decode("utf-8")
        is_fast = C.DEEPSEEK_MODEL.endswith(":fast")
        payload = {
            "model": C.DEEPSEEK_MODEL,
            "max_tokens": 350 if is_fast else 700,
            "response_format": {"type": "json_object"},
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "high"}},
                ],
            }],
        }
        if is_fast:
            payload["thinking"] = {"type": "disabled"}
        body = _deepseek_post(payload, timeout=30.0, is_vision=True)
        if body:
            msg = (body.get("choices") or [{}])[0].get("message") or {}
            parsed = _clean_vehicle_result(parse_json_reply(msg.get("content") or ""), f"DeepSeek ({C.DEEPSEEK_MODEL})")
            if parsed:
                return parsed
    return None


def reset_vision_circuit_breaker():
    global _deepseek_vision_blocked_until
    _deepseek_vision_blocked_until = 0.0


def test_ai_providers() -> dict:
    """Uji koneksi DeepSeek (Chat/Teks) & Gemini (Vision/Teks) secara terpisah untuk diagnostik di menu Atur."""
    res = {
        "provider_mode": C.AI_PROVIDER,
        "deepseek": {"configured": C.has_deepseek(), "ok": False, "model": C.DEEPSEEK_MODEL, "base_url": C.DEEPSEEK_BASE_URL, "message": "Belum diisi"},
        "gemini": {"configured": C.has_gemini(), "ok": False, "model": C.GEMINI_MODEL, "message": "Belum diisi"},
    }
    ds_keys = _deepseek_keys()
    if ds_keys:
        ok_cnt = 0
        details = []
        for idx_k, k in enumerate(ds_keys, 1):
            payload = {
                "model": C.DEEPSEEK_MODEL,
                "max_tokens": 20,
                "messages": [{"role": "user", "content": "Balas OK saja."}],
            }
            body = _deepseek_post(payload, timeout=15.0, is_vision=False, api_key_override=k)
            if body and (body.get("choices") or []):
                ok_cnt += 1
                details.append(f"Key #{idx_k}: OK")
            else:
                details.append(f"Key #{idx_k}: Gagal")
        res["deepseek"]["ok"] = ok_cnt > 0
        res["deepseek"]["keys_active"] = ok_cnt
        res["deepseek"]["keys_total"] = len(ds_keys)
        res["deepseek"]["message"] = (
            f"{ok_cnt}/{len(ds_keys)} API Key aktif ({C.DEEPSEEK_MODEL} · Load Balance & Failover) [{', '.join(details)}]"
            if ok_cnt > 0
            else f"0/{len(ds_keys)} API Key DeepSeek aktif [{', '.join(details)}]"
        )
    if C.has_gemini():
        try:
            from google import genai
            if _genai_client["key"] != C.GEMINI_API_KEY or _genai_client["client"] is None:
                _genai_client["key"] = C.GEMINI_API_KEY
                _genai_client["client"] = genai.Client(api_key=C.GEMINI_API_KEY)
            inter = _genai_client["client"].interactions.create(
                model=C.GEMINI_MODEL,
                input="Balas OK saja.",
                store=False,
            )
            txt = (inter.output_text or "").strip()
            res["gemini"]["ok"] = bool(txt)
            res["gemini"]["message"] = f"OK ({C.GEMINI_MODEL} aktif untuk Vision foto, ANPR plat nomor & Chat)" if txt else "Respon kosong"
        except Exception as e:
            res["gemini"]["message"] = f"Gagal: {str(e)[:140]}"
    return res


def ask_security_assistant(question: str, context_summary: dict) -> dict:
    """Asisten Satpam AI interaktif: menjawab pertanyaan keamanan berbasis data kejadian & status nyata."""
    q = (question or "").strip()
    if not q:
        return {"ok": False, "answer": "Tulis pertanyaan keamanan terlebih dahulu.", "provider": ""}
    if not C.has_ai_vision():
        return {"ok": False, "answer": "AI Vision belum dikonfigurasi (isi DEEPSEEK_API_KEY atau GEMINI_API_KEY di .env).", "provider": ""}

    sys_prompt = (
        "Anda adalah Asisten Keamanan CCTV Satpam rumah pribadi berbahasa Indonesia. "
        "Jawab singkat, jelas, praktis (maksimal 6-8 kalimat atau poin ringkas), HANYA berdasarkan data sistem CCTV berikut. "
        "Jangan mengarang kejadian yang tidak ada di data. Jika ada disk hampir penuh atau kamera offline, beri saran singkat yang konkret."
    )
    user_msg = f"Data sistem CCTV saat ini:\n{json.dumps(context_summary, ensure_ascii=False)}\n\nPertanyaan pemilik rumah: {q}"

    if C.AI_PROVIDER != "gemini" and C.has_deepseek():
        is_fast = C.DEEPSEEK_MODEL.endswith(":fast")
        payload = {
            "model": C.DEEPSEEK_MODEL,
            "max_tokens": 550 if is_fast else 900,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_msg},
            ],
        }
        if is_fast:
            payload["thinking"] = {"type": "disabled"}
        body = _deepseek_post(payload, timeout=28.0)
        if body:
            txt = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            txt = txt.strip()
            if txt:
                return {"ok": True, "answer": txt, "provider": f"DeepSeek ({C.DEEPSEEK_MODEL})"}

    if C.AI_PROVIDER != "deepseek" and C.has_gemini():
        try:
            from google import genai
            if _genai_client["key"] != C.GEMINI_API_KEY or _genai_client["client"] is None:
                _genai_client["key"] = C.GEMINI_API_KEY
                _genai_client["client"] = genai.Client(api_key=C.GEMINI_API_KEY)
            interaction = _genai_client["client"].interactions.create(
                model=C.GEMINI_MODEL,
                system_instruction=sys_prompt,
                input=user_msg,
                store=False,
            )
            txt = (interaction.output_text or "").strip()
            if txt:
                return {"ok": True, "answer": txt, "provider": f"Gemini ({C.GEMINI_MODEL})"}
        except Exception as e:
            print("[ai] gemini assistant gagal:", e, flush=True)

    return {"ok": False, "answer": "Asisten AI sementara tidak merespons. Coba beberapa saat lagi.", "provider": ""}
