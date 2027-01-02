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
    parts = (("Versi", [f"{VERSION}, {time.strftime('%d/%m/%Y %H:%M:%S')}", release]), ("Disk dan memori", [*usage_text().splitlines(), memory()]), ("Isi laptop", big_text(last_scan()).splitlines()), ("Pengawas", guard[-80:]), ("Server di sekitar kegagalan terakhir", near[-260:]),
             ("Akhir tiap kali server berhenti", ends), ("Server terbaru", server[-60:]))
    return clean("\n".join("\n".join([f"===== {t} =====", *(x[:600] for x in rows), ""]) for t, rows in parts))


def size(p: pathlib.Path, until: float, skip: tuple = ()) -> int:
    """Ukuran isi folder. Pintasan folder Windows tidak diikuti, dan file OneDrive yang hanya ada di internet tidak dihitung."""
    total, todo = 0, [str(p)]
    while todo and time.time() < until:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        if e.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if e.path not in skip:
                                todo.append(e.path)
                        else:
                            total += st.st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


SCAN = DATA / "isi-laptop.json"
SCAN_MAX = 20 * 60            # laptop lama dengan ratusan ribu file butuh beberapa menit
_scanning = threading.Lock()


def big(root: pathlib.Path | None = None, seconds: float = SCAN_MAX) -> dict:
    """Folder dan file terbesar di disk ini, selain data CCTV. Hanya ukurannya yang dibaca, tidak ada yang dibuka atau dihapus."""
    root = root or pathlib.Path(DATA.anchor)
    end, rows, tops = time.time() + seconds, [], {}
    def inside(p: pathlib.Path) -> list[pathlib.Path]:
        try:
            return [x for x in p.iterdir() if not x.is_symlink()]
        except OSError:
            return []
    spots: list[tuple[str, str, pathlib.Path]] = []      # (kelompok, nama, alamat)
    order = {"users": 0, "windows": 1, "programdata": 2}
    for p in sorted(inside(root), key=lambda p: (order.get(p.name.lower(), 3), p.name)):
        low = p.name.lower()
        if low == "users":
            for home in inside(p):
                for x in inside(home):
                    deep = [(f"AppData/{y.name}/{z.name}", z) for y in inside(x) for z in inside(y)] if x.name.lower() == "appdata" else [(f"{x.name}/{z.name}", z) for z in inside(x)] if x in HOME.parents else [(x.name, x)]
                    spots += [(p.name, n, z) for n, z in deep]
        elif low in ("windows", "programdata") or low.startswith("program files"):
            spots += [(p.name, f"{p.name}/{x.name}", x) for x in inside(p)]
        else:
            spots.append((p.name, p.name, p))
    done = True
    mine = (str(HOME), str(OLD_DATA))      # data CCTV sudah dirinci di usage()
    for top, name, p in spots:
        if str(p) in mine:
            continue
        if time.time() > end:
            done = False
            break
        try:
            st = p.lstat()
            if getattr(st, "st_file_attributes", 0) & 0x400:
                continue
            n = size(p, end, mine) if p.is_dir() else st.st_size
        except OSError:
            continue
        tops[top] = tops.get(top, 0) + n
        if n > 300e6:
            rows.append([name, n])
    return {"at": time.time(), "done": done and time.time() <= end, "tops": sorted(tops.items(), key=lambda x: -x[1]), "rows": sorted(rows, key=lambda x: -x[1])}


def big_text(d: dict | None) -> str:
    """Kelompok besar dulu, lalu rinciannya. Kosong bila belum pernah dihitung."""
    if not d:
        return ""
    gb = lambda n: f"{n / 1e9:.1f} GB".replace(".", ",")
    used = shutil.disk_usage(DATA)
    tops = [(n, b) for n, b in d["tops"] if b > 300e6]
    alone = {n for n, _ in tops}
    rest = used.total - used.free - sum(b for _, b in d["tops"])
    lines = [f"📂 Isi laptop selain CCTV, dihitung {time.strftime('%d/%m %H:%M', time.localtime(d['at']))}", *(f"• {n}: {gb(b)}" for n, b in tops)]
    lines += [f"• Data CCTV dan yang tidak bisa dibaca: {gb(rest)}"] if rest > 300e6 else []
    lines += ["", "Rincian terbesar", *(f"• {n}: {gb(b)}" for n, b in [x for x in d["rows"] if x[0] not in alone][:15])]
    return "\n".join(lines + ([] if d["done"] else ["", "(Waktunya habis, jadi belum semua terhitung)"]))


