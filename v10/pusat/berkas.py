"""Berkas kejadian: satu PDF berisi foto, alasan, ciri, langkah, riwayat, dan sidik bukti; atau satu ZIP beserta foto dan klip aslinya."""
from __future__ import annotations

import hashlib
import pathlib
import re
import time
import zipfile

from . import komando
from .core import TMP, cfg, mask
from .record import media_path
from .store import db

W, H, M = 1240, 1754, 80


def _name(i: dict) -> str:
    return f"berkas-{time.strftime('%Y%m%d-%H%M%S', time.localtime(i['opened']))}-{re.sub(r'[^a-z0-9]+', '-', i['event']['label'].lower()).strip('-')[:30] or 'kejadian'}"


def _clean(t) -> str:
    return str(t).encode("latin-1", "ignore").decode("latin-1").strip()


def _media(e: dict, k: str) -> tuple[pathlib.Path | None, str]:
    """File dan keterangan bila tidak ada. File di Drive diambil dulu."""
    if not e.get(k):
        return None, "tidak ada"
    try:
        p = media_path(e[k], strict=True)
        return p, "" if p else "sudah tidak ada"
    except RuntimeError as x:
        return None, mask(x)[:120]


def pdf(eid: str) -> pathlib.Path:
    from PIL import Image, ImageDraw
    from .report import _font, _wrap
    i = komando.view(komando.ensure(eid))
    e = i["event"]
    if not e:
        raise ValueError("Kejadian itu sudah tidak ada")
    pages, st = [], {"y": 0, "d": None}
    hm = lambda t: time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(t))

    def page():
        im = Image.new("RGB", (W, H), "white")
        pages.append(im)
        st.update(d=ImageDraw.Draw(im), y=70)
        if len(pages) > 1:
            st["d"].text((W - M, H - 34), f"Halaman {len(pages)}", fill="#8a8f9c", font=_font(18), anchor="rs")
        return im

    def line(text, size=22, fill="#333", x=M, weight=500, gap=12):
        f = _font(size, weight)
        for t in _wrap(st["d"], _clean(text), f, W - M - x):
            while st["d"].textlength(t, font=f) > W - M - x and len(t) > 4:   # kata tanpa spasi yang terlalu panjang
                t = t[:-1]
            if st["y"] > H - 100:
                page()
            st["d"].text((x, st["y"]), t, fill=fill, font=f)
            st["y"] += size + gap

    def title(text):
        if st["y"] > H - 190:
            page()
        st["y"] += 22
        line(text, 28, "#111", weight=700, gap=16)

    def pair(k, v):
        if v:
            y, n = st["y"], len(pages)
            line(v, x=M + 250)
            d = ImageDraw.Draw(pages[n - 1])
            if y <= H - 100:
                d.text((M, y), k, fill="#6a7080", font=_font(22))

    im = page()
    st["d"].rectangle((0, 0, W, 196), fill="#0e1320")
    st["d"].text((M, 52), "Berkas kejadian", fill="white", font=_font(54, 750))
    st["d"].text((M, 126), _clean(f"{e['who'] or e['label']}   {hm(e['start'])}   {cfg.camera_name}"), fill="#aab6d0", font=_font(26))
    st["y"] = 232
    photo, why = _media(e, "photo")
    clip, why_clip = _media(e, "clip")
    if photo:
        try:
            with Image.open(photo) as raw:
                pic = raw.convert("RGB")
            pic.thumbnail((W - 2 * M, 620))
            im.paste(pic, (M, st["y"]))
            st["y"] += pic.height + 24
        except OSError:
            line("Foto tidak bisa dibuka.")
    else:
        line(f"Foto: {why}.")
    pair("Jenis", i["type_label"])
    pair("Tingkat", i["urgency_label"])
    pair("Status", i["status_label"] + (f", ditangani {i['officer']}" if i["officer"] else ""))
    pair("Hasil", i["result"])
    pair("Waktu", hm(e["start"]) + (f" sampai {time.strftime('%H:%M:%S', time.localtime(e['end']))}" if e["end"] else ", masih berlangsung"))
    pair("Plat", e["plate"])
    x = e.get("explain") or {}
    pair("Yang terlihat", x.get("seen", ""))
    pair("Keyakinan", x.get("sure", ""))
    if x.get("why"):
        title("Kenapa dianggap penting")
        for w in x["why"]:
            line("-  " + w)
    if e.get("note"):
        title("Catatan")
        line(e["note"])
    title("Langkah penanganan")
    for s in i["sop"]:
        line(("[x]  " if s["done"] else "[  ]  ") + s["text"])
    title("Riwayat")
    for t, who, note in i["log"]:
        line(f"{hm(t)}   {who}: {note}", 20, gap=10)
    title("Bukti")
    for k, lab, p, reason in (("photo", "Foto", photo, why), ("clip", "Klip", clip, why_clip)):
        if not p:
            line(f"{lab}: {reason}.")
            continue
        now = _sha(p)
        locked = i["evidence"].get(k)
        line(f"{lab}: {p.stat().st_size / 1e6:.1f} MB, " + ("belum dikunci" if not locked else "terkunci dan masih sama persis" if locked == now else "BERUBAH sejak dikunci"), fill="#a32014" if locked and locked != now else "#333")
        line("SHA-256 " + now[:32], 18, "#6a7080", gap=6)
        line(now[32:], 18, "#6a7080", x=M + 84)
    line("Dibuat otomatis oleh CCTV. Tinggi, umur, dan gerak-gerik adalah perkiraan dari gambar, bukan bukti.", 18, "#6a7080")
    out = TMP / (_name(i) + ".pdf")
    pages[0].save(out, save_all=True, append_images=pages[1:], resolution=150)
    return out


def _sha(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def pack(eid: str) -> pathlib.Path:
    """ZIP: PDF, foto, dan klip asli, ditambah daftar SHA-256 untuk mencocokkan."""
    doc = pdf(eid)
    e, out, sums = db.event(eid), doc.with_suffix(".zip"), []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for p, name in ((doc, "berkas.pdf"), (_media(e, "photo")[0], "foto.jpg"), (_media(e, "clip")[0], "klip.mp4")):
            if p:
                z.write(p, name)
                sums.append(f"{_sha(p)}  {name}")
        z.writestr("sha256.txt", "\n".join(sums) + "\n")
    return out
