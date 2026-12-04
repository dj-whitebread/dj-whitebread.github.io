"""Shared helpers for publishing images to the Cloudflare R2 photo bucket.

Credentials come from environment variables (or a .env file at the repo root):
R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET.
"""

from __future__ import annotations

import hashlib
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_CONTROL = "public, max-age=2592000"
ENV_VARS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


def load_dotenv(path: Path = REPO_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def r2_client():
    missing = [v for v in ENV_VARS if not os.environ.get(v)]
    if missing:
        sys.exit(f"Missing environment variables: {', '.join(missing)} (or use --no-upload)")

    import boto3

    return boto3.client(
        "s3",
        endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )


def upload(client, bucket: str, key: str, data: bytes, content_type: str) -> bool:
    """Upload unless an identical object already exists. Returns True if uploaded."""
    md5 = hashlib.md5(data).hexdigest()
    try:
        head = client.head_object(Bucket=bucket, Key=key)
        if head.get("ETag", "").strip('"') == md5:
            return False
    except client.exceptions.ClientError:
        pass
    client.put_object(Bucket=bucket, Key=key, Body=data,
                      ContentType=content_type, CacheControl=CACHE_CONTROL)
    return True


def upload_all(files: dict[str, tuple[bytes, str]]) -> None:
    """Upload {key: (data, content_type)} to the bucket in parallel."""
    client = r2_client()
    bucket = os.environ["R2_BUCKET"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        uploaded = sum(pool.map(lambda kv: upload(client, bucket, kv[0], *kv[1]), files.items()))
    print(f"Uploaded {uploaded} images to r2://{bucket} ({len(files) - uploaded} unchanged)")


def write_local(files: dict[str, tuple[bytes, str]], out: Path) -> None:
    for key, (data, _) in files.items():
        dest = out / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    print(f"Wrote {len(files)} images to {out}")
