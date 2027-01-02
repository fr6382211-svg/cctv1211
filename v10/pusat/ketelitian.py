"""Ketelitian: penilaian Benar atau Salah dari pemilik rumah, alarm palsu yang mirip ditahan, dan nilai mingguan."""
from __future__ import annotations

import json
import sqlite3
import time

from .core import log
from .store import db


def look(frame, box) -> list[int]:
    """Gambar kecil 16x16 dari satu benda, untuk mengenali tampilan yang sama di tempat yang sama."""
    import cv2
    h, w = frame.shape[:2]
    c = frame[max(0, int(box[1] * h)):int(box[3] * h) + 1, max(0, int(box[0] * w)):int(box[2] * w) + 1]
    if min(c.shape[:2]) < 6:
        return []
    return [int(v) for v in cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (16, 16), interpolation=cv2.INTER_AREA).ravel()]


def same_look(a: list, b: list) -> float:
    """Kemiripan dua tampilan, -1 sampai 1, tidak terpengaruh terang gelapnya."""
    if len(a) != len(b) or not a:
        return 0.0
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    x = sum((p - ma) * (q - mb) for p, q in zip(a, b))
    y = (sum((p - ma) ** 2 for p in a) * sum((q - mb) ** 2 for q in b)) ** .5
    return x / y if y > 400 else 0.0


def remember(eid: str, kind: str, label: str, box, pic: list):
    """Catat tempat dan tampilan saat kejadian dibuat, supaya bisa dinilai nanti."""
    try:
        db.x("INSERT OR IGNORE INTO ratings(id,at,kind,label,box,look) VALUES(?,?,?,?,?,?)", eid, time.time(), kind, label, json.dumps([round(float(v), 4) for v in box]) if box else "", json.dumps(pic) if pic else "")
    except sqlite3.OperationalError as e:      # disk penuh tidak boleh menahan kabar kejadiannya
        log.error("Bahan penilaian belum tercatat: %s", e)


def rate(eid: str, ok: bool | None, who: str) -> dict:
    """Simpan penilaian. ok None berarti penilaiannya dibatalkan."""
    e = db.event(eid)
    if not e:
        raise ValueError("Kejadian itu sudah tidak ada")
    remember(eid, e["kind"], e["label"], None, [])
    db.x("UPDATE ratings SET ok=?,who=?,rated=? WHERE id=?", None if ok is None else int(ok), who, time.time(), eid)
    return score(7)


def tidy():
    now = time.time()
    db.x("DELETE FROM ratings WHERE (ok IS NULL AND at<?) OR at<?", now - 30 * 86400, now - 400 * 86400)


def false_before(kind: str, box, pic: list, days: int = 60) -> int:
    """Berapa kali benda yang mirip, di tempat yang sama, pernah dinilai salah. Nol bila pernah ada yang dinilai benar."""
    from .detect import iou
    bad = 0
    for r in db.q("SELECT ok,box,look FROM ratings WHERE ok IS NOT NULL AND kind=? AND at>? AND box!='' AND look!='' ORDER BY at DESC LIMIT 200", kind, time.time() - days * 86400):
        if iou(box, json.loads(r["box"])) > .5 and same_look(pic, json.loads(r["look"])) > .8:
            if r["ok"]:
                return 0
            bad += 1
    return bad


def score(days: int = 7, end: float = 0) -> dict:
    """Bagian peringatan yang dinilai benar. Hanya dari penilaian orang, jadi kosong bila belum ada yang dinilai."""
    end = end or time.time()
    r = db.one("SELECT count(*) n, coalesce(sum(ok),0) good FROM ratings WHERE ok IS NOT NULL AND at>=? AND at<?", end - days * 86400, end)
    sent = db.one("SELECT count(*) n FROM ratings WHERE at>=? AND at<?", end - days * 86400, end)["n"]
    return {"days": days, "rated": r["n"], "right": r["good"], "all": sent, "pct": round(100 * r["good"] / r["n"]) if r["n"] else None}


def line(s: dict) -> str:
    if not s["rated"]:
        return f"Nilai ketelitian {s['days']} hari: belum ada yang dinilai. Tekan Benar atau Salah di pesan kejadian."
    return f"Nilai ketelitian {s['days']} hari: {s['pct']}% benar, dari {s['rated']} kejadian yang dinilai"


def text() -> str:
    a, b = score(7), score(7, time.time() - 7 * 86400)
    out = ["🎯 " + line(a)]
    if a["rated"] and b["rated"]:
        out.append(f"Minggu sebelumnya {b['pct']}% dari {b['rated']} yang dinilai.")
    if 0 < a["rated"] < 10:
        out.append("Yang dinilai masih sedikit, jadi angkanya belum bisa dipegang.")
    worst = db.q("SELECT label,count(*) n FROM ratings WHERE ok=0 AND at>? GROUP BY label ORDER BY n DESC LIMIT 3", time.time() - 7 * 86400)
    if worst:
        out.append("Paling sering salah: " + ", ".join(f"{w['label'].lower()} {w['n']} kali" for w in worst))
    out.append("Benda yang mirip di tempat yang sama ditahan setelah kamu tekan Salah. Saat siaga atau di zona bahaya baru ditahan setelah dua kali.")
    return "\n".join(out)
