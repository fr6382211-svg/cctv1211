"""Backup Cloud Google Drive / Google One (memakai kuota 15 GB gratis hingga 2 TB Google One)
murni Python stdlib. Mendukung 2 mode:
1) Google Apps Script Web App (paling mudah: 1 URL, tidak pernah expired, tanpa kartu kredit)
2) Google Drive API v3 OAuth2 Refresh Token (mendukung unggah video besar)."""
import base64
import datetime
import json
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import config as C

_oauth_token_cache = {"token": "", "exp": 0.0}

APPS_SCRIPT_TEMPLATE = r"""// Tempel kode ini di https://script.google.com -> Proyek Baru
// Lalu klik Terapkan (Deploy) -> Deployment baru -> Aplikasi web:
//   Jalankan sebagai: Saya (Me)
//   Yang memiliki akses: Siapa saja (Anyone)
// Salin URL Web App hasilnya ke Pengaturan CCTV Satpam -> Google Drive / Google One.

const ROOT_FOLDER_NAME = 'CCTV-Satpam';
const SECRET_TOKEN = ''; // Opsional: isi token rahasia yang sama dengan di dashboard CCTV

function getOrCreateFolder(parent, name) {
  const it = parent.getFoldersByName(name);
  return it.hasNext() ? it.next() : parent.createFolder(name);
}

function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents || '{}');
    if (SECRET_TOKEN && body.token !== SECRET_TOKEN) {
      return ContentService.createTextOutput(JSON.stringify({ ok: false, error: 'Token tidak cocok' }))
        .setMimeType(ContentService.MimeType.JSON);
    }
    const root = body.folder_id
      ? DriveApp.getFolderById(body.folder_id)
      : getOrCreateFolder(DriveApp.getRootFolder(), body.folder || ROOT_FOLDER_NAME);
    const sub = body.subfolder ? getOrCreateFolder(root, body.subfolder) : root;
    const bytes = Utilities.base64Decode(body.data_b64 || '');
    const blob = Utilities.newBlob(bytes, body.mime_type || 'application/octet-stream', body.filename || 'cctv_file.bin');
    const file = sub.createFile(blob);
    return ContentService.createTextOutput(JSON.stringify({
      ok: true,
      id: file.getId(),
      name: file.getName(),
      url: file.getUrl()
    })).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({ ok: false, error: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}
"""


def is_configured() -> bool:
    if C.GDRIVE_BACKUP_MODE == "off":
        return False
    if C.GDRIVE_WEBHOOK_URL:
        return True
    return bool(C.GDRIVE_CLIENT_ID and C.GDRIVE_CLIENT_SECRET and C.GDRIVE_REFRESH_TOKEN)


def active_method() -> str:
    if C.GDRIVE_WEBHOOK_URL:
        return "apps_script"
    if C.GDRIVE_CLIENT_ID and C.GDRIVE_CLIENT_SECRET and C.GDRIVE_REFRESH_TOKEN:
        return "oauth"
    return "none"


