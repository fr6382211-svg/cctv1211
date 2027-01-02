"""Laporan harian: satu PDF berisi ringkasan, grafik per jam, dan foto penting, ditambah video kilat sehari."""
from __future__ import annotations

import io
import math
import pathlib
import shutil
import threading
import time

from . import ai, alerts, ketelitian, pagi, ramai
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
    return {"counts": n, "hours": hours, "events": ev, "recorded": rec, "important": [e for e in db.events(limit=500, start=start, end=end, level="penting") if e["kind"] != "sistem"],
            "lost": n.get("sistem", 0) and db.one("SELECT count(*) n FROM events WHERE kind='sistem' AND label='Kamera terputus' AND start>=? AND start<?", start, end)["n"]}


def summary(s: dict, start: float, title: str = "") -> str:
    c, acc = s["counts"], ketelitian.score(7)
    lines = [f"📋 Laporan {title or time.strftime('%d/%m/%Y', time.localtime(start))} · {cfg.camera_name}",
             f"Orang {c.get('orang', 0)}, kendaraan {c.get('kendaraan', 0)}, hewan {c.get('hewan', 0)}, gerakan lain {c.get('gerakan', 0)}.",
             f"Perlu perhatian: {len(s['important'])} kejadian." if s["important"] else "Tidak ada kejadian mencurigakan.",
             *([ketelitian.line(acc)] if acc["rated"] >= 10 else []),
             f"Terekam {s['recorded'] / 3600:.1f} jam." + (f" Kamera terputus {s['lost']} kali." if s["lost"] else "")]
    return "\n".join(lines)


INK, DIM, FAINT, BRAND, AMBER, RED, TILE = "#161b28", "#5b6478", "#a3abbd", "#2f5fd0", "#d98a13", "#c8372d", "#f1f4fa"


def _font(size: int, weight: int = 500):
    from PIL import ImageFont
    key = (size, weight)
    if key not in _fonts:
        try:
            f = ImageFont.truetype(str(pathlib.Path(__file__).parent / "web" / "huruf.ttf"), size)
            f.set_variation_by_axes([weight])
        except (OSError, NotImplementedError, AttributeError):
            try:
                f = ImageFont.load_default(size)
            except TypeError:
                f = ImageFont.load_default()
        _fonts[key] = f
    return _fonts[key]


_fonts: dict = {}


def versus(now: float, before: float, any_before: bool) -> tuple[str, int]:
    """Perbandingan dengan periode sebelumnya: kalimat dan arahnya."""
    if not any_before:
        return "belum ada pembanding", 0
    if now == before:
        return "sama seperti sebelumnya", 0
    return f"{'naik' if now > before else 'turun'} {abs(round(now - before))} dari {round(before)}", 1 if now > before else -1


def _bars(d, x: int, y: int, w: int, h: int, values: list, hot: list, labels: list):
    """Batang per jam atau per hari. Bagian kuning adalah yang perlu perhatian."""
    hi, step = max(1, *values), w / len(values)
    base = y + h
    for n, v in enumerate(values):
        left, right = x + n * step + step * .14, x + (n + 1) * step - step * .14
        tall = (h - 34) * v / hi
        if v:
            d.rounded_rectangle((left, base - max(4, tall), right, base), 5, fill=BRAND)
            if hot[n]:
                d.rounded_rectangle((left, base - max(4, (h - 34) * hot[n] / hi), right, base), 5, fill=AMBER)
            d.text(((left + right) / 2, base - tall - 6), str(v), fill=INK, font=_font(18, 600), anchor="ms")
        if labels[n]:
            d.text(((left + right) / 2, base + 10), labels[n], fill=DIM, font=_font(18), anchor="mt")
    d.line((x, base, x + w, base), fill="#cfd5e2", width=2)


