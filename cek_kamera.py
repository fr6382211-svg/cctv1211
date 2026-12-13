"""Tes koneksi kamera: mencoba beberapa path RTSP umum dan menyimpan 1 foto tes."""
import os
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
import pathlib
import urllib.parse
import cv2
import config as C

RTSP_COMMON_PATHS = ["/h264_stream", "/h264/ch1/main/av_stream", "/H.264", "/Streaming/Channels/101", "/live"]


def probe_camera(rtsp_url: str, save_path: pathlib.Path | None = None, log: bool = False) -> dict:
    u = urllib.parse.urlsplit(rtsp_url.strip())
    if u.scheme.lower() != "rtsp" or not u.hostname:
        return {"ok": False, "error": "URL RTSP tidak valid (harus diawali rtsp:// dan memiliki IP kamera)."}

    base = f"{u.scheme}://{u.netloc}"
    cand_paths = [p for p in ([u.path] + [x for x in RTSP_COMMON_PATHS if x != u.path]) if p]
    if not cand_paths:
        cand_paths = list(RTSP_COMMON_PATHS)

    open_prop = getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", None)
    read_prop = getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC", None)

    for p in cand_paths:
        if log:
            print(f"Mencoba {u.hostname}:{u.port or 554}{p} ...", flush=True)
        cap = cv2.VideoCapture(base + p, cv2.CAP_FFMPEG)
        if open_prop is not None:
            cap.set(open_prop, 6000)
        if read_prop is not None:
            cap.set(read_prop, 6000)
        ok, frame = cap.read() if cap.isOpened() else (False, None)
        cap.release()
        if ok and frame is not None:
            good, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if save_path is not None:
                cv2.imwrite(str(save_path), frame)
            h, w = frame.shape[:2]
            return {
                "ok": True,
                "url": base + p,
                "path": p,
                "width": int(w),
                "height": int(h),
                "jpg": jpg.tobytes() if good else b"",
            }

    return {
        "ok": False,
        "error": "Kamera tidak merespons. Cek IP kamera, RTSP aktif di aplikasi EZVIZ, kode verifikasi, dan jaringan.",
    }


if __name__ == "__main__":
    C.need_rtsp()
    out = C.DATA / "tes_kamera.jpg"
    res = probe_camera(C.RTSP, save_path=out, log=True)
    if res["ok"]:
        print(f"\nBERHASIL. Resolusi {res['width']}x{res['height']}. Foto tes: {out}")
        print(f"Pastikan RTSP_URL di .env memakai path: {res['path']}")
    else:
        print(f"\nSEMUA GAGAL. {res['error']}")
