"""Generator PDF 1.4 Murni Python (Zero Dependency) untuk Laporan Keamanan CCTV Satpam.
Mendukung:
- Halaman A4 multi-halaman otomatis dengan header & footer nomor halaman
- Banner warna, kartu KPI, grafik batang per jam, tabel rapi dengan baris belang
- Penyematan foto JPEG asli (/DCTDecode) tanpa perlu Pillow / ReportLab / FPDF
- Sanitasi teks WinAnsi / Latin-1 aman untuk bahasa Indonesia"""
from __future__ import annotations

import pathlib
import struct
import zlib


def _pdf_text(s: str) -> str:
    """Bersihkan karakter non-WinAnsi & escape untuk PDF literal string (...)."""
    if not s:
        return ""
    # Ganti simbol umum Unicode ke ASCII rapi agar selalu terbaca di Helvetica
    repl = {
        "\u2014": "-", "\u2013": "-", "\u2022": "*", "\u00b7": "|",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
        "\u2026": "...", "\u00b0": " deg", "\u2192": "->", "\u2190": "<-",
        "\u2705": "[OK]", "\u274c": "[X]", "\u26a0": "[!]", "\ufe0f": "",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    raw = s.encode("latin-1", "ignore").decode("latin-1")
    out = []
    for ch in raw:
        o = ord(ch)
        if o < 32 or o > 255:
            out.append(" ")
        elif ch in ("\\", "(", ")"):
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _wrap_text(text: str, max_chars: int) -> list[str]:
    """Bungkus teks menjadi beberapa baris dengan panjang karakter maksimal."""
    if not text:
        return [""]
    max_chars = max(8, int(max_chars))
    lines: list[str] = []
    for para in str(text).splitlines() or [""]:
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = ""
        for w in words:
            while len(w) > max_chars:
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(w[:max_chars])
                w = w[max_chars:]
            if not cur:
                cur = w
            elif len(cur) + 1 + len(w) <= max_chars:
                cur = cur + " " + w
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines or [""]


def _parse_jpeg_size(data: bytes) -> tuple[int, int, int] | None:
    """Baca (width, height, components) dari header JPEG SOF0/SOF2 murni Python."""
    if len(data) < 24 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            break
        seg_len = struct.unpack(">H", data[i : i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            break
        if marker in (0xC0, 0xC1, 0xC2):
            if i + 8 <= n:
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                comps = data[i + 7]
                if w > 0 and h > 0 and comps in (1, 3):
                    return (w, h, comps)
            return None
        i += seg_len
    return None


class SimplePDF:
    """Builder PDF 1.4 A4 (595 x 842 pt) dengan auto-pagination & gambar JPEG."""

    W = 595.0
    H = 842.0
    MARGIN_X = 36.0
    MARGIN_TOP = 42.0
    MARGIN_BOTTOM = 42.0

    def __init__(self, title: str = "Laporan Keamanan CCTV Satpam", subtitle: str = ""):
        self.title = title
        self.subtitle = subtitle
        self.pages: list[list[str]] = []
        self.images: list[dict] = []  # {"name": "Im1", "data": bytes, "w": int, "h": int, "comps": int}
        self.y = self.H - self.MARGIN_TOP
        self.new_page(first=True)

    @property
    def content_w(self) -> float:
        return self.W - 2 * self.MARGIN_X

    def _cmd(self, s: str):
        self.pages[-1].append(s)

    def new_page(self, first: bool = False):
        self.pages.append([])
        self.y = self.H - self.MARGIN_TOP
        if not first:
            # Header tipis di halaman lanjutan
            self.rect(0, self.H - 28, self.W, 28, fill=(15, 23, 42))
            self.text(self.MARGIN_X, self.H - 18, self.title, size=9, bold=True, color=(226, 232, 240))
            if self.subtitle:
                self.text(self.W - self.MARGIN_X - 180, self.H - 18, self.subtitle[:38], size=8, color=(148, 163, 184))
            self.y = self.H - 46

    def ensure_space(self, needed_h: float):
        if self.y - needed_h < self.MARGIN_BOTTOM:
            self.new_page(first=False)

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: tuple[int, int, int] | None = None,
        stroke: tuple[int, int, int] | None = None,
        line_w: float = 0.6,
    ):
        ops = ["q"]
        if fill:
            ops.append(f"{fill[0]/255:.3f} {fill[1]/255:.3f} {fill[2]/255:.3f} rg")
        if stroke:
            ops.append(f"{line_w:.2f} w {stroke[0]/255:.3f} {stroke[1]/255:.3f} {stroke[2]/255:.3f} RG")
        ops.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re")
        if fill and stroke:
            ops.append("B")
        elif fill:
            ops.append("f")
        elif stroke:
            ops.append("S")
        ops.append("Q")
        self._cmd(" ".join(ops))

    def line(self, x1: float, y1: float, x2: float, y2: float, color=(203, 213, 225), line_w: float = 0.6):
        self._cmd(
            f"q {line_w:.2f} w {color[0]/255:.3f} {color[1]/255:.3f} {color[2]/255:.3f} RG "
            f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q"
        )

    def text(
        self,
        x: float,
        y: float,
        s: str,
        size: float = 9.5,
        bold: bool = False,
        italic: bool = False,
        color: tuple[int, int, int] = (15, 23, 42),
    ):
        font = "/F2" if bold else ("/F3" if italic else "/F1")
        clean = _pdf_text(s)
        self._cmd(
            f"BT {font} {size:.1f} Tf {color[0]/255:.3f} {color[1]/255:.3f} {color[2]/255:.3f} rg "
            f"1 0 0 1 {x:.2f} {y:.2f} Tm ({clean}) Tj ET"
        )

    def banner(self, title: str, subtitle: str, meta_right: str = "", alert: bool = False):
        h = 70.0
        # Header gelap premium + aksen emerald/merah
        self.rect(0, self.H - h, self.W, h, fill=(11, 18, 32))
        accent = (220, 38, 38) if alert else (16, 185, 129)
        self.rect(0, self.H - h, self.W, 4.0, fill=accent)
        self.text(self.MARGIN_X, self.H - 25, "CCTV SATPAM  |  SECURITY DOSSIER", size=7.8, bold=True, color=accent)
        self.text(self.MARGIN_X, self.H - 43, title, size=15.0, bold=True, color=(255, 255, 255))
        self.text(self.MARGIN_X, self.H - 58, subtitle, size=8.6, color=(148, 163, 184))
        if meta_right:
            pill_w = 138.0
            pill_x = self.W - self.MARGIN_X - pill_w
            pill_bg = (127, 29, 29) if alert else (6, 78, 59)
            self.rect(pill_x, self.H - 42, pill_w, 22, fill=pill_bg, stroke=accent, line_w=0.9)
            self.text(pill_x + 10, self.H - 34, meta_right[:24], size=8.2, bold=True, color=(255, 255, 255))
        self.y = self.H - h - 14

    def section_title(self, num: str, title: str):
        self.ensure_space(32)
        self.y -= 6
        self.rect(self.MARGIN_X, self.y - 16, 4, 16, fill=(16, 185, 129))
        self.text(self.MARGIN_X + 10, self.y - 12, f"{num}. {title}", size=11.5, bold=True, color=(15, 23, 42))
        self.line(self.MARGIN_X, self.y - 20, self.W - self.MARGIN_X, self.y - 20, color=(226, 232, 240), line_w=0.8)
        self.y -= 28

    def kpi_row(self, items: list[tuple[str, str, tuple[int, int, int]]]):
        """items: [(label, value, accent_rgb), ...]"""
        if not items:
            return
        self.ensure_space(56)
        gap = 8.0
        n = len(items)
        card_w = (self.content_w - gap * (n - 1)) / n
        card_h = 46.0
        top_y = self.y
        for idx, (lbl, val, accent) in enumerate(items):
            x = self.MARGIN_X + idx * (card_w + gap)
            # Soft shadow effect
            self.rect(x + 1.5, top_y - card_h - 1.5, card_w, card_h, fill=(226, 232, 240))
            self.rect(x, top_y - card_h, card_w, card_h, fill=(255, 255, 255), stroke=(203, 213, 225), line_w=0.6)
            self.rect(x, top_y - 3.5, card_w, 3.5, fill=accent)
            self.text(x + 8, top_y - 16, lbl[:24], size=7.3, bold=True, color=(100, 116, 139))
            self.text(x + 8, top_y - 35, str(val)[:20], size=13.5, bold=True, color=accent)
        self.y -= card_h + 11

    def paragraph_box(self, heading: str, body: str, bg=(248, 250, 252), border=(203, 213, 225)):
        lines = _wrap_text(body, max_chars=96)
        line_h = 12.2
        box_h = 22 + len(lines) * line_h + 8
        self.ensure_space(box_h + 8)
        top_y = self.y
        self.rect(self.MARGIN_X, top_y - box_h, self.content_w, box_h, fill=bg, stroke=border, line_w=0.7)
        self.text(self.MARGIN_X + 10, top_y - 14, heading, size=9.2, bold=True, color=(15, 23, 42))
        cur_y = top_y - 28
        for ln in lines:
            self.text(self.MARGIN_X + 10, cur_y, ln, size=8.6, color=(30, 41, 59))
            cur_y -= line_h
        self.y -= box_h + 10

    def hourly_chart(self, hour_counts: list[tuple[int, int, int]]):
        """Grafik batang 24 jam dengan gridline horizontal: [(jam 0..23, total, suspicious), ...]."""
        self.ensure_space(122)
        box_h = 112.0
        top_y = self.y
        self.rect(self.MARGIN_X, top_y - box_h, self.content_w, box_h, fill=(255, 255, 255), stroke=(203, 213, 225))
        max_val = max([t for _, t, _ in hour_counts] + [1])
        chart_x = self.MARGIN_X + 26
        chart_w = self.content_w - 38
        base_y = top_y - box_h + 22
        max_bar_h = 66.0
        # Gridlines 0%, 50%, 100%
        for frac in (0.5, 1.0):
            gy = base_y + frac * max_bar_h
            self.line(chart_x, gy, chart_x + chart_w, gy, color=(226, 232, 240), line_w=0.45)
            self.text(self.MARGIN_X + 6, gy - 2.5, str(int(round(max_val * frac))), size=6.4, color=(148, 163, 184))
        slot_w = chart_w / 24.0
        bar_w = max(6.0, slot_w - 4.0)
        self.line(chart_x, base_y, chart_x + chart_w, base_y, color=(148, 163, 184), line_w=0.8)
        for h, tot, sus in hour_counts:
            x = chart_x + h * slot_w + 2
            bh = (tot / max_val) * max_bar_h if tot > 0 else 1.5
            self.rect(x, base_y, bar_w, bh, fill=(14, 165, 233) if tot > 0 else (226, 232, 240))
            if sus > 0:
                sh = max(2.5, (sus / max_val) * max_bar_h)
                self.rect(x, base_y, bar_w, sh, fill=(220, 38, 38))
            if tot > 0:
                self.text(x, base_y + bh + 2, str(tot), size=6.2, bold=True, color=(30, 41, 59))
            if h % 2 == 0:
                self.text(x - 1, base_y - 10, f"{h:02d}", size=6.5, color=(100, 116, 139))
        # Legenda
        self.rect(self.MARGIN_X + 12, top_y - 14, 8, 8, fill=(14, 165, 233))
        self.text(self.MARGIN_X + 23, top_y - 13, "Total Aktivitas", size=7.4, bold=True, color=(51, 65, 85))
        self.rect(self.MARGIN_X + 98, top_y - 14, 8, 8, fill=(220, 38, 38))
        self.text(self.MARGIN_X + 109, top_y - 13, "Mencurigakan", size=7.4, bold=True, color=(51, 65, 85))
        self.text(self.W - self.MARGIN_X - 125, top_y - 13, f"Puncak: {max_val} kejadian/jam", size=7.4, color=(71, 85, 105))
        self.y -= box_h + 10

    def table(self, headers: list[str], col_widths: list[float], rows: list[list[str]], font_size: float = 7.8):
        """Tabel multi-halaman dengan pembungkusan teks otomatis dan header berulang."""
        total_w = sum(col_widths)
        scale = self.content_w / total_w if total_w > 0 else 1.0
        widths = [w * scale for w in col_widths]
        hdr_h = 18.0
        line_h = font_size + 2.8

        def draw_header():
            self.ensure_space(hdr_h + 16)
            x = self.MARGIN_X
            self.rect(x, self.y - hdr_h, self.content_w, hdr_h, fill=(30, 41, 59))
            for h_txt, w in zip(headers, widths):
                self.text(x + 4, self.y - 12.5, h_txt, size=font_size, bold=True, color=(255, 255, 255))
                x += w
            self.y -= hdr_h

        draw_header()
        if not rows:
            self.ensure_space(20)
            self.rect(self.MARGIN_X, self.y - 18, self.content_w, 18, fill=(248, 250, 252), stroke=(226, 232, 240))
            self.text(self.MARGIN_X + 8, self.y - 12, "Tidak ada data tercatat pada periode ini.", size=font_size, italic=True, color=(100, 116, 139))
            self.y -= 24
            return

        for r_idx, row in enumerate(rows):
            wrapped_cols = []
            max_lines = 1
            for cell, w in zip(row, widths):
                c_chars = max(6, int((w - 8) / (font_size * 0.52)))
                wl = _wrap_text(str(cell or "-"), c_chars)[:5]
                wrapped_cols.append(wl)
                if len(wl) > max_lines:
                    max_lines = len(wl)
            row_h = max(16.0, max_lines * line_h + 6.0)
            if self.y - row_h < self.MARGIN_BOTTOM:
                self.new_page(first=False)
                draw_header()
            bg = (255, 255, 255) if r_idx % 2 == 0 else (248, 250, 252)
            self.rect(self.MARGIN_X, self.y - row_h, self.content_w, row_h, fill=bg, stroke=(226, 232, 240), line_w=0.45)
            x = self.MARGIN_X
            for wl, w in zip(wrapped_cols, widths):
                cy = self.y - 10.5
                for ln in wl:
                    col_rgb = (185, 28, 28) if "MENCURIGAKAN" in ln or "TINGGI" in ln else (15, 23, 42)
                    self.text(x + 4, cy, ln, size=font_size, bold=("MENCURIGAKAN" in ln), color=col_rgb)
                    cy -= line_h
                x += w
            self.y -= row_h
        self.y -= 8

    def add_jpeg_image(self, jpg_bytes: bytes) -> tuple[str, int, int] | None:
        info = _parse_jpeg_size(jpg_bytes)
        if not info:
            return None
        w, h, comps = info
        name = f"Im{len(self.images) + 1}"
        self.images.append({"name": name, "data": jpg_bytes, "w": w, "h": h, "comps": comps})
        return (name, w, h)

    def photo_grid(self, items: list[dict]):
        """Grid foto 2 kolom: items = [{"path": Path|str, "title": str, "caption": str, "suspicious": bool}]."""
        valid = []
        for it in items:
            raw = it.get("bytes")
            if not raw and it.get("path"):
                p = pathlib.Path(str(it["path"]))
                if p.is_file():
                    try:
                        raw = p.read_bytes()
                    except OSError:
                        raw = b""
            if raw:
                im = self.add_jpeg_image(raw)
                if im:
                    valid.append((im, it))
        if not valid:
            self.paragraph_box("Bukti Foto", "Belum ada tangkapan foto kejadian yang tersimpan pada periode ini.")
            return

        gap = 10.0
        col_w = (self.content_w - gap) / 2.0
        img_h = 128.0
        card_h = img_h + 46.0

        for idx in range(0, len(valid), 2):
            self.ensure_space(card_h + 8)
            row_pair = valid[idx : idx + 2]
            top_y = self.y
            for c_idx, ((im_name, iw, ih), meta) in enumerate(row_pair):
                x = self.MARGIN_X + c_idx * (col_w + gap)
                is_sus = bool(meta.get("suspicious"))
                border = (220, 38, 38) if is_sus else (203, 213, 225)
                self.rect(x, top_y - card_h, col_w, card_h, fill=(255, 255, 255), stroke=border, line_w=0.9 if is_sus else 0.6)
                # Hitung rasio gambar agar tidak gepeng
                pad = 4.0
                box_w = col_w - 2 * pad
                box_h = img_h - 2 * pad
                scale = min(box_w / iw, box_h / ih)
                dw = iw * scale
                dh = ih * scale
                ix = x + pad + (box_w - dw) / 2.0
                iy = top_y - pad - box_h + (box_h - dh) / 2.0
                self._cmd(f"q {dw:.2f} 0 0 {dh:.2f} {ix:.2f} {iy:.2f} cm /{im_name} Do Q")
                # Judul & caption
                title_txt = str(meta.get("title") or "Snapshot")[:46]
                self.text(x + 6, top_y - img_h - 11, title_txt, size=8.0, bold=True, color=(185, 28, 28) if is_sus else (15, 23, 42))
                cap_lines = _wrap_text(str(meta.get("caption") or "-"), 46)[:2]
                cy = top_y - img_h - 23
                for ln in cap_lines:
                    self.text(x + 6, cy, ln, size=7.2, color=(71, 85, 105))
                    cy -= 10.0
            self.y -= card_h + 10

    def build(self) -> bytes:
        """Susun seluruh objek PDF 1.4 valid dan kembalikan bytes."""
        total_pages = len(self.pages)
        # Tambahkan footer nomor halaman ke setiap halaman
        for idx, cmds in enumerate(self.pages, 1):
            cmds.append(
                f"q 0.5 w 0.85 0.88 0.91 RG {self.MARGIN_X:.2f} 28 m {self.W - self.MARGIN_X:.2f} 28 l S Q"
            )
            foot_l = _pdf_text(f"CCTV Satpam Otomatis | {self.subtitle}")
            foot_r = _pdf_text(f"Halaman {idx} / {total_pages}")
            cmds.append(f"BT /F1 7.5 Tf 0.45 0.50 0.58 rg 1 0 0 1 {self.MARGIN_X:.2f} 16 Tm ({foot_l}) Tj ET")
            cmds.append(f"BT /F1 7.5 Tf 0.45 0.50 0.58 rg 1 0 0 1 {self.W - self.MARGIN_X - 58:.2f} 16 Tm ({foot_r}) Tj ET")

        objects: list[bytes] = []

        def add_obj(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        # 1: Catalog, 2: Pages (placeholder, diisi nanti)
        cat_id = add_obj(b"")
        pages_id = add_obj(b"")
        f1_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        f3_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>")

        # Image XObjects
        img_refs: list[str] = []
        for im in self.images:
            cs = "/DeviceRGB" if im["comps"] == 3 else "/DeviceGray"
            data = im["data"]
            header = (
                f"<< /Type /XObject /Subtype /Image /Width {im['w']} /Height {im['h']} "
                f"/ColorSpace {cs} /BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n"
            ).encode("ascii")
            obj_id = add_obj(header + data + b"\nendstream")
            img_refs.append(f"/{im['name']} {obj_id} 0 R")

        xobj_dict = f"/XObject << {' '.join(img_refs)} >>" if img_refs else ""
        res_dict = f"<< /Font << /F1 {f1_id} 0 R /F2 {f2_id} 0 R /F3 {f3_id} 0 R >> {xobj_dict} >>"

        page_ids: list[int] = []
        for cmds in self.pages:
            stream_raw = "\n".join(cmds).encode("latin-1", "ignore")
            compressed = zlib.compress(stream_raw, level=6)
            c_id = add_obj(
                f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
                + compressed
                + b"\nendstream"
            )
            p_id = add_obj(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {self.W:.0f} {self.H:.0f}] "
                f"/Resources {res_dict} /Contents {c_id} 0 R >>".encode("ascii")
            )
            page_ids.append(p_id)

        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[cat_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
        objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = [0]
        for idx, body in enumerate(objects, 1):
            offsets.append(len(out))
            out.extend(f"{idx} 0 obj\n".encode("ascii"))
            out.extend(body)
            out.extend(b"\nendobj\n")

        xref_pos = len(out)
        out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

        out.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root {cat_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        )
        return bytes(out)