def build(start: float, end: float, period: str = "") -> tuple[pathlib.Path, str]:
    from PIL import Image, ImageDraw
    s = stats(start, end)
    gap = max(1, math.ceil((end - start) / 86400 - .05)) * 86400
    old = stats(start - gap, end - gap)
    any_old = bool(old["events"] or old["recorded"])
    span = f"{time.strftime('%d/%m', time.localtime(start))} sampai {time.strftime('%d/%m/%Y', time.localtime(end - 1))}" if period else time.strftime("%d/%m/%Y", time.localtime(start))
    text = summary(s, start, f"{period} {span}" if period else "")
    if any_old:
        total = lambda x: sum(v for k, v in x["counts"].items() if k not in ("sistem", "gerakan"))
        text += f"\nDibanding {'periode' if period else 'hari'} sebelumnya: kejadian {versus(total(s), total(old), True)[0]}."
    font = _font
    W, H, M = 1240, 1754, 80
    pages = []

    def page():
        im = Image.new("RGB", (W, H), "white")
        pages.append(im)
        d = ImageDraw.Draw(im)
        if len(pages) > 1:
            d.text((W - M, H - 34), f"Halaman {len(pages)}", fill=FAINT, font=font(18), anchor="rs")
        return im, d
    im, d = page()
    d.rectangle((0, 0, W, 196), fill="#0e1320")
    d.text((M, 52), f"Laporan {period or 'harian'}", fill="white", font=font(54, 750))
    d.text((M, 126), f"{span}   {cfg.camera_name}".encode("latin-1", "ignore").decode("latin-1"), fill="#aab6d0", font=font(26))
    hot = [0] * 24
    for e in s["important"]:
        hot[time.localtime(e["start"]).tm_hour] += 1
    y = 232
    tiles = [("Orang", s["counts"].get("orang", 0), old["counts"].get("orang", 0)), ("Kendaraan", s["counts"].get("kendaraan", 0), old["counts"].get("kendaraan", 0)),
             ("Hewan", s["counts"].get("hewan", 0), old["counts"].get("hewan", 0)), ("Perlu perhatian", len(s["important"]), len(old["important"]))]
    for i, (lab, n, o) in enumerate(tiles):
        x = M + i * 272
        bad = lab == "Perlu perhatian" and n
        d.rounded_rectangle((x, y, x + 256, y + 158), 16, fill="#fdf1de" if bad else TILE)
        d.text((x + 20, y + 16), lab, fill=DIM, font=font(23))
        d.text((x + 20, y + 42), str(n), fill="#8a5200" if bad else INK, font=font(56, 750))
        d.text((x + 20, y + 122), versus(n, o, any_old)[0], fill=DIM, font=font(18))
    y = 420
    d.text((M, y), f"Terekam {s['recorded'] / 3600:.1f} jam. Kamera terputus {s['lost']} kali, total {round(downtime(start, end) / 60)} menit.", fill=INK, font=font(24))
    y += 56
    d.text((M, y), "Kejadian per jam", fill=INK, font=font(28, 700))
    d.text((W - M, y + 6), "biru semua kejadian, kuning yang perlu perhatian", fill=DIM, font=font(18), anchor="ra")
    _bars(d, M, y + 44, W - 2 * M, 200, s["hours"], hot, [f"{h:02d}" for h in range(24)])
    y += 300
    if period:
        ds, n = [], round((_day(end - 1) - _day(start)) / 86400) + 1
        t0 = time.localtime(start)
        edge = [time.mktime((t0.tm_year, t0.tm_mon, t0.tm_mday + i, 0, 0, 0, 0, 0, -1)) for i in range(n + 1)]
        per = {k: [db.one(f"SELECT count(*) n FROM events WHERE kind!='sistem' AND {c} AND start>=? AND start<?", a, b)["n"] for a, b in zip(edge, edge[1:])] for k, c in (("all", "1"), ("hot", "level!='normal'"))}
        names = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
        ds = [f"{names[time.localtime(a).tm_wday]} {time.localtime(a).tm_mday}" if n <= 10 else str(time.localtime(a).tm_mday) for a in edge[:-1]]
        d.text((M, y), "Kejadian per hari", fill=INK, font=font(28, 700))
        _bars(d, M, y + 44, W - 2 * M, 190, per["all"], per["hot"], ds)
        y += 290
    grid = ramai.cells(start, end - 1)
    d.text((M, y), "Peta ramai", fill=INK, font=font(28, 700))
    y += 46
    if any(grid):
        import cv2
        pic = Image.fromarray(cv2.cvtColor(ramai.picture(grid, ramai.backdrop(), (640, 360)), cv2.COLOR_BGR2RGB))
        im.paste(pic, (M, y))
        b = ramai.busy(start, end)
        side = [f"Paling sering dilewati: bagian {ramai.place(grid)} gambar."]
        if any(b["hours"]):
            h = max(range(24), key=lambda i: b["hours"][i])
            side.append(f"Jam tersibuk {h:02d}.00 sampai {(h + 1) % 24:02d}.00, {b['hours'][h]} orang atau kendaraan.")
        side.append("Merah berarti sering, biru berarti jarang. Hanya dihitung saat kamera di posisi utama.")
        ty = y + 4
        for para in side:
            for line in _wrap(d, para, font(23), W - 2 * M - 670):
                d.text((M + 670, ty), line, fill=INK, font=font(23))
                ty += 33
            ty += 14
        y += 400
    else:
        d.text((M, y), "Belum ada yang tercatat di posisi utama kamera.", fill=DIM, font=font(23))
        y += 56
    if y > H - 420:
        im, d = page()
        y = 70
    if ai.ready() and s["events"]:
        note = ai.ask(f"Kejadian CCTV:\n{ai.events_text((time.time() - start) / 3600)}", "Tulis ringkasan keamanan 4 sampai 5 kalimat bahasa Indonesia: jumlah dan jam ramai, yang paling perlu diperhatikan, dan satu saran, hanya dari data ini, tanpa format.", 600)
        for line in _wrap(d, note[:900].encode("latin-1", "ignore").decode("latin-1"), font(24), W - 2 * M)[:10]:
            d.text((M, y), line, fill="#333", font=font(24))
            y += 34
        y += 20
    d.text((M, y), "Foto kejadian" + (" penting" if s["important"] else ""), fill=INK, font=font(28, 700))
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
        d.text((x, y + 302), f"{time.strftime('%d/%m %H:%M' if period else '%H:%M', time.localtime(e['start']))}  {e['who'] or e['label']}  {', '.join(e['reasons'][:2])}".encode("latin-1", "ignore").decode("latin-1")[:50], fill=INK, font=font(19))
        col += 1
        if col == 2:
            col, y = 0, y + 350
    _tables(page, font, s, start, end, W, H, M)
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"laporan-{period + '-' if period else ''}{time.strftime('%Y-%m-%d', time.localtime(start))}.pdf"
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    out.write_bytes(buf.getvalue())
    return out, text


