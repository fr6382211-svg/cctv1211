"""Wawasan: pola kejadian beberapa hari terakhir untuk halaman statistik."""
from __future__ import annotations

import time

from . import ketelitian, report
from .store import db

KINDS = ("orang", "kendaraan", "hewan")


def _count(a: float, b: float) -> dict:
    n = {r["kind"]: r["n"] for r in db.q("SELECT kind,count(*) n FROM events WHERE start>=? AND start<? AND kind!='sistem' GROUP BY kind", a, b)}
    hot = db.one("SELECT count(*) n FROM events WHERE start>=? AND start<? AND kind!='sistem' AND level!='normal'", a, b)["n"]
    return {**{k: n.get(k, 0) for k in KINDS}, "lain": sum(v for k, v in n.items() if k not in KINDS), "penting": hot}


def view(days: int = 7) -> dict:
    now = time.time()
    today = report._day(now)
    starts = [report._day(today - i * 86400 + 43200) for i in range(days - 1, -1, -1)]      # lewat tengah hari supaya pergantian jam tidak menggeser harinya
    grid = [[0] * 24 for _ in range(7)]
    for r in db.q("SELECT start FROM events WHERE start>=? AND kind!='sistem'", starts[0]):
        t = time.localtime(r["start"])
        grid[t.tm_wday][t.tm_hour] += 1
    rows = [{"start": a, **_count(a, starts[i + 1] if i + 1 < days else now + 1)} for i, a in enumerate(starts)]
    prev = starts[0] - days * 86400
    first = db.one("SELECT min(start) t FROM events WHERE kind!='sistem'")["t"]
    return {"days": days, "rows": rows, "total": _count(starts[0], now + 1), "before": _count(prev, now - days * 86400) if first and first < prev + 86400 else None, "grid": grid,
            "people": db.q("SELECT who name,count(*) n,max(start) last FROM events WHERE start>=? AND kind='orang' AND who!='' GROUP BY who ORDER BY n DESC LIMIT 6", starts[0]),
            "plates": db.q("SELECT e.plate name,coalesce(p.owner,'') owner,count(*) n,max(e.start) last FROM events e LEFT JOIN plates p ON p.plate=e.plate WHERE e.start>=? AND e.plate!='' GROUP BY e.plate ORDER BY n DESC LIMIT 6", starts[0]),
            "accuracy": ketelitian.score(days)}
