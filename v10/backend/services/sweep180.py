"""Layanan Rekam Sweep 180° Otomatis Tiap 45 Menit (CCTV Satpam v18.3).
Alur wajib setiap siklus:
1) Mulai merekam MP4 dari go2rtc lokal (FFmpeg -c copy / faststart)
2) Putar kamera dari posisi Default -> KIRI penuh
3) Putar kamera dari KIRI -> KANAN 180°
4) WAJIB kembalikan kamera ke posisi SEMULA (Home Preset bila tersimpan, atau balik arah tepat ke tengah!)
5) Kirim video MP4 Sweep 180° langsung ke Telegram & Discord."""
from __future__ import annotations

import datetime
import pathlib
import subprocess
import threading
import time
from .. import db
from ..settings import IS_VERCEL, cfg, find_ffmpeg
from ..video.hub import hub
from . import notifier, ptz


class Sweep180Service:
    def __init__(self, move_fn=None, home_fn=None, send_tg_fn=None, send_dc_fn=None, is_busy_fn=None):
        self._move_fn = move_fn
        self._home_fn = home_fn
        self._send_tg_fn = send_tg_fn
        self._send_dc_fn = send_dc_fn
        self._is_busy_fn = is_busy_fn
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = {
            "enabled": cfg.SWEEP_180_ENABLED,
            "interval_min": cfg.SWEEP_180_INTERVAL_MIN,
            "half_sec": cfg.SWEEP_180_HALF_SEC,
            "running": False,
            "cycles": 0,
            "last_time": "",
            "last_file": "",
            "last_size_mb": 0.0,
            "last_msg": "Menunggu jadwal Sweep 180° (tiap 45 menit)",
            "last_channels": {},
            "returned_home": False,
        }

    def out_dir(self) -> pathlib.Path:
        d = cfg.DATA_DIR / "sweep180"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_videos(self, limit: int = 12) -> list[dict]:
        d = self.out_dir()
        files = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, min(50, limit))]
        out = []
        for p in files:
            st = p.stat()
            out.append({
                "name": p.name,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "url": f"/api/media/sweep180/{p.name}",
            })
        return out

    def status(self) -> dict:
        d = dict(self.state)
        d.update({
            "enabled": bool(cfg.SWEEP_180_ENABLED),
            "interval_min": int(cfg.SWEEP_180_INTERVAL_MIN),
            "half_sec": float(cfg.SWEEP_180_HALF_SEC),
            "send_discord": bool(cfg.SWEEP_180_SEND_DISCORD),
            "send_telegram": bool(cfg.SWEEP_180_SEND_TELEGRAM),
            "total_saved": len(list(self.out_dir().glob("*.mp4"))) if not IS_VERCEL else 0,
        })
        return d

    def _do_move(self, direction: str, duration: float) -> tuple[bool, str]:
        if callable(self._move_fn):
            r = self._move_fn(direction, duration)
            return bool(r.get("ok")), str(r.get("message") or r.get("error") or "")
        r = ptz.onvif_move(cfg.RTSP_URL, direction, speed=0.75, duration=duration)
        return bool(r.get("ok")), str(r.get("message") or r.get("error") or "")

    def _return_home(self, net_right_sec: float, anchor_token: str = "") -> tuple[bool, str]:
        """net_right_sec: selisih gerak kanan - kiri; positif = kamera berakhir di kanan posisi semula."""
        if callable(self._home_fn):
            r = self._home_fn()
            return bool(r.get("ok")), str(r.get("message") or r.get("error") or "Home")
        # 1) Prioritas utama: kembali ke posisi Home preset tersimpan user
        if db.get_home_preset():
            r = ptz.goto_home_preset()
            if r.get("ok"):
                return True, f"Kembali presisi ke posisi Home ('{r.get('preset', {}).get('name', 'Home')}')"
        # 2) Prioritas kedua: kembali ke anchor ONVIF sementara yang disimpan sebelum sweep dimulai!
        if anchor_token:
            r_anc = ptz.onvif_goto_preset(cfg.RTSP_URL, anchor_token)
            if r_anc.get("ok"):
                return True, "Kembali presisi ke posisi semula (ONVIF Anchor)"
        # 3) Cadangan: balik arah sebanyak selisih gerakan yang benar-benar terjadi
        rem = abs(net_right_sec)
        if rem <= 0.15:
            return True, "Kamera tetap di posisi semula"
        back = "left" if net_right_sec > 0 else "right"
        ok, msg = False, ""
        total = rem
        while rem > 0.15:
            step = min(3.0, rem)
            ok, msg = self._do_move(back, step)
            if not ok:
                break
            rem -= step
        return ok, f"Kembali ke posisi semula ({total:.1f} dtk)" if ok else msg

    def run_sweep_once(self, *, record_video: bool = True, dry_run: bool = False) -> dict:
        if IS_VERCEL:
            return {"ok": False, "message": "Sweep 180° berjalan di laptop server rumah."}
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "message": "Sweep 180° sedang berlangsung, tunggu selesai."}
        if not ptz.sequence_lock.acquire(blocking=False):
            self._lock.release()
            return {"ok": False, "busy": True, "message": "Kamera sedang berpatroli, tunggu sebentar."}

        half = max(1.0, min(6.0, float(cfg.SWEEP_180_HALF_SEC or 2.8)))
        total_rec_sec = int(min(30, max(12, round(half * 4.0 + 6.0))))
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out_path = self.out_dir() / f"sweep180_{stamp}.mp4"
        ff_proc: subprocess.Popen | None = None
        moved_left_ok = False
        moved_left_sec = moved_right_sec = 0.0
        returned_ok = False
        return_msg = ""
        ptz_note = ""

        self.state["running"] = True
        # 1b) Simpan jangkar (anchor) posisi awal persis sebelum bergerak agar pasti kembali presisi!
        anchor_tok = ""
        if not dry_run and not db.get_home_preset():
            try:
                anc = ptz.onvif_set_preset(cfg.RTSP_URL, "__sweep_origin")
                if anc.get("ok") and anc.get("token"):
                    anchor_tok = str(anc["token"])
            except Exception:
                anchor_tok = ""

        try:
            # 1) Mulai rekam video MP4 dari go2rtc lokal (0 beban ekstra ke kamera)
            if record_video and not dry_run:
                ff = find_ffmpeg()
                src = hub.local_rtsp_url() if hub.is_api_up(0.6) else cfg.RTSP_URL
                if ff and src:
                    cmd = [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-fflags", "+genpts",
                        "-rtsp_transport", "tcp", "-i", src,
                        "-t", str(total_rec_sec),
                        "-c:v", "copy", "-an",
                        "-movflags", "+frag_keyframe+empty_moov+faststart",
                        str(out_path),
                    ]
                    try:
                        ff_proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    except Exception:
                        ff_proc = None

            if not dry_run:
                time.sleep(0.8)

            # 2) Gerakan 180°: Default -> KIRI -> KANAN penuh
            try:
                seg_l = min(3.0, half)
                ok_l, msg_l = self._do_move("left", seg_l)
                moved_left_ok = ok_l
                moved_left_sec = seg_l if ok_l else 0.0
                if ok_l and half > 3.0:
                    seg_l2 = min(3.0, half - 3.0)
                    moved_left_sec += seg_l2 if self._do_move("left", seg_l2)[0] else 0.0
                if not dry_run:
                    time.sleep(0.7)
                if ok_l:
                    # Kiri penuh -> Kanan penuh (2 * half = 180°)
                    full_r = half * 2.0
                    rem = full_r
                    while rem > 0.15:
                        step = min(3.0, rem)
                        ok_r, _ = self._do_move("right", step)
                        if not ok_r:
                            break
                        moved_right_sec += step
                        rem -= step
                    if not dry_run:
                        time.sleep(0.7)
                    ptz_note = "Sweep 180° (Kiri → Kanan) selesai"
                else:
                    ptz_note = f"PTZ gagal mulai: {msg_l}"
            finally:
                # 3) WAJIB kembali ke posisi semula/Home apa pun yang terjadi!
                returned_ok, return_msg = self._return_home(moved_right_sec - moved_left_sec, anchor_token=anchor_tok)
                if not dry_run:
                    time.sleep(1.0)

            if anchor_tok and returned_ok:
                time.sleep(4.0)  # kamera perlu sampai dulu sebelum jangkar sementara dihapus dari memorinya
                ptz.onvif_remove_preset(cfg.RTSP_URL, anchor_tok)

            # 4) Tunggu perekaman FFmpeg selesai rapi (hentikan lembut dengan 'q' agar atom MP4 selalu utuh)
            if ff_proc is not None:
                try:
                    ff_proc.wait(timeout=max(10, total_rec_sec + 8))
                except subprocess.TimeoutExpired:
                    try:
                        if ff_proc.stdin:
                            ff_proc.stdin.write(b"q\n")
                            ff_proc.stdin.flush()
                        ff_proc.wait(timeout=4)
                    except Exception:
                        ff_proc.terminate()
                        try:
                            ff_proc.wait(timeout=3)
                        except Exception:
                            ff_proc.kill()

            has_vid = out_path.is_file() and out_path.stat().st_size > 15_000
            size_mb = round(out_path.stat().st_size / (1024 * 1024), 2) if has_vid else 0.0

            # 5) Kirim ke Telegram & Discord
            channels = {"telegram": False, "discord": False}
            now_s = datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S")
            cap = (
                f"🎥 Rekaman Sweep 180° Otomatis ({now_s})\n"
                f"• Gerakan: {'✅ ' + ptz_note if moved_left_ok else '⚠️ ' + ptz_note}\n"
                f"• Posisi Akhir: {'🏠 ' + return_msg if returned_ok else '⚠️ ' + return_msg}\n"
                f"• Ukuran: {size_mb} MB (jadwal tiap {cfg.SWEEP_180_INTERVAL_MIN} menit)"
            )
            if has_vid and not dry_run:
                if cfg.SWEEP_180_SEND_TELEGRAM:
                    if callable(self._send_tg_fn):
                        channels["telegram"] = bool(self._send_tg_fn(out_path, cap))
                    else:
                        channels["telegram"] = notifier.send_telegram_video(out_path, cap)
                if cfg.SWEEP_180_SEND_DISCORD:
                    if callable(self._send_dc_fn):
                        channels["discord"] = bool(self._send_dc_fn(out_path, cap))
                    else:
                        ok_d, _ = notifier.send_discord_video(out_path, "🎥 Rekaman Sweep 180° CCTV", cap)
                        channels["discord"] = ok_d

            summary = f"{ptz_note} · {return_msg}" + (f" · Video {size_mb} MB" if has_vid else "")
            self.state.update({
                "cycles": self.state["cycles"] + 1,
                "last_time": datetime.datetime.now().strftime("%H:%M:%S"),
                "last_file": out_path.name if has_vid else "",
                "last_size_mb": size_mb,
                "last_msg": summary,
                "last_channels": channels,
                "returned_home": returned_ok,
            })
            try:
                db.record_audit("system", "system", "sweep_180", summary[:220])
            except Exception:
                pass
            return {
                "ok": bool(has_vid or moved_left_ok),
                "ptz_ok": moved_left_ok,
                "returned_home": returned_ok,
                "video_saved": has_vid,
                "file": out_path.name if has_vid else "",
                "size_mb": size_mb,
                "channels": channels,
                "message": summary,
            }
        finally:
            self.state["running"] = False
            ptz.sequence_lock.release()
            self._lock.release()

    def start(self):
        if IS_VERCEL:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="v18-sweep180")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        last_run = time.time()  # tunggu 1 interval penuh dulu setelah boot
        while not self._stop.is_set():
            try:
                if cfg.SWEEP_180_ENABLED:
                    if time.time() - last_run >= cfg.SWEEP_180_INTERVAL_MIN * 60:
                        busy = callable(self._is_busy_fn) and self._is_busy_fn()
                        if busy:
                            self.state["last_msg"] = "Sweep 180° ditunda sebentar (ada orang/sirine aktif)"
                        else:
                            if not self.run_sweep_once().get("busy"):
                                last_run = time.time()
            except Exception:
                pass
            self._stop.wait(25.0)


sweep180 = Sweep180Service()