def downtime(start: float, end: float) -> float:
    """Lama kamera terputus, dari pasangan catatan terputus dan tersambung lagi."""
    total, since = 0.0, None
    for r in db.q("SELECT start,label FROM events WHERE kind='sistem' AND start>=? AND start<? ORDER BY start", start, end):
        if r["label"] == "Kamera terputus":
            since = since or r["start"]
        elif r["label"] == "Kamera tersambung lagi" and since:
            total, since = total + r["start"] - since, None
    return total + (end - since if since else 0)


def _tables(page, font, s: dict, start: float, end: float, W: int, H: int, M: int):
    """Halaman berikutnya: profil orang, plat, seluruh catatan kejadian, kesehatan kamera, dan jejak tindakan."""
    from .profile import describe
    st = {"y": H}
    clean = lambda t: str(t).encode("latin-1", "ignore").decode("latin-1")

    def line(text, size=20, fill="#333", x=M, step=None, head=False):
        if st["y"] > H - 90 - (90 if head else 0):
            _, st["d"] = page()
            st["y"] = 70
        t, f = clean(text), font(size, 700 if head else 500)
        while t and st["d"].textlength(t, font=f) > W - M - x:
            t = t[:-4].rstrip(" ,.") + ".." if len(t) > 8 else ""
        st["d"].text((x, st["y"]), t, fill=fill, font=f)
        st["y"] += step or size + 12

    def title(text):
        st["y"] += 0 if st["y"] >= H else 26
        line(text, 28, "#111", step=46, head=True)
    hm = lambda t, f="%H:%M" if end - start < 90000 else "%d/%m %H:%M": time.strftime(f, time.localtime(t))
    people = sorted((e for e in s["events"] if e["kind"] == "orang" and e["profile"]), key=lambda e: -e["profile"].get("score", 0))[:15]
    title("Profil orang dan skor ancaman")
    for e in people:
        for n, part in enumerate(_wrap(st["d"], clean(f"{hm(e['start'])}   {e['profile'].get('score', 0):>3}/100   {e['who'] or 'Tidak dikenal'}: {describe(e['profile'])}"), font(20), W - 2 * M - 40)):
            line(part, x=M + (40 if n else 0))
    if not people:
        line("Tidak ada orang yang tercatat.", fill="#777")
    plates = db.q("SELECT * FROM plates WHERE last>=? AND first<? ORDER BY seen DESC LIMIT 25", start, end)
    title("Plat nomor")
    for p in plates:
        line(f"{p['plate']}   {p['owner'] or 'belum diberi nama'}   {p['seen']} kali, pertama {hm(p['first'], '%d/%m/%Y')}, terakhir {hm(p['last'], '%d/%m %H:%M')}")
    if not plates:
        line("Tidak ada plat yang terbaca.", fill="#777")
    lost = downtime(start, end)
    title("Kesehatan kamera dan sistem")
    line(f"Kamera terputus {s['lost']} kali, total {round(lost / 60)} menit. Tersambung {100 * (1 - lost / max(1, end - start)):.1f}% dari waktu.")
    line(f"Terekam {s['recorded'] / 3600:.1f} jam. Sisa disk {shutil.disk_usage(DATA).free / 1e9:.0f} GB.")
    from . import komando
    title("Angka kinerja")
    for k in komando.kpi(start, end):
        line(komando.kpi_line(k), fill="#333" if k["ok"] is not False else "#9a5b00")
    line(ketelitian.line(ketelitian.score(max(1, round((end - start) / 86400)), end)))
    got = db.q("SELECT status,count(*) n FROM incidents WHERE opened>=? AND opened<? GROUP BY status", start, end)
    title("Penanganan kejadian")
    line(", ".join(f"{komando.STATUS[g['status']]} {g['n']}" for g in got) or "Tidak ada kejadian yang perlu ditangani.")
    for r in db.q("SELECT * FROM incidents WHERE opened>=? AND opened<? AND urgency>=3 ORDER BY opened LIMIT 25", start, end):
        e = db.event(r["id"])
        if e:
            line(f"{hm(r['opened'], '%d/%m %H:%M')}   {komando.URGENCY[r['urgency']]}   {e['label']}   {komando.STATUS[r['status']]}   {r['officer']}   {r['result']}", 18, step=27)
    shifts = db.q("SELECT * FROM duty WHERE start<? AND coalesce(end,?)>=? ORDER BY start LIMIT 30", end, end, start)
    if shifts:
        title("Giliran jaga")
        for d in shifts:
            line(f"{d['who']}   {hm(d['start'], '%d/%m %H:%M')} sampai {hm(d['end'], '%d/%m %H:%M') if d['end'] else 'sekarang'}", 18, step=27)
    many = db.q("SELECT what,sum(n) n FROM counts WHERE day>=? AND day<=? GROUP BY what ORDER BY n DESC", hm(start, "%Y-%m-%d"), hm(end - 1, "%Y-%m-%d"))
    if many:
        title("Hitungan yang lewat")
        line(", ".join(f"{m['what']} {m['n']}" for m in many))
    title(f"Catatan kejadian ({min(120, len(s['events']))} dari {len(s['events'])})")
    for e in reversed(s["events"][:120]):
        line(f"{hm(e['start'])}   {e['who'] or e['label']}   {e['plate']}   {', '.join(e['reasons']) or describe(e['profile'])}", 18, {"bahaya": "#b3261e", "waspada": "#9a5b00"}.get(e["level"], "#333"), step=27)
    acts = db.q("SELECT * FROM audit WHERE at>=? AND at<? ORDER BY id DESC LIMIT 40", start, end)
    if acts:
        title("Jejak tindakan")
        for a in acts:
            line(f"{hm(a['at'])}   {a['who']}: {a['action']} {a['detail'][:60]}", 18, step=27)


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
    try:
        pdf, text = build(start, end)
    except Exception:      # PDF gagal (misalnya disk penuh): kabarnya tetap dikirim
        log.exception("PDF harian gagal dibuat")
        alerts.send(pagi.text() + "\n⚠️ Laporan PDF kemarin gagal dibuat.", level="laporan", buttons=pagi.buttons())
        return
    if cfg.morning_brief:   # satu pesan: kabar pagi dengan PDF kemarin sebagai lampirannya
        alerts.send(pagi.text() + "\n📎 Laporan lengkap kemarin terlampir.", pdf, "document", level="laporan", buttons=pagi.buttons())
    else:
        alerts.send(text, pdf, "document", level="laporan")
    day = time.strftime("%Y-%m-%d", time.localtime(start))
    v = flash_video(day)
    if v:
        alerts.send(f"🎞 Sehari dalam satu menit, {day}", v, "video", level="laporan")
    shutil.rmtree(FRAMES / day, ignore_errors=True)


