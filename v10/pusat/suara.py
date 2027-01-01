"""Deteksi suara dari mikrofon kamera: kaca pecah, teriakan, alarm, tangisan, dan gonggongan.
Suaranya dinilai di laptop dan tidak disimpan terpisah; yang tersimpan hanya rekaman dan klip kejadian."""
from __future__ import annotations

import importlib.util
import subprocess
import threading
import time

from . import catat, models
from .camera import hub, reader
from .core import DATA, NO_WINDOW, cfg, find_tool, in_window, log
from .siren import siren

RATE, WINDOW = 16000, 15600
# nama: (nomor suara di YAMNet, yakin minimum, berapa jendela dari enam terakhir, tingkat, jeda detik, kalimat)
SOUNDS = {
    "Kaca pecah": ((437, 463), .35, 1, "waspada", 180, "🔊 Terdengar seperti kaca pecah."),
    "Teriakan": ((6, 9, 11), .4, 2, "waspada", 180, "🔊 Terdengar teriakan."),
    "Suara alarm": ((304, 382, 393, 394), .4, 3, "waspada", 600, "🔊 Terdengar suara alarm."),
    "Tangisan": ((19, 20), .3, 3, "normal", 600, "🔊 Terdengar tangisan."),
    "Gonggongan anjing": ((69, 70, 73), .55, 4, "normal", 900, "🔊 Anjing menggonggong terus."),
}
state = {"ready": False, "error": "", "last": "", "heard": 0.0}


class Ear:
    def __init__(self):
        self.model = None
        self.recent: list[dict] = []
        self.told: dict[str, float] = {}
        self.muted = 0.0      # sirine dan suara dari speaker kamera tidak dihitung

    def load(self) -> bool:
        if self.model is not None:
            return True
        # OpenVINO bisa mematikan program di prosesor yang terlalu tua. Dipakai hanya bila model orang sudah terbukti berjalan dengannya.
        if not importlib.util.find_spec("openvino") or not any((DATA / "models").glob("*_openvino_model/siap")):
            state["error"] = "Menunggu model orang siap"
            return False
        p = models.get("yamnet.tflite")
        if not p:
            state["error"] = models.errors.get("yamnet.tflite", "Model suara sedang diunduh")
            return False
        import openvino
        core = openvino.Core()
        self.model = core.compile_model(core.read_model(str(p)), "CPU", {"INFERENCE_NUM_THREADS": 1})
        state.update(ready=True, error="")
        return True

    def scores(self, x):
        return self.model(x)[0].ravel()

    def hear(self, x, now: float) -> str:
        """Nilai satu jendela suara. Mengembalikan nama suara bila baru saja dipastikan."""
        import numpy as np
        if siren.active:
            self.muted = now + 4
        if now < self.muted:
            self.recent.clear()
            return ""
        loud = float(np.sqrt(np.mean(x * x)))
        s = self.scores(x) if loud > .004 else None
        self.recent = (self.recent + [{n: float(max(s[i] for i in v[0])) if s is not None else 0.0 for n, v in SOUNDS.items()}])[-6:]
        for n, (_, least, times, _, rest, _) in SOUNDS.items():
            if sum(r[n] >= least for r in self.recent) >= times and now - self.told.get(n, 0) > rest:
                self.told[n] = now
                return n
        return ""

    def report(self, n: str, now: float):
        _, _, _, level, _, text = SOUNDS[n]
        late = in_window(cfg.night_start, cfg.night_end) or cfg.mode == "siaga"
        if n == "Kaca pecah" and late:
            level = "bahaya"
        state.update(last=n, heard=now)
        log.info("Suara: %s", n)
        catat.event("suara", n, level, ["jam rawan"] if late and level != "normal" else [], text, reader.frame if reader.online() else None, at=now,
                    buttons=[[("🎧 Dengar 10 detik", "listen:10"), ("🚨 Sirine", "siren:ask")]])

    def listen(self, stop: threading.Event):
        import numpy as np
        p = subprocess.Popen([find_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", hub.rtsp, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        beat = [time.time()]

        def guard():
            while p.poll() is None:
                if stop.is_set() or time.time() - beat[0] > 25 or not wanted():
                    p.kill()
                    return
                time.sleep(1)
        threading.Thread(target=guard, daemon=True).start()
        buf, hop = np.zeros(0, np.float32), WINDOW // 2
        try:
            while True:
                raw = p.stdout.read(hop * 4)
                if len(raw) < hop * 4:
                    return
                beat[0] = time.time()
                buf = np.concatenate([buf, np.frombuffer(raw, np.float32)])[-WINDOW:]
                if len(buf) == WINDOW:
                    n = self.hear(np.nan_to_num(buf).copy(), time.time())
                    if n:
                        self.report(n, time.time())
        finally:
            p.kill()
            p.wait()
            self.recent.clear()


ear = Ear()


def wanted() -> bool:
    return bool(cfg.detect_sound and cfg.mode != "privasi" and cfg.rtsp_url)


def loop(stop: threading.Event):
    stop.wait(45)
    while not stop.is_set():
        if not wanted() or not find_tool("ffmpeg") or not reader.online() or not hub.info()["audio"]:
            state.update(ready=False, error="" if not cfg.detect_sound else "Kamera tidak mengirim suara" if reader.online() else "Menunggu kamera")
            stop.wait(10)
            continue
        if not ear.load():
            stop.wait(60)
            continue
        state.update(ready=True, error="")
        ear.listen(stop)
        stop.wait(5)
