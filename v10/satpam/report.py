"""Laporan harian: satu PDF berisi ringkasan, grafik per jam, dan foto penting, ditambah video kilat sehari."""
from __future__ import annotations

import io
import pathlib
import shutil
import threading
import time

from . import ai, alerts
from .camera import reader
from .core import DATA, TMP, cfg, find_tool, log, run
from .record import media_path
from .store import db

REPORTS = DATA / "laporan"
FRAMES = DATA / "kilat"


def _day(ts: float) -> float:
    t = time.localtime(ts)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def stats(start: float, end: float) -> dict:
    ev = [e for e in db.events(limit=500, start=start, end=end) if e["kind"] != "sistem"]
    n = {r["kind"]: r["n"] for r in db.q("SELECT kind,count(*) n FROM events WHERE start>=? AND start<? GROUP BY kind", start, end)}
    hours = [0] * 24
    for r in db.q("SELECT start FROM events WHERE start>=? AND start<? AND kind!='sistem'", start, end):
        hours[time.localtime(r["start"]).tm_hour] += 1
    rec = db.one("SELECT coalesce(sum(seconds),0) s FROM recordings WHERE start>=? AND start<?", start, end)["s"]
    return {"counts": n, "hours": hours, "events": ev, "recorded": rec, "important": [e for e in ev if e["level"] != "normal"],
            "lost": n.get("sistem", 0) and db.one("SELECT count(*) n FROM events WHERE kind='sistem' AND label='Kamera terputus' AND start>=? AND start<?", start, end)["n"]}


def summary(s: dict, start: float) -> str:
    c = s["counts"]
    lines = [f"📋 Laporan {time.strftime('%d/%m/%Y', time.localtime(start))} · {cfg.camera_name}",
             f"Orang {c.get('orang', 0)}, kendaraan {c.get('kendaraan', 0)}, hewan {c.get('hewan', 0)}, gerakan lain {c.get('gerakan', 0)}.",
             f"Perlu perhatian: {len(s['important'])} kejadian." if s["important"] else "Tidak ada kejadian mencurigakan.",
             f"Terekam {s['recorded'] / 3600:.1f} jam." + (f" Kamera terputus {s['lost']} kali." if s["lost"] else "")]
    return "\n".join(lines)


def build(start: float, end: float) -> tuple[pathlib.Path, str]:
    from PIL import Image, ImageDraw, ImageFont
    s = stats(start, end)
    text = summary(s, start)

    def font(size):
        try:
            return ImageFont.load_default(size)
        except TypeError:
            return ImageFont.load_default()
    W, H, M = 1240, 1754, 80
    pages = []

    def page():
        im = Image.new("RGB", (W, H), "white")
        pages.append(im)
        return im, ImageDraw.Draw(im)
    im, d = page()
    d.text((M, 70), "Laporan CCTV", fill="#111", font=font(54))
    d.text((M, 142), f"{time.strftime('%d/%m/%Y', time.localtime(start))}  ·  {cfg.camera_name}".replace("·", "-"), fill="#555", font=font(28))
    y = 220
    for i, (k, lab) in enumerate((("orang", "Orang"), ("kendaraan", "Kendaraan"), ("hewan", "Hewan"), ("gerakan", "Gerakan lain"))):
        x = M + i * 272
        d.rounded_rectangle((x, y, x + 252, y + 130), 14, fill="#f1f4f6")
        d.text((x + 20, y + 16), str(s["counts"].get(k, 0)), fill="#111", font=font(52))
        d.text((x + 20, y + 84), lab, fill="#555", font=font(24))
    y = 390
    d.text((M, y), f"Terekam {s['recorded'] / 3600:.1f} jam. Perlu perhatian: {len(s['important'])} kejadian. Kamera terputus: {s['lost']} kali.", fill="#111", font=font(26))
    y += 60
    d.text((M, y), "Kejadian per jam", fill="#111", font=font(28))
    top, base, hi = y + 50, y + 250, max(1, *s["hours"])
    for h, n in enumerate(s["hours"]):
        x = M + h * 45
        if n:
            d.rectangle((x, base - int((base - top - 24) * n / hi), x + 34, base), fill="#0f766e")
            d.text((x + 4, base - int((base - top - 24) * n / hi) - 24), str(n), fill="#333", font=font(18))
        d.text((x + 4, base + 8), f"{h:02d}", fill="#777", font=font(18))
    d.line((M, base, W - M, base), fill="#bbb")
    y = base + 60
    if ai.ready() and s["events"]:
        note = ai.ask(f"Kejadian CCTV:\n{ai.events_text((time.time() - start) / 3600)}", "Tulis ringkasan keamanan 2 sampai 3 kalimat bahasa Indonesia, hanya dari data ini, tanpa format.", 400)
        for line in _wrap(d, note[:600].encode("latin-1", "ignore").decode("latin-1"), font(24), W - 2 * M)[:6]:
            d.text((M, y), line, fill="#333", font=font(24))
            y += 34
        y += 20
    d.text((M, y), "Foto kejadian" + (" penting" if s["important"] else ""), fill="#111", font=font(28))
    y += 50
    col = 0
    for e in (s["important"] or s["events"])[:18]:
        p = media_path(e["photo"])
        if not p:
            continue
        try:
            ph = Image.open(p).convert("RGB")
            ph.thumbnail((525, 300))
        except OSError:
            continue
        if y + 360 > H - 40:
            im, d = page()
            y, col = 70, 0
        x = M + col * 555
        im.paste(ph, (x, y))
        d.text((x, y + 302), f"{time.strftime('%H:%M', time.localtime(e['start']))}  {e['who'] or e['label']}  {', '.join(e['reasons'])}"[:58], fill="#333", font=font(20))
        col += 1
        if col == 2:
            col, y = 0, y + 350
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"laporan-{time.strftime('%Y-%m-%d', time.localtime(start))}.pdf"
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    out.write_bytes(buf.getvalue())
    return out, text


