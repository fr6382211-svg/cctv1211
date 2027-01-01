"""Pintu dan pagar: setelah tempatnya ditandai dan keadaan tertutupnya disimpan, pagar yang lama terbuka dilaporkan.
Yang dibandingkan adalah bentuk garis di area itu, bukan terang gelapnya."""
from __future__ import annotations

import base64
import hashlib
import json
import time

from . import catat
from .core import cfg, in_window, log
from .store import db

META = "pintu_acuan"


def areas() -> list[dict]:
    return [z for z in cfg.zones if z["type"] == "pintu"]


def key(z: dict) -> str:
    return hashlib.sha1(json.dumps([[round(v, 3) for v in p] for p in z["points"]]).encode()).hexdigest()[:12]


def bounds(z: dict) -> tuple:
    xs, ys = [p[0] for p in z["points"]], [p[1] for p in z["points"]]
    return min(xs), min(ys), max(xs), max(ys)


def name(z: dict) -> str:
    return z.get("name") or "Pagar atau pintu"


def shape(frame, box=(0, 0, 1, 1), size=(28, 28)):
    """Garis tepi di dalam area, disamakan terangnya, sebagai deret angka."""
    import cv2
    import numpy as np
    h, w = frame.shape[:2]
    c = frame[int(box[1] * h):max(1, int(box[3] * h)), int(box[0] * w):max(1, int(box[2] * w))]
    if min(c.shape[:2]) < 12:
        raise ValueError("Area pintunya terlalu kecil")
    g = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (size[0] * 2, size[1] * 2), interpolation=cv2.INTER_AREA), (5, 5), 0).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    m = np.hypot(gx, gy)
    k = 1 / (m + m.mean() + 4)
    v = np.concatenate([cv2.resize(x * k, size, interpolation=cv2.INTER_AREA).ravel() for x in (gx, gy)])
    return np.clip(v * 100, -127, 127).astype(np.int8)


def pack(v) -> str:
    return base64.b64encode(v.tobytes()).decode()


def near(v, packed: str) -> float:
    """Kemiripan -1 sampai 1."""
    import numpy as np
    b = np.frombuffer(base64.b64decode(packed), np.int8).astype(np.float32)
    a = v.astype(np.float32)
    d = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(a @ b) / d if a.size == b.size and d > 1 else 0.0


def refs() -> dict:
    try:
        return json.loads(db.meta(META) or "{}")
    except ValueError:
        return {}


def keep(z: dict, state: str, light: str, v, at: str):
    d = {k: x for k, x in refs().items() if k in {key(a) for a in areas()} | {key(z)}}
    d.setdefault(key(z), {}).update({f"{state}-{light}": pack(v), "arah": at})
    db.set_meta(META, json.dumps(d))


class Doors:
    def __init__(self):
        self.state: dict[str, dict] = {}
        self.at = 0.0

    def save(self, n: int, state: str, frame, gray: bool, at: str) -> str:
        """Simpan keadaan sekarang sebagai contoh tertutup atau terbuka. n = nomor urut di antara area pintu."""
        zs = areas()
        if not 0 <= n < len(zs) or state not in ("tutup", "buka"):
            raise ValueError("Tandai pintunya dulu, lalu simpan zonanya")
        if at == "lain":
            raise ValueError("Kembalikan kamera ke posisi utama dulu, karena pintu hanya dijaga dari posisi itu")
        z = zs[n]
        v = shape(frame, bounds(z))
        light = "malam" if gray else "warna"
        d = refs().get(key(z), {})
        other = d.get(f"{'buka' if state == 'tutup' else 'tutup'}-{light}")
        if other and near(v, other) > .9:
            raise ValueError("Gambarnya sama dengan keadaan sebaliknya. Pastikan pintunya benar-benar sudah dibuka atau ditutup.")
        keep(z, state, light, v, at)
        self.state.pop(key(z), None)
        return f"{name(z)}: keadaan {'tertutup' if state == 'tutup' else 'terbuka'} tersimpan"

    @staticmethod
    def judge(v, ref: dict, light: str) -> bool | None:
        """True terbuka, False tertutup, None belum bisa dipastikan."""
        shut, wide = ref.get("tutup-" + light), ref.get("buka-" + light)
        if not shut:
            return None
        a = near(v, shut)
        if wide:
            b = near(v, wide)
            return None if abs(a - b) < .06 else b > a
        return False if a > .62 else True if a < .45 else None

    def tick(self, frame, gray: bool, busy: list, at: str, now: float):
        """Periksa tiap dua detik. busy: kotak orang dan kendaraan yang mungkin menutupi pintunya."""
        if now - self.at < 2 or not cfg.door_minutes:
            return
        self.at = now
        zs = areas()
        if not zs:
            return
        all_refs, light = refs(), "malam" if gray else "warna"
        for z in zs:
            k, box = key(z), bounds(z)
            ref = all_refs.get(k)
            if not ref or ref.get("arah", "utama") != at or any(b[0] < box[2] and b[2] > box[0] and b[1] < box[3] and b[3] > box[1] for b in busy):
                continue
            s = self.state.setdefault(k, {"open": None, "since": now, "hits": 0, "told": 0, "quiet": False, "shut": 0.0, "light": light})
            try:
                v = shape(frame, box)
            except ValueError:
                continue
            if "tutup-" + light not in ref:
                # Baru berganti ke gambar malam (atau siang) saat pintunya tertutup: simpan contohnya sendiri.
                if s["open"] is False and now - s["shut"] < 120:
                    keep(z, "tutup", light, v, at)
                continue
            is_open = self.judge(v, ref, light)
            if is_open is None:
                continue
            if is_open == s["open"]:
                s["hits"] = 0
            else:
                s["hits"] += 1
                if s["hits"] >= 3:
                    was, long = s["open"], now - s["since"]
                    s.update(open=is_open, since=now, hits=0, told=0, quiet=False)
                    if was and long > cfg.door_minutes * 60:
                        catat.alerts.send(f"✅ {name(z)} sudah tertutup lagi, setelah terbuka {round(long / 60)} menit.")
            if s["open"] is False:
                s["shut"] = now
            if s["open"] and not s["quiet"] and s["told"] < 3 and now - s["since"] > cfg.door_minutes * 60 + s["told"] * 1800:
                s["told"] += 1
                late = in_window(cfg.night_start, cfg.night_end)
                mins = round((now - s["since"]) / 60)
                log.info("%s terbuka %s menit", name(z), mins)
                catat.event("pintu", f"{name(z)} terbuka", "waspada", [f"terbuka {mins} menit"] + (["jam rawan"] if late else []), f"🚪 {name(z)} terbuka sudah {mins} menit.", frame, box,
                            [[("🔕 Jangan ingatkan lagi", f"pintu:{k}")]])

    def hush(self, k: str) -> str:
        s = self.state.get(k)
        if not s:
            return "Pintu itu sudah tidak dijaga"
        s["quiet"] = True
        return "🔕 Tidak diingatkan lagi sampai pintunya ditutup dan dibuka lagi"

    def view(self) -> list[dict]:
        d = refs()
        return [{"n": i, "name": name(z), "key": key(z), "shut": any(x.startswith("tutup") for x in d.get(key(z), {})), "open_ref": any(x.startswith("buka") for x in d.get(key(z), {})),
                 "open": self.state.get(key(z), {}).get("open"), "since": self.state.get(key(z), {}).get("since")} for i, z in enumerate(areas())]


doors = Doors()
