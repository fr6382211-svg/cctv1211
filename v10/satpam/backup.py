"""Cadangan ke Google Drive dan Cloudflare R2. Kejadian didahulukan, rekaman 24 jam menyusul."""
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

from .alerts import http
from .core import MEDIA, RECORDINGS, cfg, log, mask
from .store import db

state = {"gdrive": {"last": 0.0, "error": ""}, "r2": {"last": 0.0, "error": ""}}
_token = {"v": "", "exp": 0.0, "sig": ""}
_folders: dict[tuple, str] = {}


def drive_ready() -> bool:
    return bool(cfg.gdrive_mode != "mati" and cfg.gdrive_client_id and cfg.gdrive_client_secret and cfg.gdrive_refresh_token)


def r2_ready() -> bool:
    return bool(cfg.r2_endpoint and cfg.r2_bucket and cfg.r2_key_id and cfg.r2_secret)


def _auth() -> dict:
    sig = cfg.gdrive_refresh_token
    if _token["exp"] < time.time() + 60 or _token["sig"] != sig:
        d = json.loads(http("https://oauth2.googleapis.com/token", urllib.parse.urlencode({
            "client_id": cfg.gdrive_client_id, "client_secret": cfg.gdrive_client_secret, "refresh_token": sig, "grant_type": "refresh_token"}).encode()))
        _token.update(v=d["access_token"], exp=time.time() + float(d.get("expires_in", 3000)), sig=sig)
        _folders.clear()
    return {"Authorization": f"Bearer {_token['v']}"}


def _folder(name: str, parent: str) -> str:
    if (name, parent) not in _folders:
        q = f"name='{name.replace(chr(39), '')}' and mimeType='application/vnd.google-apps.folder' and trashed=false" + (f" and '{parent}' in parents" if parent else "")
        api = "https://www.googleapis.com/drive/v3/files"
        found = json.loads(http(f"{api}?{urllib.parse.urlencode({'q': q, 'fields': 'files(id)', 'pageSize': 1})}", headers=_auth()))["files"]
        if not found:
            found = [json.loads(http(f"{api}?fields=id", {"name": name, "mimeType": "application/vnd.google-apps.folder", **({"parents": [parent]} if parent else {})}, _auth()))]
        _folders[(name, parent)] = found[0]["id"]
    return _folders[(name, parent)]


def drive_upload(p: pathlib.Path, sub: str, stop: threading.Event) -> bool:
    """Unggah bertahap. Dianggap aman hanya bila ukuran dan MD5 di Drive cocok dengan file di laptop."""
    root = cfg.gdrive_folder_id or _folder(cfg.gdrive_folder, "")
    parent = _folder(sub, root)
    size, md5 = p.stat().st_size, hashlib.md5()
    req = urllib.request.Request("https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id,size,md5Checksum",
                                 json.dumps({"name": p.name, "parents": [parent]}).encode(),
                                 {**_auth(), "Content-Type": "application/json", "X-Upload-Content-Length": str(size)})
    with urllib.request.urlopen(req, timeout=30) as r:
        url = r.headers["Location"]
    at, stuck, hashed = 0, 0, 0
    with p.open("rb") as fh:
        while at < size:
            if stop.is_set():
                return False
            fh.seek(at)
            chunk = fh.read(8 * 1024 * 1024)
            if at == hashed:
                md5.update(chunk)
                hashed += len(chunk)
            put = urllib.request.Request(url, chunk, {"Content-Range": f"bytes {at}-{at + len(chunk) - 1}/{size}"}, method="PUT")
            try:
                with urllib.request.urlopen(put, timeout=180) as r:
                    d = json.loads(r.read())
                if int(d.get("size") or 0) != size:
                    raise OSError("ukuran di Drive tidak cocok")
                if hashed == size and d.get("md5Checksum") not in (None, md5.hexdigest()):
                    raise OSError("isi file di Drive tidak cocok")
                return True
            except urllib.error.HTTPError as e:
                if e.code != 308:
                    raise
                m = re.search(r"-(\d+)$", e.headers.get("Range") or "")
                new = int(m[1]) + 1 if m else 0
                stuck = 0 if new > at else stuck + 1
                if stuck > 3:
                    raise OSError("unggahan tidak maju") from None
                if new < hashed and new != at:  # Drive menerima sebagian: hitung ulang sidik dari awal
                    md5 = hashlib.md5()
                    fh.seek(0)
                    md5.update(fh.read(new))
                    hashed = new
                at = new
    return False


