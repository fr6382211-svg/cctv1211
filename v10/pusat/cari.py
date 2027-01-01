"""Mencari kejadian dari ciri orangnya, misalnya: baju merah topi."""
from __future__ import annotations

import re
import time

from .profile import describe
from .store import db

SKIP = {"yang", "dan", "pakai", "memakai", "dengan", "orang", "siapa", "ada", "di", "ke", "cari", "warna", "berbaju", "seorang", "itu", "ini"}
SAME = {"kaos": "baju", "kemeja": "baju", "helem": "helm", "abu": "abu-abu", "tua": "lansia", "kakek": "lansia", "nenek": "lansia", "bocah": "anak", "manjat": "memanjat", "intip": "mengintip", "pendek": "pendek", "pink": "merah muda", "coklat": "cokelat", "orange": "oranye"}


def text_of(e: dict) -> str:
    p = e["profile"] or {}
    return " ".join([e["label"], e["who"], e["plate"], " ".join(e["reasons"]), describe(p), *(describe(o) for o in p.get("others", [])), e["note"]]).lower()


def words(q: str) -> list[str]:
    found = re.findall(r"[a-z0-9-]+", q.lower())
    return [SAME.get(w, w) for w in found if w not in SKIP] or (["orang"] if "orang" in found else [])


def search(q: str, limit: int = 30, before: float = 0) -> list[dict]:
    """Semua kata harus ada. Warna harus menempel pada pakaiannya, jadi 'baju merah' tidak cocok dengan celana merah."""
    ws = words(q)
    if not ws:
        return []
    pairs, i = [], 0
    while i < len(ws):
        if ws[i] in ("baju", "celana", "lengan", "warna") and i + 1 < len(ws):
            pairs.append(f"{ws[i]} {ws[i + 1]}")
            i += 2
        else:
            pairs.append(ws[i])
            i += 1
    out, edge = [], before or time.time() + 60
    while len(out) < limit:
        rows = db.events(500, before=edge)
        if not rows:
            break
        edge = rows[-1]["start"]
        out += [e for e in rows if e["kind"] != "sistem" and all(re.search(rf"(?<![a-z]){re.escape(p)}", text_of(e)) for p in pairs)]
        if len(rows) < 500:
            break
    return out[:limit]
