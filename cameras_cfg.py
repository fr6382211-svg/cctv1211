"""Manajemen Multi-Kamera (1-4 kamera RTSP): kamera utama otomatis sinkron dengan .env,
kamera tambahan disimpan di data/cameras.json."""
import json
import re
import cam_net
import config as C


def _cfg_path():
    return C.DATA / "cameras.json"


def _slug(raw: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return s[:32] or "cam"


def list_cameras(include_secrets: bool = False) -> list[dict]:
    """Kembalikan daftar seluruh kamera (kamera utama dari .env + kamera tambahan dari cameras.json)."""
    C.reload_settings()
    cams: list[dict] = []
    if C.RTSP:
        info = cam_net.parse_rtsp(C.RTSP)
        cams.append({
            "id": C.CAMERA_ID,
            "name": "Kamera Utama",
            "primary": True,
            "enabled": True,
            "host": info["host"] if info["valid"] else "",
            "port": info["port"] if info["valid"] else 554,
            "path": info["path"] if info["valid"] else "/h264_stream",
            "masked_url": cam_net.mask_rtsp(C.RTSP),
            **({"rtsp_url": C.RTSP} if include_secrets else {}),
        })

    extras = []
    if not C.IS_VERCEL:
        try:
            raw = json.loads(_cfg_path().read_text(encoding="utf-8"))
            if isinstance(raw, list):
                extras = raw
        except Exception:
            extras = []

    seen = {c["id"] for c in cams}
    for ex in extras:
        cid = _slug(str(ex.get("id") or ex.get("name") or ""))
        if not cid or cid in seen:
            continue
        url = str(ex.get("rtsp_url") or "").strip()
        info = cam_net.parse_rtsp(url)
        seen.add(cid)
        cams.append({
            "id": cid,
            "name": str(ex.get("name") or cid).strip()[:40],
            "primary": False,
            "enabled": bool(ex.get("enabled", True)),
            "host": info["host"] if info["valid"] else "",
            "port": info["port"] if info["valid"] else 554,
            "path": info["path"] if info["valid"] else "/h264_stream",
            "masked_url": cam_net.mask_rtsp(url),
            **({"rtsp_url": url} if include_secrets else {}),
        })
    return cams


def get_camera(camera_id: str = "", include_secrets: bool = True) -> dict | None:
    cams = list_cameras(include_secrets=include_secrets)
    if not cams:
        return None
    if not camera_id:
        return cams[0]
    for c in cams:
        if c["id"] == camera_id:
            return c
    return cams[0]


def upsert_extra_camera(name: str, rtsp_url: str, camera_id: str = "", enabled: bool = True) -> dict:
    """Tambah atau perbarui kamera tambahan (maksimal 4 kamera total agar CPU laptop aman)."""
    url = (rtsp_url or "").strip()
    if not cam_net.parse_rtsp(url)["valid"]:
        raise ValueError("URL RTSP tidak valid (harus diawali rtsp:// dan memiliki IP kamera).")
    cid = _slug(camera_id or name)
    if cid == C.CAMERA_ID:
        raise ValueError("Gunakan menu Kamera Utama untuk mengubah kamera utama.")

    extras = []
    try:
        raw = json.loads(_cfg_path().read_text(encoding="utf-8"))
        if isinstance(raw, list):
            extras = raw
    except Exception:
        extras = []

    updated = False
    for ex in extras:
        if _slug(str(ex.get("id") or "")) == cid:
            ex["name"] = (name or cid).strip()[:40]
            ex["rtsp_url"] = url
            ex["enabled"] = bool(enabled)
            updated = True
            break
    if not updated:
        if len(extras) >= 3:
            raise ValueError("Maksimal 4 kamera aktif (1 utama + 3 tambahan) agar laptop tetap ringan.")
        extras.append({"id": cid, "name": (name or cid).strip()[:40], "rtsp_url": url, "enabled": bool(enabled)})

    C.atomic_write(_cfg_path(), json.dumps(extras, ensure_ascii=False, indent=2).encode("utf-8"))
    return get_camera(cid, include_secrets=False) or {"id": cid, "name": name}


def delete_extra_camera(camera_id: str) -> bool:
    cid = _slug(camera_id)
    if not cid or cid == C.CAMERA_ID:
        return False
    try:
        raw = json.loads(_cfg_path().read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return False
    except Exception:
        return False
    kept = [ex for ex in raw if _slug(str(ex.get("id") or "")) != cid]
    if len(kept) == len(raw):
        return False
    C.atomic_write(_cfg_path(), json.dumps(kept, ensure_ascii=False, indent=2).encode("utf-8"))
    return True


def live_jpg_path(camera_id: str = ""):
    if not camera_id or camera_id == C.CAMERA_ID:
        return C.DATA / "live.jpg"
    return C.DATA / f"live_{_slug(camera_id)}.jpg"