def r2_put(raw: bytes, key: str):
    u = urllib.parse.urlsplit(cfg.r2_endpoint.rstrip("/"))
    path = f"/{urllib.parse.quote(cfg.r2_bucket, safe='')}/{urllib.parse.quote(key, safe='/-_.~')}"
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    body = hashlib.sha256(raw).hexdigest()
    names = "host;x-amz-content-sha256;x-amz-date"
    canon = f"PUT\n{path}\n\nhost:{u.netloc}\nx-amz-content-sha256:{body}\nx-amz-date:{now}\n\n{names}\n{body}"
    scope = f"{now[:8]}/auto/s3/aws4_request"
    k = ("AWS4" + cfg.r2_secret).encode()
    for part in scope.split("/"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, f"AWS4-HMAC-SHA256\n{now}\n{scope}\n{hashlib.sha256(canon.encode()).hexdigest()}".encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(f"{u.scheme}://{u.netloc}{path}", raw, {"x-amz-content-sha256": body, "x-amz-date": now,
          "Authorization": f"AWS4-HMAC-SHA256 Credential={cfg.r2_key_id}/{scope}, SignedHeaders={names}, Signature={sig}"}, method="PUT")
    with urllib.request.urlopen(req, timeout=120) as r:
        r.read()


def _todo(target: str, limit: int = 20) -> list[tuple[pathlib.Path, str, str]]:
    """(file, folder tujuan, kunci)."""
    done = {r["path"] for r in db.q("SELECT path FROM uploads WHERE target=?", target)}
    cond = "AND level!='normal'" if target == "r2" or cfg.gdrive_mode == "waspada" else ""
    out = []
    for e in db.q(f"SELECT photo,clip FROM events WHERE end IS NOT NULL AND end<? AND id NOT LIKE 'lama-%' {cond} ORDER BY start", time.time() - 40):
        for rel in (e["photo"], e["clip"]):
            if rel and rel not in done and (MEDIA / rel).is_file():
                out.append((MEDIA / rel, "kejadian", rel))
    if target == "gdrive":
        from .report import REPORTS
        for p in sorted(REPORTS.glob("*-????-??-??.*")) if REPORTS.is_dir() else []:
            day = p.stem[-10:]  # hanya yang dibuat setelah harinya selesai
            if p.name not in done and time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime)) > day and time.time() - p.stat().st_mtime > 60:
                out.append((p, "laporan", p.name))
    if target == "gdrive" and cfg.gdrive_mode == "semua":
        out += [(RECORDINGS / r["name"], "rekaman", r["name"]) for r in db.q("SELECT name FROM recordings WHERE drive=0 ORDER BY start")]
    return out[:limit]


def sync(target: str, stop: threading.Event):
    for p, sub, key in _todo(target):
        if stop.is_set():
            return
        if not p.is_file():
            continue
        size = p.stat().st_size
        if target == "gdrive":
            if not drive_upload(p, sub, stop):
                return
        else:
            used = db.one("SELECT coalesce(sum(bytes),0) n FROM uploads WHERE target='r2'")["n"]
            if used + size > cfg.r2_quota_gb * 1024 ** 3 * 0.95:
                raise OSError("batas isi R2 tercapai")
            r2_put(p.read_bytes(), f"{sub}/{key}")
        db.x("INSERT OR REPLACE INTO uploads VALUES(?,?,?,?)", target, key, size, time.time())
        if sub == "rekaman":
            db.x("UPDATE recordings SET drive=1 WHERE name=?", key)
            if cfg.delete_after_upload:
                from .record import recorder
                recorder._delete(key)
        state[target].update(last=time.time(), error="")


wake = threading.Event()   # diisi saat ada yang meminta pencadangan sekarang


def _idle(stop: threading.Event, seconds: float) -> bool:
    """Tunggu giliran berikutnya. True bila server berhenti."""
    end = time.time() + seconds
    while time.time() < end and not wake.is_set():
        if stop.wait(1):
            return True
    wake.clear()
    return stop.is_set()


def loop(stop: threading.Event):
    pause = 60
    while not _idle(stop, pause):
        pause = 60
        for target, ready in (("gdrive", drive_ready), ("r2", r2_ready)):
            if not ready():
                continue
            try:
                sync(target, stop)
            except Exception as e:
                state[target]["error"] = mask(e)[:160]
                log.warning("Cadangan %s tertunda: %s", target, e)
                pause = 300
