"""Google Drive: satu-satunya tempat yang berbicara dengan API Drive. Hanya memakai akun dan folder yang sudah diatur."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import pathlib
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .alerts import http as web
from .core import cfg

API = os.getenv("SATPAM_DRIVE_API") or "https://www.googleapis.com"   # diganti hanya oleh pengujian
TOKEN = os.getenv("SATPAM_DRIVE_TOKEN") or "https://oauth2.googleapis.com/token"
FILES = API + "/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
_token = {"v": "", "exp": 0.0, "sig": ""}
_folders: dict[tuple, str] = {}
_lock = threading.RLock()


class DriveError(OSError):
    """why: izin | penuh | sibuk | hilang | internet | lain"""

    def __init__(self, why: str, text: str):
        super().__init__(text)
        self.why = why


def explain(e: Exception) -> DriveError:
    """Ubah kesalahan jaringan menjadi sebab yang bisa ditindaklanjuti."""
    if isinstance(e, DriveError):
        return e
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "ignore")
        except (OSError, http.client.HTTPException):
            body = ""
        if "storageQuotaExceeded" in body:
            return DriveError("penuh", "Google Drive penuh")
        if e.code == 401 or "invalid_grant" in body or "invalid_client" in body or "insufficientPermissions" in body:
            return DriveError("izin", "izin Google Drive habis atau dicabut")
        if e.code == 404:
            return DriveError("hilang", "file atau folder tidak ada di Google Drive")
        if e.code == 429 or e.code >= 500 or "ateLimitExceeded" in body:
            return DriveError("sibuk", "Google Drive sedang sibuk")
        return DriveError("lain", f"Google Drive menolak (kode {e.code})")
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ssl.SSLError)):
        return DriveError("internet", "internet terputus atau Google Drive tidak terjangkau")
    return DriveError("lain", str(e)[:160] or type(e).__name__)


def ready() -> bool:
    return bool(cfg.gdrive_mode != "mati" and cfg.gdrive_client_id and cfg.gdrive_client_secret and cfg.gdrive_refresh_token)


def forget():
    """Setelah izin ditolak atau folder dihapus orang: mulai dari awal pada percobaan berikutnya."""
    with _lock:
        _token.update(v="", exp=0.0)
        _folders.clear()


def auth() -> dict:
    with _lock:
        sig = cfg.gdrive_refresh_token
        if _token["exp"] < time.time() + 60 or _token["sig"] != sig:
            d = json.loads(web(TOKEN, urllib.parse.urlencode({"client_id": cfg.gdrive_client_id, "client_secret": cfg.gdrive_client_secret, "refresh_token": sig, "grant_type": "refresh_token"}).encode()))
            if _token["sig"] != sig:
                _folders.clear()
            _token.update(v=d["access_token"], exp=time.time() + float(d.get("expires_in", 3000)), sig=sig)
        return {"Authorization": f"Bearer {_token['v']}"}


def _get(url: str, **q) -> dict:
    return json.loads(web(url + "?" + urllib.parse.urlencode(q), headers=auth()))


def folder(path: str) -> str:
    """ID folder CCTV, atau subfoldernya (misalnya rekaman/2027-01-02). Dibuat bila belum ada."""
    with _lock:
        parent = cfg.gdrive_folder_id
        for name in ([] if parent else [cfg.gdrive_folder]) + [x for x in path.split("/") if x]:
            key = (name, parent)
            if key not in _folders:
                clean = name.replace("\\", "").replace("'", "")
                q = f"name='{clean}' and mimeType='{FOLDER}' and trashed=false" + (f" and '{parent}' in parents" if parent else "")
                found = _get(FILES, q=q, fields="files(id)", pageSize=1)["files"]
                if not found:
                    found = [json.loads(web(f"{FILES}?fields=id", {"name": clean, "mimeType": FOLDER, **({"parents": [parent]} if parent else {})}, auth()))]
                _folders[key] = found[0]["id"]
            parent = _folders[key]
        return parent


def listing(path: str):
    """Semua file langsung di dalam satu folder, lalu di subfoldernya."""
    todo = [folder(path)]
    while todo:
        at, page = todo.pop(0), ""
        while True:
            d = _get(FILES, q=f"'{at}' in parents and trashed=false", fields="nextPageToken,files(id,name,size,md5Checksum,mimeType,createdTime)", pageSize=1000, **({"pageToken": page} if page else {}))
            for f in d["files"]:
                if f["mimeType"] == FOLDER:
                    todo.append(f["id"])
                else:
                    yield f
            page = d.get("nextPageToken", "")
            if not page:
                break


def find(path: str, name: str) -> list[dict]:
    clean = name.replace("\\", "").replace("'", "")
    return _get(FILES, q=f"name='{clean}' and '{folder(path)}' in parents and trashed=false", fields="files(id,name,size,md5Checksum)", pageSize=10)["files"]


def quota() -> dict:
    d = _get(API + "/drive/v3/about", fields="storageQuota")["storageQuota"]
    used, limit = int(d.get("usage") or 0), int(d.get("limit") or 0)
    return {"used": used, "limit": limit, "free": max(0, limit - used) if limit else 0}


def fingerprint(p: pathlib.Path) -> tuple[int, str]:
    h, n = hashlib.md5(), 0
    with p.open("rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
            n += len(block)
    return n, h.hexdigest()


def upload(p: pathlib.Path, path: str, size: int, md5: str, stop: threading.Event) -> str:
    """Unggah bertahap dan kembalikan ID-nya. Hanya berhasil bila ukuran dan MD5 yang dihitung Drive sama persis."""
    req = urllib.request.Request(API + "/upload/drive/v3/files?uploadType=resumable&fields=id,size,md5Checksum", json.dumps({"name": p.name, "parents": [folder(path)]}).encode(),
                                 {**auth(), "Content-Type": "application/json", "X-Upload-Content-Length": str(size)})
    with urllib.request.urlopen(req, timeout=30) as r:
        url = r.headers["Location"]
    at, stuck = 0, 0
    with p.open("rb") as fh:
        while True:
            if stop.is_set():
                raise DriveError("lain", "server berhenti")
            fh.seek(at)
            chunk = fh.read(min(8 << 20, size - at))
            if not chunk:
                raise DriveError("lain", "file berubah saat dikirim")
            put = urllib.request.Request(url, chunk, {"Content-Range": f"bytes {at}-{at + len(chunk) - 1}/{size}"}, method="PUT")
            try:
                with urllib.request.urlopen(put, timeout=180) as r:
                    d = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code != 308:
                    raise
                m = re.search(r"-(\d+)$", e.headers.get("Range") or "")
                new = int(m[1]) + 1 if m else 0
                stuck = 0 if new > at else stuck + 1
                if stuck > 3:
                    raise DriveError("sibuk", "unggahan tidak maju") from None
                at = new
    if not d.get("md5Checksum"):
        d = _get(f"{FILES}/{d['id']}", fields="id,size,md5Checksum")
    if int(d.get("size") or 0) != size or d.get("md5Checksum") != md5:
        try:
            delete(d["id"])
        except Exception:
            pass
        raise DriveError("lain", "salinan di Google Drive tidak sama dengan aslinya, akan dikirim ulang")
    return d["id"]


def delete(fid: str):
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{FILES}/{urllib.parse.quote(fid)}", headers=auth(), method="DELETE"), timeout=30) as r:
            r.read()
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise


def open_file(fid: str, rng: str = ""):
    """Aliran isi file. rng: isi header Range dari pemutar video."""
    req = urllib.request.Request(f"{FILES}/{urllib.parse.quote(fid)}?alt=media", headers={**auth(), **({"Range": rng} if rng else {})})
    return urllib.request.urlopen(req, timeout=40)
