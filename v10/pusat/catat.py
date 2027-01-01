"""Mencatat kejadian yang tidak berasal dari pelacakan orang: suara, paket, dan pintu."""
from __future__ import annotations

import threading
import time

from . import alasan, alerts, ketelitian
from . import profile
from .core import MEDIA, atomic_write, blur_zones, cfg, log
from .record import recorder
from .store import db


def rating(eid: str, level: str) -> list:
    """Baris tombol penilaian. Kejadian penting sekaligus masuk ke penanganan."""
    way = "nilai" if level == "normal" else "inc"
    return [("✅ Benar", f"{way}:benar:{eid}"), ("❌ Salah", f"{way}:palsu:{eid}")]


def card(e: dict, before: str = "", note: str = "") -> dict:
    """Isi kejadian yang sudah dipilah, untuk pesan Discord yang rapi."""
    x = alasan.explain(e)
    p = e.get("profile") or {}
    rows = [["Terlihat", x["seen"]], ["Keyakinan", x["sure"]], ["Skor ancaman", f"{p['score']}/100" if e["kind"] == "orang" and p.get("score") is not None else ""], ["Plat", e.get("plate") or ""],
            ["Kenapa penting" if e["level"] != "normal" else "Catatan", "\n".join("• " + w for w in x["why"][:6])]]
    rows += [[f"Orang {n}" + (f" ({o['who']})" if o.get("who") else ""), profile.describe(o)] for n, o in enumerate(p.get("others") or [], 2)]
    return {"title": before + (e.get("who") or e["label"]), "rows": [r for r in rows if r[1]], "note": note, "at": e["start"]}


def picture(frame, box=None) -> bytes:
    import cv2
    img = blur_zones(frame).copy()
    if box:
        h, w = img.shape[:2]
        cv2.rectangle(img, (int(box[0] * w), int(box[1] * h)), (int(box[2] * w), int(box[3] * h)), (0, 200, 255), 3)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 84])[1].tobytes()


def event(kind: str, label: str, level: str, reasons: list, text: str, frame=None, box=None, buttons: list | None = None, at: float = 0, tell: bool = True, who: str = "") -> str:
    """Simpan kejadian beserta foto, kirim pesannya, lalu potong klipnya dari rekaman."""
    at = at or time.time()
    eid = db.add_event(kind, label, level, reasons, start=at, who=who)
    rel = ""
    if frame is not None:
        rel = f"{time.strftime('%Y-%m', time.localtime(at))}/{eid}.jpg"
        atomic_write(MEDIA / rel, picture(frame, box))
    db.set_event(eid, end=at + 2, photo=rel)
    ketelitian.remember(eid, kind, label, box, ketelitian.look(frame, box) if frame is not None and box else [])
    if tell:
        alerts.send(f"{text}\n{time.strftime('%d/%m %H:%M:%S', time.localtime(at))} · {cfg.camera_name}", MEDIA / rel if rel else "", "photo" if rel else "", level,
                    [rating(eid, level), *(buttons or []), [("🎬 Klip", f"clip:{eid}"), ("📷 Foto sekarang", "photo")], [("☰ Menu", "menu")]], card={"title": label, "rows": [["Terlihat", text.lstrip("📦🔊🚪⚠️🚨 ")], *([["Kenapa penting", "\n".join("• " + alasan.why(r) for r in reasons)]] if reasons else [])], "note": "", "at": at})
    t = threading.Timer(14, _clip, (eid, at))
    t.daemon = True
    t.start()
    return eid


def _clip(eid: str, at: float):
    try:
        rel = f"{time.strftime('%Y-%m', time.localtime(at))}/{eid}.mp4"
        if cfg.mode != "privasi" and db.event(eid) and recorder.clip(at - 6, at + 9, MEDIA / rel):
            db.set_event(eid, clip=rel)
    except Exception:
        log.exception("Klip kejadian gagal")