def _upload_via_apps_script(data: bytes, filename: str, content_type: str, subfolder: str) -> tuple[bool, str]:
    # Apps Script memiliki batas ukuran body HTTP ~25 MB (aman hingga ~18 MB mentah sebelum base64)
    if len(data) > 18 * 1024 * 1024:
        return False, "File terlalu besar untuk Apps Script (>18 MB). Gunakan mode OAuth2 API atau Google Drive Desktop."
    payload = {
        "token": C.GDRIVE_WEBHOOK_SECRET,
        "folder": C.GDRIVE_FOLDER_NAME or "CCTV-Satpam",
        "folder_id": C.GDRIVE_FOLDER_ID,
        "subfolder": subfolder,
        "filename": filename,
        "mime_type": content_type,
        "data_b64": base64.b64encode(data).decode("ascii"),
    }
    req = urllib.request.Request(
        C.GDRIVE_WEBHOOK_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "CCTVSatpam-GDrive/4.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=40.0) as r:
            raw = r.read().decode("utf-8", "ignore").strip()
            try:
                res = json.loads(raw)
                if res.get("ok"):
                    return True, str(res.get("url") or res.get("id") or filename)
                return False, str(res.get("error") or "Apps Script menolak unggahan.")
            except Exception:
                if r.status in (200, 201) and "<!DOCTYPE html" not in raw[:80]:
                    return True, filename
                return False, "Respon Apps Script tidak valid (pastikan akses Web App disetel ke 'Anyone / Siapa saja')."
    except urllib.error.HTTPError as e:
        return False, f"Google Apps Script HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:140]}"
    except Exception as e:
        return False, f"Gagal mengunggah ke Google Drive Apps Script: {e}"


def _get_oauth_access_token() -> tuple[str, str]:
    now = time.time()
    if _oauth_token_cache["token"] and _oauth_token_cache["exp"] > now + 30:
        return _oauth_token_cache["token"], ""
    form = urllib.parse.urlencode({
        "client_id": C.GDRIVE_CLIENT_ID,
        "client_secret": C.GDRIVE_CLIENT_SECRET,
        "refresh_token": C.GDRIVE_REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "CCTVSatpam-GDrive/4.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
            tok = str(d.get("access_token") or "")
            if not tok:
                return "", "Google OAuth tidak mengembalikan access_token."
            _oauth_token_cache["token"] = tok
            _oauth_token_cache["exp"] = now + float(d.get("expires_in") or 3500)
            return tok, ""
    except urllib.error.HTTPError as e:
        return "", f"Google OAuth HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:140]}"
    except Exception as e:
        return "", f"Gagal refresh token Google Drive: {e}"


_subfolder_cache: dict[tuple[str, str], str] = {}


def _ensure_oauth_folder(tok: str, name: str, parent_id: str = "") -> str:
    clean_name = (name or "").strip().replace("'", "")
    if not clean_name:
        return parent_id
    cache_key = (parent_id, clean_name)
    if cache_key in _subfolder_cache:
        return _subfolder_cache[cache_key]
    q_parts = [
        f"name='{clean_name}'",
        "mimeType='application/vnd.google-apps.folder'",
        "trashed=false",
    ]
    if parent_id:
        q_parts.append(f"'{parent_id}' in parents")
    q = urllib.parse.quote(" and ".join(q_parts))
    try:
        req_f = urllib.request.Request(
            f"https://www.googleapis.com/drive/v3/files?q={q}&fields=files(id)&pageSize=1",
            headers={"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/5.0"},
        )
        with urllib.request.urlopen(req_f, timeout=15.0) as r:
            files = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
            if files:
                fid = str(files[0].get("id") or "")
                if fid:
                    _subfolder_cache[cache_key] = fid
                    return fid
        meta: dict = {"name": clean_name, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id:
            meta["parents"] = [parent_id]
        req_c = urllib.request.Request(
            "https://www.googleapis.com/drive/v3/files?fields=id",
            data=json.dumps(meta, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json; charset=UTF-8",
                "User-Agent": "CCTVSatpam-GDrive/5.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_c, timeout=15.0) as r:
            fid = str(json.loads(r.read().decode("utf-8", "ignore")).get("id") or "")
            if fid:
                _subfolder_cache[cache_key] = fid
                return fid
    except Exception:
        pass
    return parent_id


def _resolve_oauth_target_folder(tok: str, subfolder: str) -> str:
    root_id = (C.GDRIVE_FOLDER_ID or "").strip()
    if not root_id and (C.GDRIVE_FOLDER_NAME or "").strip():
        root_id = _ensure_oauth_folder(tok, C.GDRIVE_FOLDER_NAME.strip(), "")
    if subfolder and subfolder != "_healthcheck":
        return _ensure_oauth_folder(tok, subfolder, root_id)
    return root_id


def _upload_via_oauth(data: bytes, filename: str, content_type: str, subfolder: str = "") -> tuple[bool, str]:
    tok, err = _get_oauth_access_token()
    if not tok:
        return False, err
    parent_id = _resolve_oauth_target_folder(tok, subfolder)
    meta: dict = {"name": filename}
    if parent_id:
        meta["parents"] = [parent_id]
    boundary = f"cctv_gd_{uuid.uuid4().hex}"
    body = (
        f"--{boundary}\r\n"
        f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{json.dumps(meta, ensure_ascii=False)}\r\n"
        f"--{boundary}\r\n"
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink",
        data=body,
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": f"multipart/related; boundary={boundary}",
            "User-Agent": "CCTVSatpam-GDrive/5.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60.0) as r:
            res = json.loads(r.read().decode("utf-8", "ignore"))
            return True, str(res.get("webViewLink") or res.get("id") or filename)
    except urllib.error.HTTPError as e:
        return False, f"Google Drive API HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:160]}"
    except Exception as e:
        return False, f"Google Drive upload gagal: {e}"


def _upload_file_resumable_oauth(local_path: pathlib.Path, content_type: str, subfolder: str = "rekaman") -> tuple[bool, str]:
    """Streaming chunked upload (4 MB/chunk) untuk video rekaman 24 jam berukuran besar ke Google One."""
    tok, err = _get_oauth_access_token()
    if not tok:
        return False, err
    total_size = local_path.stat().st_size
    if total_size <= 0:
        return False, "File kosong."
    parent_id = _resolve_oauth_target_folder(tok, subfolder)
    meta: dict = {"name": local_path.name}
    if parent_id:
        meta["parents"] = [parent_id]
    init_req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,name,webViewLink",
        data=json.dumps(meta, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": content_type,
            "X-Upload-Content-Length": str(total_size),
            "User-Agent": "CCTVSatpam-GDrive/5.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init_req, timeout=25.0) as r:
            upload_url = r.headers.get("Location") or r.headers.get("location") or ""
    except urllib.error.HTTPError as e:
        return False, f"Init resumable HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:140]}"
    except Exception as e:
        return False, f"Init resumable gagal: {e}"
    if not upload_url:
        return False, "Google Drive tidak mengembalikan sesi upload resumable."

    chunk_size = 4 * 1024 * 1024  # kelipatan 256 KB sesuai spesifikasi Drive API
    offset = 0
    try:
        with local_path.open("rb") as fh:
            while offset < total_size:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                end = offset + len(chunk) - 1
                put_req = urllib.request.Request(
                    upload_url,
                    data=chunk,
                    headers={
                        "Content-Type": content_type,
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{total_size}",
                        "User-Agent": "CCTVSatpam-GDrive/5.0",
                    },
                    method="PUT",
                )
                try:
                    with urllib.request.urlopen(put_req, timeout=90.0) as resp:
                        raw = resp.read().decode("utf-8", "ignore")
                        if resp.status in (200, 201):
                            res = json.loads(raw) if raw.strip() else {}
                            return True, str(res.get("webViewLink") or res.get("id") or local_path.name)
                except urllib.error.HTTPError as e:
                    if e.code == 308:  # Resume Incomplete -> lanjut chunk berikutnya
                        offset = end + 1
                        continue
                    return False, f"Resumable chunk HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:140]}"
                offset = end + 1
        return True, local_path.name
    except Exception as e:
        return False, f"Upload resumable gagal: {e}"


def upload_bytes(data: bytes, filename: str, content_type: str = "application/octet-stream", subfolder: str = "photos") -> tuple[bool, str]:
    if not (is_configured() and data):
        return False, "Google Drive / Google One belum dikonfigurasi."
    if C.GDRIVE_WEBHOOK_URL:
        return _upload_via_apps_script(data, filename, content_type, subfolder)
    return _upload_via_oauth(data, filename, content_type, subfolder=subfolder)


def backup_file(local_path: pathlib.Path, subfolder: str = "clips", content_type: str = "video/mp4") -> tuple[bool, str]:
    if not (is_configured() and local_path.is_file()):
        return False, "File lokal atau konfigurasi Google Drive tidak tersedia."
    try:
        sz = local_path.stat().st_size
    except OSError:
        return False, "File tidak dapat diakses."
    if not C.GDRIVE_WEBHOOK_URL and sz > 6 * 1024 * 1024:
        return _upload_file_resumable_oauth(local_path, content_type, subfolder=subfolder)
    return upload_bytes(local_path.read_bytes(), local_path.name, content_type, subfolder=subfolder)


def test_connection() -> tuple[bool, str]:
    if not (C.GDRIVE_WEBHOOK_URL or (C.GDRIVE_CLIENT_ID and C.GDRIVE_CLIENT_SECRET and C.GDRIVE_REFRESH_TOKEN)):
        return False, "Isi URL Google Apps Script (disarankan) atau kredensial OAuth2 Google Drive terlebih dahulu."
    sample = f"CCTV Satpam v5.0 -> Google Drive / Google One OK ({datetime.datetime.now().isoformat()})\n".encode("utf-8")
    if C.GDRIVE_WEBHOOK_URL:
        ok, res = _upload_via_apps_script(sample, "cctv_satpam_test.txt", "text/plain", "_healthcheck")
    else:
        ok, res = _upload_via_oauth(sample, "cctv_satpam_test.txt", "text/plain", subfolder="_healthcheck")
    if ok:
        return True, f"Berhasil! File uji masuk ke Google Drive (Google One) Anda: {res}"
    return False, res


def gdrive_summary() -> dict:
    return {
        "configured": is_configured(),
        "method": active_method(),
        "mode": C.GDRIVE_BACKUP_MODE,
        "webhook_url": C.GDRIVE_WEBHOOK_URL,
        "has_webhook_secret": bool(C.GDRIVE_WEBHOOK_SECRET),
        "folder_name": C.GDRIVE_FOLDER_NAME or "CCTV-Satpam",
        "folder_id": C.GDRIVE_FOLDER_ID,
        "client_id": C.GDRIVE_CLIENT_ID,
        "has_oauth_secrets": bool(C.GDRIVE_CLIENT_SECRET and C.GDRIVE_REFRESH_TOKEN),
        "delete_local_after_upload": bool(C.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD),
        "quota_gb": float(C.GDRIVE_QUOTA_GB),
        "quota_keep_pct": int(C.GDRIVE_QUOTA_KEEP_PCT),
        "sync_stats": dict(_sync_stats),
    }


_sync_stats: dict = {
    "last_sync": "",
    "uploaded_count": 0,
    "deleted_local_count": 0,
    "freed_mb": 0.0,
    "last_error": "",
    "last_quota_cleanup": "",
    "running": False,
}


def _synced_index_path() -> pathlib.Path:
    return C.DATA / "gdrive_synced.json"


def _load_synced_index() -> dict:
    try:
        p = _synced_index_path()
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def _save_synced_index(idx: dict):
    try:
        if len(idx) > 4000:
            items = sorted(idx.items(), key=lambda kv: float(kv[1].get("ts", 0)))[-2500:]
            idx = dict(items)
        C.atomic_write(_synced_index_path(), json.dumps(idx, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass


def get_quota_info() -> dict:
    """Ambil informasi kuota Google Drive / Google One (OAuth2)."""
    base = {
        "ok": False,
        "configured": is_configured(),
        "method": active_method(),
        "used_gb": 0.0,
        "limit_gb": float(C.GDRIVE_QUOTA_GB),
        "pct": 0.0,
        "user_email": "",
        "delete_local_after_upload": bool(C.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD),
        "quota_keep_pct": int(C.GDRIVE_QUOTA_KEEP_PCT),
        "error": "",
    }
    if active_method() != "oauth":
        base["error"] = "Kuota real-time hanya tersedia pada mode OAuth2 Google Drive."
        return base
    tok, err = _get_oauth_access_token()
    if not tok:
        base["error"] = err
        return base
    try:
        req = urllib.request.Request(
            "https://www.googleapis.com/drive/v3/about?fields=storageQuota,user(emailAddress,displayName)",
            headers={"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/7.0"},
        )
        with urllib.request.urlopen(req, timeout=15.0) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        sq = d.get("storageQuota") or {}
        used_b = int(sq.get("usage") or 0)
        limit_b = int(sq.get("limit") or 0)
        used_gb = round(used_b / (1024 ** 3), 2)
        limit_gb = round(limit_b / (1024 ** 3), 2) if limit_b > 0 else float(C.GDRIVE_QUOTA_GB)
        pct = round((used_gb / limit_gb) * 100.0, 1) if limit_gb > 0 else 0.0
        base.update({
            "ok": True,
            "used_gb": used_gb,
            "limit_gb": limit_gb,
            "pct": pct,
            "user_email": str((d.get("user") or {}).get("emailAddress") or ""),
            "error": "",
        })
        return base
    except Exception as e:
        base["error"] = str(e)
        return base


def list_files(subfolder: str = "rekaman", limit: int = 60) -> dict:
    """Daftar file rekaman/klip/foto/database langsung dari Google Drive (OAuth2)."""
    if active_method() != "oauth":
        return {"ok": False, "files": [], "error": "Galeri Drive membutuhkan koneksi OAuth2 Google Drive."}
    tok, err = _get_oauth_access_token()
    if not tok:
        return {"ok": False, "files": [], "error": err}
    folder_id = _resolve_oauth_target_folder(tok, subfolder)
    if not folder_id:
        return {"ok": True, "files": [], "folder": subfolder}
    q = urllib.parse.quote(f"'{folder_id}' in parents and trashed=false and mimeType!='application/vnd.google-apps.folder'")
    fields = urllib.parse.quote("files(id,name,mimeType,size,createdTime,webViewLink,thumbnailLink)")
    url = (
        f"https://www.googleapis.com/drive/v3/files?q={q}"
        f"&orderBy=createdTime%20desc&pageSize={max(1, min(100, int(limit)))}&fields={fields}"
    )
    try:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/7.0"})
        with urllib.request.urlopen(req, timeout=20.0) as r:
            raw_files = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
        out = []
        for f in raw_files:
            sz = int(f.get("size") or 0)
            out.append({
                "id": str(f.get("id") or ""),
                "name": str(f.get("name") or ""),
                "mime_type": str(f.get("mimeType") or "application/octet-stream"),
                "size": sz,
                "size_mb": round(sz / (1024 * 1024), 2),
                "created_time": str(f.get("createdTime") or ""),
                "web_url": str(f.get("webViewLink") or ""),
                "thumbnail": str(f.get("thumbnailLink") or ""),
                "folder": subfolder,
            })
        return {"ok": True, "files": out, "folder": subfolder}
    except Exception as e:
        return {"ok": False, "files": [], "error": str(e)}


def open_drive_stream(file_id: str, range_header: str = ""):
    """Buka HTTP stream ke file di Google Drive dengan dukungan Range (untuk video player)."""
    if active_method() != "oauth":
        raise RuntimeError("Mode OAuth2 Google Drive belum aktif.")
    tok, err = _get_oauth_access_token()
    if not tok:
        raise RuntimeError(err or "Token Google Drive tidak tersedia.")
    fid = urllib.parse.quote(file_id.strip(), safe="")
    hdrs = {"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/7.0"}
    if range_header:
        hdrs["Range"] = range_header
    req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media", headers=hdrs)
    return urllib.request.urlopen(req, timeout=40.0)


def delete_drive_file(file_id: str) -> tuple[bool, str]:
    if active_method() != "oauth" or not file_id:
        return False, "Tidak didukung."
    tok, err = _get_oauth_access_token()
    if not tok:
        return False, err
    fid = urllib.parse.quote(file_id.strip(), safe="")
    req = urllib.request.Request(
        f"https://www.googleapis.com/drive/v3/files/{fid}",
        headers={"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/7.0"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=20.0) as r:
            return r.status in (200, 204), "Terhapus"
    except Exception as e:
        return False, str(e)


def cleanup_drive_quota(force: bool = False) -> dict:
    """Hapus file tertua di Google Drive (rekaman lalu clips) jika pemakaian kuota melebihi ambang batas."""
    q = get_quota_info()
    if not q.get("ok"):
        return {"ok": False, "deleted": 0, "error": q.get("error", "")}
    keep_pct = int(C.GDRIVE_QUOTA_KEEP_PCT)
    if not force and q["pct"] < keep_pct:
        return {"ok": True, "deleted": 0, "pct": q["pct"], "message": "Kuota masih aman."}
    tok, err = _get_oauth_access_token()
    if not tok:
        return {"ok": False, "deleted": 0, "error": err}
    deleted = 0
    freed_b = 0
    for sub in ("rekaman", "clips"):
        folder_id = _resolve_oauth_target_folder(tok, sub)
        if not folder_id:
            continue
        query = urllib.parse.quote(f"'{folder_id}' in parents and trashed=false and mimeType!='application/vnd.google-apps.folder'")
        url = f"https://www.googleapis.com/drive/v3/files?q={query}&orderBy=createdTime%20asc&pageSize=30&fields=files(id,name,size)"
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "User-Agent": "CCTVSatpam-GDrive/7.0"})
            with urllib.request.urlopen(req, timeout=20.0) as r:
                oldest = json.loads(r.read().decode("utf-8", "ignore")).get("files") or []
        except Exception:
            oldest = []
        for f in oldest:
            ok, _ = delete_drive_file(str(f.get("id") or ""))
            if ok:
                deleted += 1
                freed_b += int(f.get("size") or 0)
            if deleted >= 20:
                break
        if deleted >= 20:
            break
    _sync_stats["last_quota_cleanup"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {"ok": True, "deleted": deleted, "freed_mb": round(freed_b / (1024 * 1024), 2)}


def backup_database_snapshot() -> dict:
    """Backup database SQLite (events/plat) & konfigurasi wajah/kamera ke subfolder database/ di Google Drive."""
    if not is_configured() or C.IS_VERCEL:
        return {"ok": False, "uploaded": 0}
    uploaded = 0
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H")
    candidates = [
        (C.DATA / "events.db", f"events_{stamp}.db", "application/x-sqlite3"),
        (C.DATA / "faces.json", f"faces_{stamp}.json", "application/json"),
        (C.DATA / "cameras.json", f"cameras_{stamp}.json", "application/json"),
    ]
    for fp, remote_name, mime in candidates:
        if not fp.is_file():
            continue
        try:
            ok, _ = upload_bytes(fp.read_bytes(), remote_name, mime, subfolder="database")
            if ok:
                uploaded += 1
        except Exception:
            pass
    return {"ok": uploaded > 0, "uploaded": uploaded}


def sync_all_local_to_drive(delete_local: bool | None = None) -> dict:
    """Sinkronkan seluruh file lokal (rekaman 24 jam, klip, foto) ke Google Drive (+ mirror R2 jika aktif)
    dan hapus file lokal setelah aman di Drive agar SSD tidak penuh."""
    if C.IS_VERCEL or not is_configured():
        return {"ok": False, "uploaded": 0, "deleted": 0, "error": "Google Drive belum aktif atau berjalan di Vercel."}
    if _sync_stats.get("running"):
        return {"ok": True, "uploaded": 0, "deleted": 0, "message": "Sync sedang berjalan."}
    _sync_stats["running"] = True
    do_del = C.GDRIVE_DELETE_LOCAL_AFTER_UPLOAD if delete_local is None else bool(delete_local)
    idx = _load_synced_index()
    now = time.time()
    uploaded = 0
    deleted = 0
    freed_b = 0
    last_err = ""
    try:
        import r2_backup as _r2
    except Exception:
        _r2 = None

    try:
        folder_map = [
            (C.DATA / "rekaman", "rekaman", "video/mp4", True),
            (C.DATA / "klip", "clips", "video/mp4", False),
            (C.DATA / "foto", "photos", "image/jpeg", False),
        ]
        for local_dir, gdrive_sub, mime, keep_newest in folder_map:
            if not local_dir.is_dir():
                continue
            files = sorted(
                [p for p in local_dir.iterdir() if p.is_file() and not p.name.endswith("_raw.mp4")],
                key=lambda p: p.stat().st_mtime,
            )
            if keep_newest and len(files) > 1:
                files = files[:-1]
            elif keep_newest and len(files) <= 1:
                continue

            for fp in files:
                try:
                    st = fp.stat()
                except OSError:
                    continue
                if st.st_size <= 0 or (now - st.st_mtime) < 25.0:
                    continue
                key = f"{gdrive_sub}/{fp.name}"
                already = key in idx
                ok_up = already
                if not already:
                    ok_up, msg = backup_file(fp, subfolder=gdrive_sub, content_type=mime)
                    if ok_up:
                        idx[key] = {"ts": now, "size": st.st_size, "ref": msg}
                        uploaded += 1
                        if _r2 and _r2.is_configured() and gdrive_sub in ("clips", "photos") and C.R2_BACKUP_MODE == "all_clips":
                            try:
                                _r2.backup_file(fp, f"{gdrive_sub}/{fp.name}", mime)
                            except Exception:
                                pass
                    else:
                        last_err = msg
                if ok_up and do_del:
                    try:
                        fp.unlink()
                        deleted += 1
                        freed_b += st.st_size
                    except OSError:
                        pass
                if uploaded >= 12:
                    break
        _save_synced_index(idx)
        _sync_stats["last_sync"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _sync_stats["uploaded_count"] = int(_sync_stats.get("uploaded_count", 0)) + uploaded
        _sync_stats["deleted_local_count"] = int(_sync_stats.get("deleted_local_count", 0)) + deleted
        _sync_stats["freed_mb"] = round(float(_sync_stats.get("freed_mb", 0.0)) + (freed_b / (1024 * 1024)), 2)
        _sync_stats["last_error"] = last_err
        return {
            "ok": True,
            "uploaded": uploaded,
            "deleted": deleted,
            "freed_mb": round(freed_b / (1024 * 1024), 2),
            "last_error": last_err,
        }
    finally:
        _sync_stats["running"] = False


def gdrive_sync_loop():
    """Thread background Cloud-First: sync rekaman/klip/foto ke Google Drive setiap 90 detik,
    backup database tiap 6 jam, dan bersihkan kuota Drive otomatis."""
    last_db_ts = 0.0
    last_quota_ts = 0.0
    time.sleep(20)
    while True:
        try:
            if is_configured() and C.GDRIVE_BACKUP_MODE == "all_with_24h":
                res = sync_all_local_to_drive()
                if res.get("uploaded") or res.get("deleted"):
                    print(
                        f"[gdrive] Cloud-First sync: +{res['uploaded']} upload, "
                        f"-{res['deleted']} lokal dihapus ({res['freed_mb']} MB bebas)",
                        flush=True,
                    )
                now = time.time()
                if now - last_db_ts > 6 * 3600:
                    last_db_ts = now
                    backup_database_snapshot()
                if now - last_quota_ts > 3600:
                    last_quota_ts = now
                    cleanup_drive_quota(force=False)
        except Exception as e:
            _sync_stats["last_error"] = str(e)
            print("[gdrive] sync loop error:", e, flush=True)
        time.sleep(90)