def last_scan(days: float = 7) -> dict | None:
    d = _read(SCAN)
    return d if d.get("rows") is not None and time.time() - d.get("at", 0) < days * 86400 else None


def scan(tell=None) -> bool:
    """Hitung di belakang layar, lalu kirim hasilnya lewat tell. False bila hitungan lain masih berjalan."""
    if not _scanning.acquire(blocking=False):
        return False

    def go():
        try:
            d = big()
            _write(SCAN, d)
            for wait in (5, 60, 0) if tell else ():
                try:
                    tell(big_text(d))
                    break
                except Exception as e:      # internet putus sebentar
                    log.warning("Isi laptop belum terkirim: %s", mask(e)[:120])
                    time.sleep(wait)
        except Exception:
            log.exception("Isi laptop belum bisa dihitung")
        finally:
            _scanning.release()
    threading.Thread(target=go, daemon=True, name="isi-laptop").start()
    return True


def memory() -> str:
    from .models import free_ram
    return f"🧠 Memori kosong: {free_ram():.1f} GB".replace(".", ",")


NAMES = {"sweep180": "Video putaran sistem lama", "timelapse": "Gambar timelapse sistem lama", "audio_clean": "Video sementara sistem lama", "foto": "Foto sistem lama", "klip": "Klip sistem lama", "rekaman": "Rekaman sistem lama",
         "satpam/rekaman": "Rekaman baru yang menunggu dikirim", "satpam/media": "Foto dan klip", "satpam/models": "Model deteksi", "satpam/releases": "Versi yang terpasang", "satpam/tmp": "File sementara CCTV", "satpam/kilat": "Gambar per menit untuk video kilat", "satpam/laporan": "Laporan"}


def usage(seconds: float = 40) -> tuple[list[tuple[str, int]], bool]:
    """Isi disk milik CCTV per folder, dari yang terbesar, dan apakah hitungannya selesai."""
    end, got, loose, program = time.time() + seconds, [], 0, 0
    def each(base: pathlib.Path, prefix: str):
        nonlocal loose
        for p in base.iterdir() if base.is_dir() else ():
            if p == DATA:
                each(p, "satpam/")
                continue
            n = size(p, end) if p.is_dir() else p.lstat().st_size
            key = prefix + p.name
            if p.is_dir() or n > 200e6:
                got.append((NAMES.get(key, f"data/{key}"), n))
            else:
                loose += n
    try:
        each(OLD_DATA, "")
        for p in HOME.iterdir():
            if p != OLD_DATA:
                program += size(p, end) if p.is_dir() else p.lstat().st_size
    except OSError:
        pass
    got += [("Catatan CCTV", loose), ("Program CCTV", program), ("Folder sementara Windows", size(pathlib.Path(tempfile.gettempdir()), end))]
    return sorted(((n, b) for n, b in got if b > 50e6), key=lambda x: -x[1]), time.time() < end


def usage_text() -> str:
    du = shutil.disk_usage(DATA)
    gb = lambda n: f"{n / 1e9:.1f}".replace(".", ",") + " GB"
    rows, done = usage()
    rest = du.total - du.free - sum(b for _, b in rows)
    return "\n".join([f"💾 Disk laptop: sisa {gb(du.free)} dari {gb(du.total)}", *(f"• {n}: {gb(b)}" for n, b in rows), f"• Windows dan file lain: {gb(max(0, rest))}", *([] if done else ["(Belum semua sempat dihitung)"])])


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
