"""Mengubah kalimat biasa menjadi penyaring kejadian, misalnya: motor merah kemarin sore.

Aturan di sini jalan tanpa internet. Layanan AI hanya ditanya bila aturannya tidak menemukan apa pun, dan yang dikirim
hanya kalimat pencariannya."""
from __future__ import annotations

import json
import re
import time

MONTHS = ("januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus", "september", "oktober", "november", "desember")
DAYS = ("senin", "selasa", "rabu", "kamis", "jumat", "sabtu", "minggu")
PARTS = {"dini hari": (0, 5), "subuh": (4, 6), "pagi": (5, 11), "siang": (11, 15), "sore": (15, 18.5), "petang": (17, 19), "malam": (18, 28)}
KINDS = {"kendaraan": "kendaraan", "hewan": "hewan", "binatang": "hewan", "suara": "suara", "paket": "paket", "pintu": "pintu", "pagar": "pintu", "gerakan": "gerakan", "orang": "orang", "barang": "barang"}
NUM = {"satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "sepuluh": 10}


def _mid(y: int, m: int, d: int) -> float:
    return time.mktime((y, m, d, 0, 0, 0, 0, 0, -1))


def _hour(n: float, part: str) -> float:
    """Jam 3 sore menjadi 15, jam 8 malam menjadi 20, jam 12 malam menjadi 24."""
    if n <= 12 and part in ("sore", "petang", "malam") or (part == "siang" and n < 10):
        return 24 if n == 12 and part == "malam" else n + 24 if part == "malam" and n < 5 else n + 12 if n < 12 else n
    return n


def parse(q: str, now: float | None = None) -> dict:
    """{start, end, hours, kind, level, stranger, plate, rest, say}. rest: kata yang dicari di catatan kejadian."""
    now = now or time.time()
    t = time.localtime(now)
    day = lambda n: _mid(t.tm_year, t.tm_mon, t.tm_mday + n)
    s = " " + re.sub(r"[^a-z0-9/:. -]", " ", q.lower()) + " "
    s = re.sub(r"(?<!\d)[.:]|[.:](?!\d)", " ", s)
    out = {"start": 0.0, "end": 0.0, "hours": None, "kind": "", "level": "", "stranger": False, "plate": "", "say": []}
    single = None   # tengah malam dari satu tanggal yang disebut

    def take(pattern: str):
        nonlocal s
        m = re.search(r"(?<![\w/])(?:" + pattern + r")(?![\w/])", s)
        if m:
            s = s[:m.start()] + " " + s[m.end():]
        return m

    def span(a: float, b: float, text: str):
        out.update(start=a, end=b)
        out["say"].append(text)
    num = lambda x: NUM.get(x) or int(x)
    n = r"(\d{1,3}|" + "|".join(NUM) + ")"
    if take(r"semalam|tadi malam|malam tadi"):
        span(day(-1) + 18 * 3600, day(0) + 6 * 3600, "semalam")
    elif m := take(n + r" hari (?:yang )?(?:lalu|kemarin)"):
        single = day(-num(m[1]))
    elif m := take(n + r" hari (?:terakhir|ini|belakangan)"):
        span(day(1 - num(m[1])), now + 60, f"{num(m[1])} hari terakhir")
    elif m := take(n + r" jam (?:yang )?(?:lalu|terakhir)|sejam (?:yang )?(?:lalu|terakhir)"):
        k = num(m[1]) if m[1] else 1
        span(now - k * 3600, now + 60, f"{k} jam terakhir")
    elif take(r"minggu (?:yang )?(?:lalu|kemarin)|seminggu (?:yang )?lalu"):
        span(day(-t.tm_wday - 7), day(-t.tm_wday), "minggu lalu")
    elif take(r"minggu ini"):
        span(day(-t.tm_wday), now + 60, "minggu ini")
    elif take(r"seminggu(?: terakhir| ini)?"):
        span(day(-6), now + 60, "7 hari terakhir")
    elif take(r"bulan (?:yang )?(?:lalu|kemarin)"):
        span(_mid(t.tm_year, t.tm_mon - 1, 1), _mid(t.tm_year, t.tm_mon, 1), "bulan lalu")
    elif take(r"bulan ini"):
        span(_mid(t.tm_year, t.tm_mon, 1), now + 60, "bulan ini")
    elif take(r"kemarin (?:lusa|dulu)"):
        single = day(-2)
    elif take(r"kemarin"):
        single = day(-1)
    elif m := take(r"(pagi|siang|sore|petang|malam) ini"):
        single = day(0)
        s += f"{m[1]} "
    elif take(r"hari ini"):
        single = day(0)
    elif take(r"tadi"):
        single = day(0)
    elif m := take(r"(?:tanggal |tgl )?(\d{1,2})[ /-](" + "|".join(x for m_ in MONTHS for x in (m_, m_[:3])) + r"|1[0-2]|0?[1-9])(?:[ /-](20\d\d))?") or take(r"(?:tanggal|tgl) (\d{1,2})"):
        d, g = int(m[1]), m.groups()
        mon = t.tm_mon if len(g) < 2 else int(g[1]) if g[1].isdigit() else next(i for i, x in enumerate(MONTHS, 1) if x.startswith(g[1][:3]))
        year = int(g[2]) if len(g) > 2 and g[2] else t.tm_year
        if 1 <= d <= 31:
            single = _mid(year, mon, d)
            if single > now:   # tanggal yang belum terjadi berarti yang sudah lewat
                single = _mid(year, mon - 1, d) if len(g) < 2 else _mid(year - 1, mon, d)
    elif m := take(r"(?:hari )?(" + "|".join(DAYS) + r"|jum'at|ahad)(?: (?:yang )?(?:lalu|kemarin))?"):
        want = 6 if m[1] == "ahad" else 4 if m[1].startswith("jum") else DAYS.index(m[1])
        single = day(-((t.tm_wday - want) % 7))

    clock = r"(\d{1,2})(?:[.:](\d\d))?"
    part_re = "(" + "|".join(PARTS) + ")"
    val = lambda a, b: int(a) + int(b or 0) / 60
    hours = None
    if m := take(rf"(?:dari |antara )?(?:jam |pukul ){clock}(?: {part_re})? (?:sampai|hingga|dan|s/d|-)(?: jam| pukul)? {clock}(?: {part_re})?"):
        hours = [_hour(val(m[1], m[2]), m[3] or m[6] or ""), _hour(val(m[4], m[5]), m[6] or "")]
        hours[1] += 24 if hours[1] <= hours[0] else 0
    elif m := take(rf"(setelah|sesudah|sebelum|di atas|di bawah) (?:jam |pukul ){clock}(?: {part_re})?"):
        h = _hour(val(m[2], m[3]), m[4] or "")
        hours = [0, h] if m[1] in ("sebelum", "di bawah") else [h, 24]
    elif m := take(rf"(?:sekitar )?(?:jam |pukul ){clock}(?: {part_re})?"):
        h = _hour(val(m[1], m[2]), m[3] or "")
        hours = [h - .5, h + .5] if m[2] else [h, h + 1]
    elif m := take(part_re):
        hours = list(PARTS[m[1]])
    if hours and not 0 <= hours[0] < 29:
        hours = None
    hm = lambda h: f"{int(h) % 24:02d}.{round(h % 1 * 60):02d}"
    if single is not None:
        a, b = hours or (0, 24)
        span(single + a * 3600, single + b * 3600, f"{DAYS[time.localtime(single).tm_wday].capitalize()} {time.strftime('%d/%m', time.localtime(single))}" + (f" jam {hm(a)} sampai {hm(b)}" if hours else ""))
    elif hours:
        out["hours"] = hours
        out["say"].append(f"jam {hm(hours[0])} sampai {hm(hours[1])}")

    if take(r"tidak dikenal|tak dikenal|orang asing|asing"):
        out.update(stranger=True, kind="orang")
    if take(r"bahaya|berbahaya"):
        out["level"] = "bahaya"
    elif take(r"penting|mencurigakan|waspada|perlu perhatian"):
        out["level"] = "penting"
    if m := take(r"plat(?:nya| nomor)? ([a-z]{0,2}) ?(\d{1,4}) ?([a-z]{0,3})") or take(r"([a-z]{1,2}) ?(\d{3,4}) ?([a-z]{1,3})"):
        out["plate"] = (m[1] + m[2] + m[3]).upper()
    words = re.findall(r"[a-z0-9-]+", s)
    for w in words:
        if w in KINDS and not out["kind"]:
            out["kind"] = KINDS[w]
    out["rest"] = [w for w in words if w not in KINDS and w != "-"]
    return out


def matches_hour(at: float, hours) -> bool:
    if not hours:
        return True
    t = time.localtime(at)
    h = t.tm_hour + t.tm_min / 60
    return hours[0] <= h < hours[1] or hours[0] <= h + 24 < hours[1]


def ask_ai(q: str) -> dict | None:
    """Minta AI menyederhanakan kalimatnya menjadi kata yang dimengerti aturan di atas."""
    from . import ai
    if not ai.ready():
        return None
    got = ai.ask(f"Sekarang {time.strftime('%Y-%m-%d %H:%M')}. Kalimat pencarian: {q[:160]}",
                 'Ubah kalimat pencarian kejadian CCTV rumah menjadi kata kunci. Balas hanya JSON: {"waktu":"","kata":""}. waktu memakai bentuk seperti: kemarin sore, 3 hari lalu, tanggal 5 januari malam, jam 14 sampai 16; kosong bila tidak disebut. '
                 'kata hanya dari daftar ini: orang, tidak dikenal, mobil, motor, sepeda, bus, truk, kucing, anjing, paket, suara, pintu, baju/celana diikuti warna, topi, helm, kacamata, tas, anak, remaja, dewasa, lansia, berlari, mondar-mandir, jongkok, jatuh, memanjat, penting, nama orang atau plat bila disebut.', 200, budget=15, urgent=True)
    m = re.search(r"\{.*?\}", got, re.S)
    try:
        d = json.loads(m[0]) if m else {}
        text = f"{d.get('kata') or ''} {d.get('waktu') or ''}".strip()
    except (ValueError, AttributeError):
        return None
    return parse(text[:160]) if text and isinstance(text, str) else None
