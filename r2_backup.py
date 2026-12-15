"""Backup Cloud Cloudflare R2 (10 GB gratis/bulan, egress $0) & S3-Compatible
menggunakan AWS Signature Version 4 murni Python stdlib (tanpa boto3)."""
import datetime
import hashlib
import hmac
import pathlib
import urllib.error
import urllib.parse
import urllib.request
import config as C


def is_configured() -> bool:
    return bool(
        C.R2_BACKUP_MODE != "off"
        and C.R2_ENDPOINT
        and C.R2_BUCKET
        and C.R2_ACCESS_KEY_ID
        and C.R2_SECRET_ACCESS_KEY
    )


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sigv4_headers(method: str, endpoint: str, bucket: str, object_key: str, payload: bytes, content_type: str, access_key: str, secret_key: str, region: str = "auto") -> tuple[str, dict[str, str]]:
    ep = endpoint.rstrip("/")
    parsed = urllib.parse.urlsplit(ep)
    host = parsed.netloc
    clean_key = object_key.lstrip("/")
    canonical_uri = f"/{urllib.parse.quote(bucket, safe='')}/{urllib.parse.quote(clean_key, safe='/~-_.')}"
    url = f"{parsed.scheme}://{host}{canonical_uri}"

    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
    canonical_req = "\n".join([method, canonical_uri, "", canonical_headers, signed_headers, payload_hash])
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_req.encode("utf-8")).hexdigest(),
    ])
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, "s3")
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers = {
        "Content-Type": content_type,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={signature}",
        "User-Agent": "CCTVSatpam-R2/4.0",
    }
    return url, headers


def upload_bytes(data: bytes, remote_key: str, content_type: str = "application/octet-stream") -> tuple[bool, str]:
    if not (is_configured() and data):
        return False, "Cloudflare R2 belum dikonfigurasi."
    try:
        url, headers = _sigv4_headers(
            "PUT", C.R2_ENDPOINT, C.R2_BUCKET, remote_key, data, content_type,
            C.R2_ACCESS_KEY_ID, C.R2_SECRET_ACCESS_KEY,
        )
        req = urllib.request.Request(url, data=data, headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=35.0) as r:
            if r.status in (200, 201, 204):
                pub = f"{C.R2_PUBLIC_URL.rstrip('/')}/{remote_key.lstrip('/')}" if C.R2_PUBLIC_URL else remote_key
                return True, pub
            return False, f"R2 HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"R2 HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:160]}"
    except Exception as e:
        return False, f"R2 upload gagal: {e}"


def backup_file(local_path: pathlib.Path, remote_key: str, content_type: str = "video/mp4") -> tuple[bool, str]:
    if not (is_configured() and local_path.is_file()):
        return False, "File atau konfigurasi R2 tidak tersedia."
    return upload_bytes(local_path.read_bytes(), remote_key, content_type)


def test_connection() -> tuple[bool, str]:
    if not (C.R2_ENDPOINT and C.R2_BUCKET and C.R2_ACCESS_KEY_ID and C.R2_SECRET_ACCESS_KEY):
        return False, "Lengkapi Endpoint R2, Bucket, Access Key ID, dan Secret Key terlebih dahulu."
    sample = f"CCTV Satpam R2 healthcheck ok ({datetime.datetime.now().isoformat()})\n".encode("utf-8")
    try:
        url, headers = _sigv4_headers(
            "PUT", C.R2_ENDPOINT, C.R2_BUCKET, "_healthcheck/cctv_satpam.txt", sample, "text/plain",
            C.R2_ACCESS_KEY_ID, C.R2_SECRET_ACCESS_KEY,
        )
        req = urllib.request.Request(url, data=sample, headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=20.0) as r:
            if r.status in (200, 201, 204):
                return True, f"Koneksi Cloudflare R2 bucket '{C.R2_BUCKET}' berhasil!"
            return False, f"R2 merespons HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"R2 menolak (HTTP {e.code}): cek Access Key/Secret/Bucket. {e.read().decode('utf-8', 'ignore')[:120]}"
    except Exception as e:
        return False, f"Gagal terhubung ke Cloudflare R2: {e}"


def r2_summary() -> dict:
    return {
        "configured": is_configured(),
        "mode": C.R2_BACKUP_MODE,
        "endpoint": C.R2_ENDPOINT,
        "bucket": C.R2_BUCKET,
        "public_url": C.R2_PUBLIC_URL,
        "has_keys": bool(C.R2_ACCESS_KEY_ID and C.R2_SECRET_ACCESS_KEY),
        "quota_gb": float(getattr(C, "R2_QUOTA_GB", 10.0)),
    }
