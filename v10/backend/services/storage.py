"""Layanan Penyimpanan Cloud-First v10:
- Google Drive / Google One (OAuth2 resumable upload, auto-hapus lokal setelah aman di Drive,
  pembersihan kuota otomatis 100-200 GB, daftar file & streaming video HTTP Range)
- Cloudflare R2 (10 GB gratis, AWS SigV4 murni stdlib)"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import pathlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from .. import db
from ..settings import IS_VERCEL, atomic_write, cfg

_oauth = {"token": "", "exp": 0.0}
_folder_cache: dict[tuple[str, str], str] = {}
_sync_lock = threading.Lock()
_manifest_lock = threading.Lock()
_sync_stats = {"last_sync": "", "uploaded": 0, "deleted_local": 0, "freed_mb": 0.0, "last_error": "", "running": False}


def gdrive_configured() -> bool:
    return bool(cfg.GDRIVE_BACKUP_MODE != "off" and cfg.GDRIVE_CLIENT_ID and cfg.GDRIVE_CLIENT_SECRET and cfg.GDRIVE_REFRESH_TOKEN)


def r2_configured() -> bool:
    return bool(cfg.R2_BACKUP_MODE != "off" and cfg.R2_ENDPOINT and cfg.R2_BUCKET and cfg.R2_ACCESS_KEY_ID and cfg.R2_SECRET_ACCESS_KEY)


def _get_token() -> tuple[str, str]:
    now = time.time()
    if _oauth["token"] and _oauth["exp"] > now + 30:
        return _oauth["token"], ""
    form = urllib.parse.urlencode({
        "client_id": cfg.GDRIVE_CLIENT_ID,
        "client_secret": cfg.GDRIVE_CLIENT_SECRET,
        "refresh_token": cfg.GDRIVE_REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=form, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        tok = str(d.get("access_token") or "")
        if not tok:
            return "", "Token OAuth kosong"
        _oauth["token"] = tok
        _oauth["exp"] = now + float(d.get("expires_in") or 3500)
        return tok, ""
    except Exception as e:
        return "", str(e)


def _ensure_folder(tok: str, name: str, parent_id: str = "") -> str:
    clean = (name or "").strip().replace("'", "").replace("\\", "")
    if not clean:
        return parent_id
    key = (parent_id, clean)
    if key in _folder_cache:
        return _folder_cache[key]
    q_parts = [f"name='{clean}'", "mimeType='application/vnd.google-apps.folder'", "trashed=false"]
    if parent_id:
        q_parts.append(f"'{parent_id}' in parents")
    q = urllib.parse.quote(" and ".join(q_parts))
    try:
        req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files?q={q}&fields=files(id)&pageSize=1", headers={"Authorization": f"Bearer {tok}"})
        with urllib.request.urlopen(req, timeout=12.0) as r:
            files = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
        if files:
            fid = str(files[0]["id"])
            _folder_cache[key] = fid
            return fid
        meta = {"name": clean, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id:
            meta["parents"] = [parent_id]
        req2 = urllib.request.Request(
            "https://www.googleapis.com/drive/v3/files?fields=id",
            data=json.dumps(meta).encode("utf-8"),
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=12.0) as r:
            fid = str(json.loads(r.read().decode("utf-8", "ignore")).get("id") or "")
        if fid:
            _folder_cache[key] = fid
            return fid
    except Exception as e:
        _sync_stats["last_error"] = f"Folder Drive '{clean}': {str(e)[:140]}"
    return ""


def _target_folder(tok: str, subfolder: str) -> str:
    """ID folder tujuan, atau "" bila gagal. Jangan pernah mengembalikan folder lain sebagai pengganti:
    hasilnya dipakai juga untuk menghapus file saat pembersihan kuota."""
    root = cfg.GDRIVE_FOLDER_ID or _ensure_folder(tok, cfg.GDRIVE_FOLDER_NAME or "CCTV-Satpam", "")
    return _ensure_folder(tok, subfolder, root) if (subfolder and root) else root


def get_quota() -> dict:
    base = {
        "ok": False, "configured": gdrive_configured(), "used_gb": 0.0,
        "limit_gb": float(cfg.GDRIVE_QUOTA_GB), "pct": 0.0, "user_email": "",
        "delete_local": cfg.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD, "keep_pct": cfg.GDRIVE_QUOTA_KEEP_PCT,
    }
    if not gdrive_configured():
        return base
    tok, err = _get_token()
    if not tok:
        base["error"] = err
        return base
    try:
        req = urllib.request.Request("https://www.googleapis.com/drive/v3/about?fields=storageQuota,user(emailAddress)", headers={"Authorization": f"Bearer {tok}"})
        with urllib.request.urlopen(req, timeout=12.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        sq = d.get("storageQuota") or {}
        used = round(int(sq.get("usage") or 0) / (1024 ** 3), 2)
        lim_b = int(sq.get("limit") or 0)
        lim = round(lim_b / (1024 ** 3), 2) if lim_b > 0 else float(cfg.GDRIVE_QUOTA_GB)
        base.update({"ok": True, "used_gb": used, "limit_gb": lim, "pct": round((used / lim) * 100.0, 1) if lim else 0.0, "user_email": str((d.get("user") or {}).get("emailAddress") or "")})
        return base
    except Exception as e:
        base["error"] = str(e)
        return base


def list_drive_files(subfolder: str = "rekaman", limit: int = 50) -> dict:
    if not gdrive_configured():
        return {"ok": False, "files": [], "error": "Google Drive OAuth2 belum dikonfigurasi."}
    tok, err = _get_token()
    if not tok:
        return {"ok": False, "files": [], "error": err}
    fid = _target_folder(tok, subfolder)
    if not fid:
        return {"ok": False, "files": [], "error": _sync_stats["last_error"] or "Folder Google Drive tidak bisa dibuka."}
    q = urllib.parse.quote(f"'{fid}' in parents and trashed=false and mimeType!='application/vnd.google-apps.folder'")
    fields = urllib.parse.quote("files(id,name,mimeType,size,createdTime,webViewLink)")
    try:
        req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files?q={q}&orderBy=createdTime%20desc&pageSize={max(1, min(100, limit))}&fields={fields}", headers={"Authorization": f"Bearer {tok}"})
        with urllib.request.urlopen(req, timeout=15.0) as r:
            rows = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
        return {
            "ok": True,
            "folder": subfolder,
            "files": [
                {
                    "id": str(f.get("id") or ""),
                    "name": str(f.get("name") or ""),
                    "mime_type": str(f.get("mimeType") or ""),
                    "size_mb": round(int(f.get("size") or 0) / (1024 * 1024), 2),
                    "created_time": str(f.get("createdTime") or ""),
                    "web_url": str(f.get("webViewLink") or ""),
                }
                for f in rows
            ],
        }
    except Exception as e:
        return {"ok": False, "files": [], "error": str(e)}


def open_drive_stream(file_id: str, range_header: str = ""):
    tok, err = _get_token()
    if not tok:
        raise RuntimeError(err or "Token Google Drive tidak tersedia")
    hdrs = {"Authorization": f"Bearer {tok}"}
    if range_header:
        hdrs["Range"] = range_header
    req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(file_id, safe='')}?alt=media", headers=hdrs)
    return urllib.request.urlopen(req, timeout=40.0)


def upload_file_to_drive(local_path: pathlib.Path, subfolder: str, content_type: str = "video/mp4") -> tuple[bool, str]:
    if not (gdrive_configured() and local_path.is_file()):
        return False, "Tidak siap"
    tok, err = _get_token()
    if not tok:
        return False, err
    total = local_path.stat().st_size
    if total <= 0:
        return False, "File kosong"
    parent_id = _target_folder(tok, subfolder)
    if not parent_id:
        return False, _sync_stats["last_error"] or "Folder Google Drive tidak bisa dibuka."
    meta = {"name": local_path.name, "parents": [parent_id]}
    init_req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,size",
        data=json.dumps(meta).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": content_type,
            "X-Upload-Content-Length": str(total),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init_req, timeout=20.0) as r:
            up_url = r.headers.get("Location") or r.headers.get("location") or ""
        if not up_url:
            return False, "No resumable URL"
        chunk_sz = 4 * 1024 * 1024
        off = stalled = 0
        with local_path.open("rb") as fh:
            while off < total:
                fh.seek(off)
                chunk = fh.read(min(chunk_sz, total - off))
                if not chunk:
                    return False, "File berubah saat diunggah"
                put = urllib.request.Request(
                    up_url, data=chunk, method="PUT",
                    headers={"Content-Type": content_type, "Content-Length": str(len(chunk)), "Content-Range": f"bytes {off}-{off + len(chunk) - 1}/{total}"},
                )
                try:
                    with urllib.request.urlopen(put, timeout=90.0) as resp:
                        if resp.status not in (200, 201):
                            return False, f"HTTP {resp.status}"
                        # Hanya dianggap aman bila Drive mengonfirmasi file utuh (file lokal dihapus setelah ini).
                        info = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
                        if not info.get("id") or int(info.get("size") or total) != total:
                            return False, "Ukuran file di Drive tidak cocok"
                        return True, local_path.name
                except urllib.error.HTTPError as e:
                    if e.code != 308:
                        return False, f"HTTP {e.code}"
                    # Lanjut dari byte yang benar-benar sudah diterima Google.
                    m = re.search(r"bytes=0-(\d+)", e.headers.get("Range") or "")
                    new_off = int(m.group(1)) + 1 if m else 0
                    stalled = 0 if new_off > off else stalled + 1
                    if stalled >= 3:
                        return False, "Upload tidak maju"
                    off = new_off
        return False, "Drive tidak mengonfirmasi upload selesai"
    except Exception as e:
        return False, str(e)


def _manifest_path(target: str) -> pathlib.Path:
    return cfg.DATA_DIR / f"uploaded_{target}.json"


def _load_manifest(target: str) -> dict:
    """Catatan file yang sudah aman di cloud, supaya file yang tetap disimpan lokal tidak diunggah berulang."""
    try:
        d = json.loads(_manifest_path(target).read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("files"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"files": {}, "total_bytes": 0}


def _save_manifest(target: str, man: dict):
    with _manifest_lock:
        atomic_write(_manifest_path(target), json.dumps(man).encode("utf-8"))


def _pending_files(target: str, mode: str, man: dict) -> list[tuple[pathlib.Path, str, str]]:
    """Daftar (file, subfolder, mime) yang perlu dicadangkan sesuai mode: suspicious | all_clips | all_with_24h."""
    now = time.time()
    wanted = db.suspicious_uids() if mode == "suspicious" else None
    out: list[tuple[pathlib.Path, str, str]] = []
    seen: set[str] = set()
    for local_dir, sub, mime in (
        (cfg.DATA_DIR / "klip", "clips", "video/mp4"),
        (cfg.DATA_DIR / "foto", "photos", "image/jpeg"),
        (cfg.DATA_DIR / "rekaman", "rekaman", "video/mp4"),
    ):
        if not local_dir.is_dir() or (sub == "rekaman" and mode != "all_with_24h"):
            continue
        rows = []
        for p in local_dir.iterdir():
            try:
                st = p.stat()
            except OSError:
                continue
            if p.is_file() and not p.stem.endswith("_raw"):
                rows.append((st.st_mtime, st.st_size, p))
        rows.sort(key=lambda r: r[0])
        for mtime, size, p in (rows[:-1] if sub == "rekaman" else rows):  # segmen terakhir masih ditulis
            key = f"{sub}/{p.name}"
            seen.add(key)
            if size <= 0 or now - mtime < 25.0 or man["files"].get(key) == size:
                continue
            if wanted is not None and p.stem not in wanted:
                continue
            out.append((p, sub, mime))
    for key in [k for k in man["files"] if k not in seen and k.split("/")[0] in ("clips", "photos", "rekaman")]:
        man["files"].pop(key, None)
    return out


def sync_local_to_drive(delete_local: bool | None = None) -> dict:
    if IS_VERCEL or not gdrive_configured():
        return {"ok": False, "uploaded": 0, "deleted": 0, "error": "Google Drive belum siap."}
    if not _sync_lock.acquire(blocking=False):
        return {"ok": True, "uploaded": 0, "deleted": 0, "message": "Sync sedang berjalan."}
    _sync_stats["running"] = True
    do_del = cfg.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD if delete_local is None else bool(delete_local)
    uploaded = deleted = freed_b = 0
    err = ""
    man = _load_manifest("gdrive")
    per_sub: dict[str, int] = {}
    try:
        for fp, sub, mime in _pending_files("gdrive", cfg.GDRIVE_BACKUP_MODE, man):
            if per_sub.get(sub, 0) >= 10:
                continue
            per_sub[sub] = per_sub.get(sub, 0) + 1
            try:
                size = fp.stat().st_size
            except OSError:
                continue
            ok, msg = upload_file_to_drive(fp, sub, mime)
            if not ok:
                err = msg
                continue
            uploaded += 1
            man["files"][f"{sub}/{fp.name}"] = size
            # Foto & klip tetap di laptop (dipakai daftar kejadian dan laporan PDF); dibersihkan perf_guard setelah beberapa hari.
            if do_del and sub == "rekaman":
                try:
                    fp.unlink()
                    deleted += 1
                    freed_b += size
                except OSError:
                    pass
        _sync_stats["last_sync"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _sync_stats["uploaded"] += uploaded
        _sync_stats["deleted_local"] += deleted
        _sync_stats["freed_mb"] = round(_sync_stats["freed_mb"] + freed_b / (1024 * 1024), 2)
        _sync_stats["last_error"] = err
        res = {"ok": not (err and not uploaded), "uploaded": uploaded, "deleted": deleted, "freed_mb": round(freed_b / (1024 * 1024), 2)}
        if err:
            res["error"] = err
        return res
    finally:
        _save_manifest("gdrive", man)
        _sync_stats["running"] = False
        _sync_lock.release()


def sync_local_to_r2(limit: int = 20) -> dict:
    """Cadangkan klip & foto kejadian ke Cloudflare R2 sesuai R2_BACKUP_MODE, berhenti sebelum melewati kuota gratis."""
    if IS_VERCEL or not r2_configured():
        return {"ok": False, "uploaded": 0, "error": "R2 belum siap."}
    man = _load_manifest("r2")
    quota_b = int(cfg.R2_QUOTA_GB * (1024 ** 3) * 0.95)
    uploaded, err = 0, ""
    try:
        for fp, sub, mime in _pending_files("r2", cfg.R2_BACKUP_MODE, man)[:limit]:
            try:
                data = fp.read_bytes()
            except OSError:
                continue
            if man["total_bytes"] + len(data) > quota_b:
                err = f"Kuota R2 {cfg.R2_QUOTA_GB:g} GB hampir penuh, upload dihentikan."
                break
            ok, msg = r2_upload_bytes(data, f"{sub}/{fp.name}", mime)
            if not ok:
                err = msg
                break
            uploaded += 1
            man["files"][f"{sub}/{fp.name}"] = len(data)
            man["total_bytes"] += len(data)
        return {"ok": not err, "uploaded": uploaded, "error": err}
    finally:
        _save_manifest("r2", man)


def r2_upload_bytes(data: bytes, key: str, content_type: str = "application/octet-stream", *, ignore_mode: bool = False) -> tuple[bool, str]:
    if not ((ignore_mode or r2_configured()) and data):
        return False, "R2 belum aktif"
    ep = cfg.R2_ENDPOINT.rstrip("/")
    parsed = urllib.parse.urlsplit(ep)
    host = parsed.netloc
    uri = f"/{urllib.parse.quote(cfg.R2_BUCKET, safe='')}/{urllib.parse.quote(key.lstrip('/'), safe='/~-_.')}"
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date, d_stamp = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    ph = hashlib.sha256(data).hexdigest()
    ch = f"content-type:{content_type}\nhost:{host}\nx-amz-content-sha256:{ph}\nx-amz-date:{amz_date}\n"
    sh = "content-type;host;x-amz-content-sha256;x-amz-date"
    creq = "\n".join(["PUT", uri, "", ch, sh, ph])
    scope = f"{d_stamp}/auto/s3/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(creq.encode()).hexdigest()])
    def _s(k, m): return hmac.new(k, m.encode(), hashlib.sha256).digest()
    sig = hmac.new(_s(_s(_s(_s(("AWS4" + cfg.R2_SECRET_ACCESS_KEY).encode(), d_stamp), "auto"), "s3"), "aws4_request"), sts.encode(), hashlib.sha256).hexdigest()
    hdrs = {
        "Content-Type": content_type, "x-amz-content-sha256": ph, "x-amz-date": amz_date,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={cfg.R2_ACCESS_KEY_ID}/{scope}, SignedHeaders={sh}, Signature={sig}",
    }
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{parsed.scheme}://{host}{uri}", data=data, headers=hdrs, method="PUT"), timeout=30.0) as r:
            return r.status in (200, 201, 204), key
    except Exception as e:
        return False, str(e)


def r2_summary() -> dict:
    return {
        "configured": r2_configured(),
        "mode": cfg.R2_BACKUP_MODE,
        "endpoint": cfg.R2_ENDPOINT,
        "bucket": cfg.R2_BUCKET,
        "public_url": cfg.R2_PUBLIC_URL,
        "quota_gb": float(cfg.R2_QUOTA_GB),
        "has_keys": bool(cfg.R2_ACCESS_KEY_ID and cfg.R2_SECRET_ACCESS_KEY),
    }


def r2_test_connection() -> tuple[bool, str]:
    if not (cfg.R2_ENDPOINT and cfg.R2_BUCKET and cfg.R2_ACCESS_KEY_ID and cfg.R2_SECRET_ACCESS_KEY):
        return False, "Lengkapi Endpoint, Bucket, Access Key, & Secret Key R2 terlebih dahulu."
    sample = f"CCTV Satpam v11 R2 OK ({datetime.datetime.now().isoformat()})\n".encode("utf-8")
    ok, msg = r2_upload_bytes(sample, "_healthcheck/v11.txt", "text/plain", ignore_mode=True)
    return (True, f"Koneksi Cloudflare R2 bucket '{cfg.R2_BUCKET}' berhasil!") if ok else (False, msg)


def cleanup_drive_quota(force: bool = False) -> dict:
    q = get_quota()
    if not q.get("ok"):
        return {"ok": False, "deleted": 0, "error": q.get("error", "Kuota tidak tersedia")}
    if not force and q["pct"] < cfg.GDRIVE_QUOTA_KEEP_PCT:
        return {"ok": True, "deleted": 0, "pct": q["pct"], "message": "Kuota Drive masih aman."}
    tok, err = _get_token()
    if not tok:
        return {"ok": False, "deleted": 0, "error": err}
    deleted = freed_b = 0
    for sub in ("rekaman", "clips"):
        fid = _target_folder(tok, sub)
        if not fid:
            continue
        query = urllib.parse.quote(f"'{fid}' in parents and trashed=false and mimeType!='application/vnd.google-apps.folder'")
        try:
            req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files?q={query}&orderBy=createdTime%20asc&pageSize=20&fields=files(id,size)", headers={"Authorization": f"Bearer {tok}"})
            with urllib.request.urlopen(req, timeout=15.0) as r:
                oldest = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
        except Exception:
            oldest = []
        for f in oldest:
            try:
                dreq = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{f['id']}", headers={"Authorization": f"Bearer {tok}"}, method="DELETE")
                with urllib.request.urlopen(dreq, timeout=15.0) as dr:
                    if dr.status in (200, 204):
                        deleted += 1
                        freed_b += int(f.get("size") or 0)
            except Exception:
                pass
            if deleted >= 15:
                break
        if deleted >= 15:
            break
    return {"ok": True, "deleted": deleted, "freed_mb": round(freed_b / (1024 * 1024), 2)}


def list_local_recordings(limit: int = 60) -> list[dict]:
    rec_dir = cfg.DATA_DIR / "rekaman"
    if not rec_dir.is_dir():
        return []
    files = sorted([p for p in rec_dir.glob("*.mp4") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, min(120, limit))]
    out = []
    for p in files:
        st = p.stat()
        out.append({
            "name": p.name,
            "size_mb": round(st.st_size / (1024 * 1024), 2),
            "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "url": f"/api/media/rekaman/{p.name}",
        })
    return out


def start_sync_thread():
    def _loop():
        time.sleep(25)
        last_cleanup = 0.0
        while True:
            try:
                if gdrive_configured():
                    sync_local_to_drive()
                    if cfg.GDRIVE_AUTO_CLEANUP and time.time() - last_cleanup >= 3600:
                        last_cleanup = time.time()
                        cleanup_drive_quota()
            except Exception as e:
                _sync_stats["last_error"] = str(e)[:180]
            try:
                if r2_configured():
                    sync_local_to_r2()
            except Exception as e:
                _sync_stats["last_error"] = str(e)[:180]
            time.sleep(90)
    threading.Thread(target=_loop, daemon=True, name="v10-gdrive-sync").start()
