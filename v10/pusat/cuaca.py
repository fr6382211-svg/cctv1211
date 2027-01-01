"""Cuaca (Open-Meteo) dan gempa (BMKG). Hanya berjalan setelah pemilik menulis nama kotanya."""
from __future__ import annotations

import calendar
import json
import math
import re
import threading
import time
import urllib.parse

from . import alerts
from .core import cfg, log, mask
from .store import db

WMO = {0: "Cerah", 1: "Cerah", 2: "Berawan sebagian", 3: "Berawan", 45: "Kabut", 48: "Kabut", 51: "Gerimis", 53: "Gerimis", 55: "Gerimis lebat", 61: "Hujan ringan", 63: "Hujan", 65: "Hujan lebat",
       80: "Hujan ringan", 81: "Hujan", 82: "Hujan sangat lebat", 95: "Hujan petir", 96: "Hujan petir", 97: "Hujan petir lebat", 99: "Hujan petir lebat"}
QUAKES = (("https://www.bmkg.go.id/publik/gempa", "https://data.bmkg.go.id/DataMKG/TEWS/autogempa.json"),
          ("https://www.bmkg.go.id/publik/gempa/dirasakan", "https://data.bmkg.go.id/DataMKG/TEWS/gempadirasakan.json"))
state: dict = {"place": "", "now": None, "today": None, "quakes": [], "error": "", "at": 0.0}


def _get(url: str) -> dict:
    return json.loads(alerts.http(url, timeout=15))


def locate() -> tuple[float, float] | None:
    """Koordinat kota, dicari sekali lalu disimpan."""
    city = cfg.city.strip()
    if not city:
        return None
    try:
        saved = json.loads(db.meta("lokasi") or "{}")
    except ValueError:
        saved = {}
    if saved.get("city") != city:
        found = (_get("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": city, "count": 1, "language": "id", "countryCode": "ID"})).get("results") or [None])[0]
        if not found:
            raise ValueError(f"Kota {city} tidak ditemukan. Coba nama kabupaten atau kota terdekat.")
        saved = {"city": city, "lat": found["latitude"], "lon": found["longitude"], "place": ", ".join(x for x in (found.get("name"), found.get("admin1")) if x)}
        db.set_meta("lokasi", json.dumps(saved))
    state["place"] = saved["place"]
    return saved["lat"], saved["lon"]


def weather(lat: float, lon: float):
    d = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({"latitude": round(lat, 2), "longitude": round(lon, 2), "timezone": "auto", "forecast_days": 1,
             "current": "temperature_2m,precipitation,weather_code,wind_gusts_10m", "daily": "precipitation_sum,precipitation_probability_max,wind_gusts_10m_max,weather_code"}))
    c, t = d["current"], {k: v[0] for k, v in d["daily"].items()}
    num = lambda v: v or 0
    state.update(now={"temp": c["temperature_2m"], "text": WMO.get(c["weather_code"], "Tidak diketahui"), "rain": num(c["precipitation"]), "gust": num(c["wind_gusts_10m"])},
                 today={"rain": num(t["precipitation_sum"]), "chance": num(t["precipitation_probability_max"]), "gust": num(t["wind_gusts_10m_max"]), "text": WMO.get(t["weather_code"], "")}, at=time.time())
    day = time.strftime("%Y-%m-%d")
    why = [x for x in (f"hujan sekitar {state['today']['rain']:.0f} mm" if state["today"]["rain"] >= 50 else "", f"angin sampai {state['today']['gust']:.0f} km/jam" if state["today"]["gust"] >= 60 else "") if x]
    if cfg.weather_alert and why and db.meta("cuaca_kabar") != day:
        db.set_meta("cuaca_kabar", day)
        db.add_event("sistem", "Cuaca buruk: " + " dan ".join(why), "waspada", ["cuaca"])
        alerts.send(f"🌧 Perkiraan hari ini di {state['place']}: {' dan '.join(why)}. Waspada genangan dan barang di luar.\nSumber: Open-Meteo", level="waspada")


