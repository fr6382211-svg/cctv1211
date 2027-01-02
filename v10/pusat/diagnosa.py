"""Catatan untuk mencari sebab gangguan: kenapa versi baru gagal menyala, dan apa yang memenuhi disk. Token dan password dibuang dulu."""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import tempfile
import threading
import time

from . import VERSION
from .core import DATA, FIELDS, HOME, MEDIA, OLD_DATA, RECORDINGS, TMP, cfg, log, mask

TOLD = DATA / "gagal-dikabarkan.json"
TRY = DATA / "mulai.json"


def clean(text: str) -> str:
    text = mask(text)
    for f in FIELDS:
        v = str(getattr(cfg, f.key, "") or "")
        if f.kind == "secret" or f.key in ("rtsp_url", "ezviz_account"):
            for part in {v, *re.split(r"[,\s]+", v)}:
                if len(part) >= 5:
                    text = text.replace(part, "***")
    return text


def _lines(name: str, most: int = 1_500_000) -> list[str]:
    try:
        with (DATA / name).open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - most))
            return fh.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []


def _stamp(line: str) -> float:
    try:
        return time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return 0.0


def logs() -> str:
    """Bagian catatan yang berguna: pengawas, sekitar kegagalan terakhir, dan akhir tiap kali server berhenti."""
    guard, server = _lines("pengawas.log"), _lines("server.log")
    if len(server) < 200:
        server = _lines("server.log.1") + server
    fail = next((_stamp(x) for x in reversed(guard) if re.search(r"gagal|macet|crash|never", x)), 0.0)
    near, at = [], 0.0
    for x in server:
        at = _stamp(x) or at       # baris lanjutan (traceback) ikut waktu baris di atasnya
        if fail and fail - 420 <= at <= fail + 30:
            near.append(x)
    out = _lines("server-keluaran.log")
    starts = [i for i, x in enumerate(out) if re.match(r"Satpam [\d.]+ menyala", x)][-6:] + [len(out)]
    ends = [x for i in starts for x in ["", f"... sebelum baris {i}", *out[max(0, i - 45):i + 1]]]
    try:
        release = (DATA / "release.json").read_text(encoding="utf-8")
    except OSError:
        release = "-"
    parts = (("Versi", [f"{VERSION}, {time.strftime('%d/%m/%Y %H:%M:%S')}", release]), ("Disk", usage_text().splitlines()), ("Pengawas", guard[-80:]), ("Server di sekitar kegagalan terakhir", near[-260:]),
             ("Akhir tiap kali server berhenti", ends), ("Server terbaru", server[-60:]))
    return clean("\n".join("\n".join([f"===== {t} =====", *(x[:600] for x in rows), ""]) for t, rows in parts))


def size(p: pathlib.Path, until: float) -> int:
    total = 0
    for base, _, files in os.walk(p):
        if time.time() > until:
            break
        for f in files:
            try:
                total += os.lstat(os.path.join(base, f)).st_size
            except OSError:
                pass
    return total


def usage(seconds: float = 12) -> list[tuple[str, int]]:
    """Isi disk milik CCTV, dari yang terbesar. File lain di laptop tidak dibuka, hanya folder sementara Windows yang ikut dihitung."""
    end = time.time() + seconds
    spots = [("Rekaman baru yang menunggu dikirim", RECORDINGS), ("Rekaman sistem lama yang menunggu dikirim", OLD_DATA / "rekaman"), ("Foto dan klip", MEDIA), ("Foto dan klip sistem lama", OLD_DATA / "foto"), ("Klip sistem lama", OLD_DATA / "klip"),
             ("Model deteksi", DATA / "models"), ("Versi yang terpasang", DATA / "releases"), ("File sementara CCTV", TMP), ("Laporan dan gambar per menit", DATA / "laporan")]
    got = [(n, size(p, end)) for n, p in spots if p.is_dir()]
    both = size(OLD_DATA, end)
    got.append(("Catatan dan lainnya milik CCTV", max(0, both - sum(b for _, b in got))))
    got.append(("Program CCTV", max(0, size(HOME, end) - (both if OLD_DATA.is_relative_to(HOME) else 0))))
    got.append(("Folder sementara Windows", size(pathlib.Path(tempfile.gettempdir()), end)))
    return sorted(((n, b) for n, b in got if b > 50e6), key=lambda x: -x[1])


def usage_text() -> str:
    du = shutil.disk_usage(DATA)
    gb = lambda n: f"{n / 1e9:.1f}".replace(".", ",") + " GB"
    rows = usage()
    rest = du.total - du.free - sum(b for _, b in rows)
    return "\n".join([f"💾 Disk laptop: sisa {gb(du.free)} dari {gb(du.total)}", *(f"• {n}: {gb(b)}" for n, b in rows), f"• Windows dan file lain: {gb(max(0, rest))}"])


def send(caption: str) -> None:
    """Langsung ke Telegram tanpa antrean, supaya tetap sampai walau bagian lain tidak jadi menyala."""
    from .alerts import tg
    name = f"catatan-cctv-{time.strftime('%Y%m%d-%H%M')}.txt"
    tg("sendDocument", file=("document", name, logs().encode()), chat_id=cfg.telegram_chat.split(",")[0].strip(), caption=caption[:1000])


def _read(p: pathlib.Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p: pathlib.Path, d: dict):
    try:
        p.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def early() -> threading.Thread | None:
    """Dipanggil paling awal. Mengirim catatan bila versi sebelumnya gagal, atau bila versi ini sendiri sudah pernah gagal menyala."""
    from .supervisor import load_state
    st = load_state()
    sha = st.get("current") or ""
    tries = _read(TRY)
    n = tries.get("n", 0) + 1 if tries.get("sha") == sha and sha and st.get("good") != sha else 1
    _write(TRY, {"sha": sha, "n": n})
    bad = (st.get("bad") or [""])[-1]
    told = _read(TOLD)
    what = ""
    if n == 2:
        what, key = f"⚠️ Versi {VERSION} berhenti pada percobaan pertama dan sedang dicoba lagi.", f"{sha}-2"
    elif bad and told.get("key") != bad:
        what, key = f"🧾 Catatan kenapa versi {bad[:7]} gagal menyala.", bad
    if not what or told.get("key") == key or not (cfg.telegram_token and cfg.telegram_chat):
        return None

    def go():
        for wait in (0, 20, 60):
            time.sleep(wait)
            try:
                send(what + " Kirim file ini ke Claude supaya sebabnya bisa dicari. Token dan password sudah dibuang.")
                _write(TOLD, {"key": key})
                return
            except Exception as e:
                log.warning("Catatan kegagalan belum terkirim: %s", mask(e)[:120])
    t = threading.Thread(target=go, daemon=True, name="diagnosa")
    t.start()
    return t