def _wrap(d, text, font, width) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        t = f"{cur} {w}".strip()
        if d.textlength(t, font=font) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + [cur] if cur else lines


def flash_video(day: str) -> pathlib.Path | None:
    """Video kilat: satu gambar per menit selama sehari menjadi sekitar satu menit video."""
    src = FRAMES / day
    files = sorted(src.glob("*.jpg")) if src.is_dir() else []
    if len(files) < 30:
        return None
    lst, out = TMP / f"kilat-{day}.txt", REPORTS / f"kilat-{day}.mp4"
    REPORTS.mkdir(parents=True, exist_ok=True)
    lst.write_text("".join(f"file '{p.as_posix()}'\nduration 0.0417\n" for p in files), encoding="utf-8")
    r = run([find_tool("ffmpeg"), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-vf", "scale=640:-2,fps=24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], timeout=600)
    lst.unlink(missing_ok=True)
    return out if r.returncode == 0 else None


def send_daily():
    end = _day(time.time())
    start = _day(end - 3600 * 12)
    pdf, text = build(start, end)
    alerts.send(text, pdf, "document", level="laporan")
    day = time.strftime("%Y-%m-%d", time.localtime(start))
    v = flash_video(day)
    if v:
        alerts.send(f"🎞 Sehari dalam satu menit, {day}", v, "video", level="laporan")
    shutil.rmtree(FRAMES / day, ignore_errors=True)


def send_today():
    start = _day(time.time())
    pdf, text = build(start, time.time())
    alerts.send(text, pdf, "document", level="laporan")


def loop(stop: threading.Event):
    last_frame = 0.0
    while not stop.wait(10):
        now = time.time()
        if now - last_frame >= 60 and reader.online() and cfg.mode != "privasi":
            last_frame = now
            d = FRAMES / time.strftime("%Y-%m-%d")
            d.mkdir(parents=True, exist_ok=True)
            (d / time.strftime("%H-%M.jpg")).write_bytes(reader.jpeg(640))
        today = time.strftime("%Y-%m-%d")
        if cfg.daily_report and cfg.report_time and db.meta("report") != today:
            # Laptop yang baru dinyalakan siang tetap mengirim laporan pagi.
            due = time.mktime(time.strptime(f"{today} {cfg.report_time}", "%Y-%m-%d %H:%M"))
            if due <= now < due + 8 * 3600:
                db.set_meta("report", today)
                try:
                    send_daily()
                except Exception:
                    log.exception("Laporan harian gagal")
        for p in list(REPORTS.glob("*")) if REPORTS.is_dir() and time.localtime().tm_min == 0 else []:
            if now - p.stat().st_mtime > 60 * 86400:
                p.unlink(missing_ok=True)
        for p in FRAMES.iterdir() if FRAMES.is_dir() and time.localtime().tm_min == 0 else []:
            if p.is_dir() and now - p.stat().st_mtime > 4 * 86400:
                shutil.rmtree(p, ignore_errors=True)