def parse_quakes(raw) -> list[dict]:
    """Ambil gempa dari bentuk mana pun yang dipakai BMKG: satu atau daftar, koordinat sebaris atau di dalam point."""
    while isinstance(raw, dict) and "Magnitude" not in raw:
        raw = next((raw[k] for k in ("Infogempa", "infogempa", "gempa", "data") if k in raw), [])
    out = []
    for g in [raw] if isinstance(raw, dict) else raw:
        try:
            p = str(g.get("Coordinates") or (g.get("point") or {}).get("coordinates"))
            a, b = (float(x) for x in p.split(",")[:2])
            lat, lon = (b, a) if abs(a) > 60 else (a, b)   # Indonesia: bujur selalu di atas 90
            m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$", str(g["DateTime"]).strip())
            at = calendar.timegm(time.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M:%S"))
            if m[3] and m[3] != "Z":
                z = m[3].replace(":", "")
                at -= (1 if z[0] == "+" else -1) * (int(z[1:3]) * 3600 + int(z[3:5]) * 60)
            out.append({"at": at, "mag": float(str(g["Magnitude"]).split()[0]), "lat": lat, "lon": lon, "depth": str(g.get("Kedalaman", "")), "area": str(g.get("Wilayah", ""))[:160],
                        "potential": str(g.get("Potensi", ""))[:160], "felt": str(g.get("Dirasakan", ""))[:200]})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def distance(lat1, lon1, lat2, lon2) -> float:
    a, b, c, d = map(math.radians, (lat1, lon1, lat2, lon2))
    return 12742 * math.asin(math.sqrt(math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2))


def quakes(lat: float, lon: float):
    found = {}
    for urls in QUAKES:
        for n, url in enumerate(urls):
            try:
                got = parse_quakes(_get(url))
                if not got:
                    raise ValueError("format data BMKG berubah")
                found.update({(q["at"], round(q["lat"]), round(q["lon"])): q for q in got})
                break
            except Exception:
                if n == len(urls) - 1:
                    raise
    rows = sorted(found.values(), key=lambda q: -q["at"])
    for q in rows:
        q["km"] = round(distance(lat, lon, q["lat"], q["lon"]))
    state["quakes"] = [q for q in rows if q["km"] <= max(cfg.quake_km, 300)][:5]
    told = float(db.meta("gempa_kabar") or 0)
    for q in reversed(rows):
        wave = "tsunami" in q["potential"].lower() and "tidak" not in q["potential"].lower()
        if cfg.quake_km and q["at"] > told and time.time() - q["at"] < 3600 and (q["km"] <= cfg.quake_km or (wave and q["km"] <= 1500)):
            db.set_meta("gempa_kabar", str(q["at"]))
            db.add_event("sistem", f"Gempa M{q['mag']:g}, {q['km']} km dari rumah", "bahaya" if wave or (q["mag"] >= 5 and q["km"] <= 100) else "waspada", ["gempa"] + (["tsunami"] if wave else []))
            alerts.send(f"{'🌊 PERINGATAN TSUNAMI' if wave else '🌏 Gempa'} M{q['mag']:g}, {q['km']} km dari {state['place']}\n{q['area']}\nKedalaman {q['depth']}, {time.strftime('%d/%m %H:%M', time.localtime(q['at']))}\n{q['potential'] or q['felt']}\nSumber: BMKG. Ikuti arahan resmi.", level="bahaya")


def text() -> str:
    if not cfg.city:
        return "Kota rumah belum diisi. Ketik /kota lalu nama kotanya, contoh: /kota Bandung"
    if not state["now"]:
        return f"Cuaca {cfg.city} sedang diambil." + (f"\nKendala: {state['error']}" if state["error"] else "")
    n, t = state["now"], state["today"]
    lines = [f"🌦 {state['place']}: {n['text']}, {n['temp']:g}°C", f"Hari ini: peluang hujan {t['chance']:g}%, sekitar {t['rain']:g} mm, angin sampai {t['gust']:g} km/jam"]
    lines += [f"🌏 Gempa M{q['mag']:g}, {q['km']} km, {time.strftime('%d/%m %H:%M', time.localtime(q['at']))}" for q in state["quakes"][:3]] or ["🌏 Tidak ada gempa terbaru di sekitar rumah"]
    return "\n".join(lines + ["Sumber: Open-Meteo dan BMKG"])


wake = threading.Event()


def refresh(everything: bool = True):
    place = locate()
    if not place:
        state.update(place="", now=None, today=None, quakes=[], error="")
        return
    errors = []
    for fn in (weather, quakes) if everything else (quakes,):
        try:
            fn(*place)
        except Exception as e:
            errors.append(f"{'Cuaca' if fn is weather else 'Gempa'}: {mask(e)[:100]}")
    state["error"] = "; ".join(errors)


def loop(stop: threading.Event):
    last, city = 0.0, None
    while not stop.is_set():
        full = time.time() - last > 1800 or city != cfg.city
        try:
            refresh(full)
            if full:
                last, city = time.time(), cfg.city
        except Exception as e:
            state["error"] = mask(e)[:160]
            city = cfg.city
            last = time.time()
            log.info("Cuaca belum bisa diambil: %s", state["error"])
        wake.wait(120)
        wake.clear()