def send_period(period: str, start: float, end: float):
    pdf, text = build(start, end, period)
    alerts.send(text, pdf, "document", level="laporan")


def months_back(ts: float) -> float:
    """Tanggal 1 bulan sebelumnya."""
    t = time.localtime(ts)
    return time.mktime((t.tm_year - (t.tm_mon == 1), (t.tm_mon - 2) % 12 + 1, 1, 0, 0, 0, 0, 0, -1))


def send_today():
    start = _day(time.time())
    pdf, text = build(start, time.time())
    alerts.send(text, pdf, "document", level="laporan")


def _old_files():
    now = time.time()
    for p in list(REPORTS.glob("*")) if REPORTS.is_dir() else []:
        if now - p.stat().st_mtime > 60 * 86400:
            p.unlink(missing_ok=True)
    for p in list(FRAMES.iterdir()) if FRAMES.is_dir() else []:
        if p.is_dir() and now - p.stat().st_mtime > 4 * 86400:
            shutil.rmtree(p, ignore_errors=True)


CHORES = (ketelitian.tidy, ramai.tidy, db.tidy, _old_files)


def chores(now: float):
    """Sekali sehari sesudah pukul 3, atau begitu laptop menyala bila saat itu mati. Satu yang gagal tidak menahan yang lain."""
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    if time.localtime(now).tm_hour < 3 or db.meta("rapi") == day:
        return
    db.set_meta("rapi", day)
    for work in CHORES:
        try:
            work()
        except Exception:
            log.exception("Perapian harian gagal")


