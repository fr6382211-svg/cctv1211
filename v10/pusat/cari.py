"""Mencari kejadian dari ciri atau kalimat, misalnya: baju merah topi, atau motor merah kemarin sore."""
from __future__ import annotations

import re
import time

from . import kalimat
from .profile import describe
from .store import db

SKIP = {"yang", "dan", "pakai", "memakai", "dengan", "siapa", "ada", "di", "ke", "cari", "carikan", "warna", "berwarna", "berbaju", "seorang", "itu", "ini", "apa", "saja", "aja", "pada", "waktu", "saat", "dari", "hari", "jam", "pukul",
        "tampilkan", "lihat", "tunjukkan", "datang", "lewat", "muncul", "terlihat", "kejadian", "sampai", "atau", "semua", "kapan", "apakah", "adakah", "tolong", "sedang", "sambil", "sebuah", "se", "nya", "kah", "sih", "dong", "oleh", "untuk", "rumah", "depan", "kamera", "cctv"}
SAME = {"kaos": "baju", "kemeja": "baju", "helem": "helm", "abu": "abu-abu", "tua": "lansia", "kakek": "lansia", "nenek": "lansia", "bocah": "anak", "manjat": "memanjat", "intip": "mengintip", "pink": "merah muda", "coklat": "cokelat", "orange": "oranye", "jingga": "oranye",
        "sepeda-motor": "motor", "honda": "motor", "truck": "truk", "lari": "berlari", "ransel": "tas", "pecah": "kaca pecah", "teriak": "teriakan"}
COLORS = {"hitam", "putih", "abu-abu", "gelap", "krem", "merah", "oranye", "cokelat", "kuning", "hijau", "biru", "ungu", "merah muda", "biru muda"}
RIDES = {"motor", "mobil", "sepeda", "bus", "truk", "kendaraan"}


def text_of(e: dict) -> str:
    p = e["profile"] or {}
    return " ".join([e["label"], e["who"], e["plate"], " ".join(e["reasons"]), describe(p), *(f"{o.get('who', '')} {describe(o)}" for o in p.get("others", [])), e["note"]]).lower()


def words(rest: list[str]) -> list[str]:
    return [SAME.get(w, w) for w in rest if w not in SKIP]


def phrases(ws: list[str]) -> list[str]:
    """Warna harus menempel pada bendanya: 'baju merah' tidak cocok dengan celana merah."""
    out, i, ride = [], 0, False
    while i < len(ws):
        if ws[i] in ("merah", "biru") and i + 1 < len(ws) and ws[i + 1] == "muda":
            ws[i:i + 2] = [ws[i] + " muda"]
        if ws[i] in ("baju", "celana", "lengan") and i + 1 < len(ws):
            if ws[i + 1] in ("merah", "biru") and i + 2 < len(ws) and ws[i + 2] == "muda":
                ws[i + 1:i + 3] = [ws[i + 1] + " muda"]
            out.append(f"{ws[i]} {ws[i + 1]}")
            i += 2
            continue
        out.append(f"warna {ws[i]}" if ride and ws[i] in COLORS else ws[i])
        ride = ws[i] in RIDES
        i += 1
    return out


def _run(f: dict, ps: list[str], limit: int, before: float) -> list[dict]:
    out, edge = [], min(x for x in (before or 9e12, f["end"] or 9e12, time.time() + 60))
    plate = lambda e: re.sub(r"\W", "", e["plate"]).upper()
    while len(out) < limit:
        rows = db.events(500, before=edge, kind=f["kind"], level="penting" if f["level"] else "", start=f["start"])
        for e in rows:
            if e["kind"] == "sistem" or (f["level"] == "bahaya" and e["level"] != "bahaya") or (f["stranger"] and e["who"]) or (f["plate"] and f["plate"] not in plate(e)) or not kalimat.matches_hour(e["start"], f["hours"]):
                continue
            text = text_of(e) if ps else ""
            if all(re.search(rf"(?<![a-z]){re.escape(p)}", text) for p in ps):
                out.append(e)
        if len(rows) < 500:
            break
        edge = rows[-1]["start"]
    return out[:limit]


def _filtered(f: dict, ws: list[str]) -> bool:
    return bool(ws or f["start"] or f["hours"] or f["kind"] or f["level"] or f["stranger"] or f["plate"])


def _say(f: dict, ps: list[str]) -> str:
    who = ["orang tidak dikenal"] if f["stranger"] else [f["kind"]] if f["kind"] else []
    return ", ".join(x for x in [*who, *ps, *([f"plat {f['plate']}"] if f["plate"] else []), *([{"bahaya": "bahaya", "penting": "perlu perhatian"}[f["level"]]] if f["level"] else []), *f["say"]] if x)


def find(q: str, limit: int = 30, before: float = 0, smart: bool = False) -> tuple[list[dict], str]:
    """(kejadian, arti kalimatnya). smart: tanya layanan AI bila aturan biasa tidak menemukan apa pun."""
    f = kalimat.parse(q)
    ps = phrases(words(f["rest"]))
    if not _filtered(f, ps):
        return [], ""
    got = _run(f, ps, limit, before)
    if not got and any(p.startswith("warna ") for p in ps):   # orang yang naik motor: warna motornya tidak tercatat
        loose = [p.removeprefix("warna ") for p in ps]
        got, ps = _run(f, loose, limit, before), loose
    if not got and smart and not before and (g := kalimat.ask_ai(q)):
        p2 = phrases(words(g["rest"]))
        if _filtered(g, p2) and (alt := _run(g, p2, limit, before)):
            return alt, _say(g, p2)
    return got, _say(f, ps)


def search(q: str, limit: int = 30, before: float = 0) -> list[dict]:
    return find(q, limit, before)[0]
