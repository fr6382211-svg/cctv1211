"""Cadangan kedua di Cloudflare R2, khusus kejadian waspada dan bahaya. Simpanan utamanya di Google Drive (vault.py)."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import threading
import time
import urllib.parse
import urllib.request

from .core import MEDIA, cfg, log, mask
from .store import db

state = {"last": 0.0, "error": ""}


def r2_ready() -> bool:
    return bool(cfg.r2_endpoint and cfg.r2_bucket and cfg.r2_key_id and cfg.r2_secret)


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


def sync_r2(stop: threading.Event):
    """Salinan kedua untuk kejadian waspada dan bahaya."""
    done = {r["path"] for r in db.q("SELECT path FROM uploads WHERE target='r2'")}
    for e in db.q("SELECT photo,clip FROM events WHERE end IS NOT NULL AND end<? AND start>? AND id NOT LIKE 'lama-%' AND level!='normal' ORDER BY start", time.time() - 40, time.time() - 7 * 86400):
        for rel in (e["photo"], e["clip"]):
            p = MEDIA / rel
            if not rel or rel in done or not p.is_file():
                continue
            if stop.is_set():
                return
            raw = p.read_bytes()
            used = db.one("SELECT coalesce(sum(bytes),0) n FROM uploads WHERE target='r2'")["n"]
            if used + len(raw) > cfg.r2_quota_gb * 1024 ** 3 * 0.95:
                raise OSError("batas isi R2 tercapai")
            r2_put(raw, f"kejadian/{rel}")
            db.x("INSERT OR REPLACE INTO uploads VALUES('r2',?,?,?)", rel, len(raw), time.time())
            state.update(last=time.time(), error="")


def loop(stop: threading.Event):
    pause = 60
    while not stop.wait(pause):
        pause = 60
        if r2_ready():
            try:
                sync_r2(stop)
                state["error"] = ""
            except Exception as e:
                state["error"] = mask(e)[:160]
                log.warning("Cadangan R2 tertunda: %s", e)
                pause = 300