def _frame():
    d = FRAMES / time.strftime("%Y-%m-%d")
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / time.strftime("%H-%M.jpg")).write_bytes(reader.jpeg(640))
    except OSError as e:
        log.warning("Gambar timelapse belum bisa disimpan: %s", e)


def loop(stop: threading.Event):
    last_frame = last_heat = 0.0
    while not stop.wait(10):
        now = time.time()
        if now - last_heat >= 60:
            last_heat = now
            ramai.flush()
        if now - last_frame >= 60 and reader.online() and cfg.mode != "privasi":
            last_frame = now
            _frame()
        today = time.strftime("%Y-%m-%d")
        if (cfg.daily_report or cfg.morning_brief) and cfg.report_time and db.meta("report") != today:
            # Laptop yang baru dinyalakan siang tetap mengirim laporan pagi.
            due = time.mktime(time.strptime(f"{today} {cfg.report_time}", "%Y-%m-%d %H:%M"))
            if due <= now < due + 8 * 3600:
                db.set_meta("report", today)
                try:
                    if cfg.daily_report:
                        send_daily()
                    else:
                        alerts.send(pagi.text(), level="laporan", buttons=pagi.buttons())
                except Exception:
                    log.exception("Laporan harian gagal")
        t = time.localtime(now)
        if cfg.weekly_report and time.strftime("%H:%M") >= (cfg.report_time or "06:00"):
            mid = _day(now)
            for period, due, start in (("mingguan", t.tm_wday == 0, _day(mid - 6.5 * 86400)), ("bulanan", t.tm_mday == 1, months_back(now))):
                if due and db.meta("report_" + period) != today:
                    db.set_meta("report_" + period, today)
                    try:
                        send_period(period, start, mid)
                    except Exception:
                        log.exception("Laporan %s gagal", period)
        chores(now)
