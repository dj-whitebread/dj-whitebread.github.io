#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=11", "boto3>=1.35"]
# ///
"""Publish a folder of photos as a photo album on Cloudflare R2.

For every photo in the folder this:
  * reads the capture date from Exif,
  * makes a web-sized "full" image (max 2048px, metadata and HDR gain maps
    stripped) and a square thumbnail,
  * uploads both to the R2 bucket under albums/<album>/{full,thumb}/,
  * writes data/albums/<album>.json, which the Hugo templates read.

Usage:
  scripts/publish_album.py photos/spain             # process + upload
  scripts/publish_album.py photos/spain --no-upload # only regenerate manifest
  scripts/publish_album.py photos/spain --out /tmp/albums  # also write images locally

Upload credentials come from environment variables (or a .env file at the
repo root): R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
FULL_MAX = 2048
THUMB_SIZE = 400
CACHE_CONTROL = "public, max-age=2592000"

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 36867
DATETIME = 306


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def capture_date(img: Image.Image) -> str | None:
    exif = img.getexif()
    raw = exif.get_ifd(EXIF_IFD).get(DATETIME_ORIGINAL) or exif.get(DATETIME)
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def encode_jpeg(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue()


def process(src: Path, album: str) -> tuple[dict, dict[str, bytes]]:
    with Image.open(src) as img:
        taken = capture_date(img)
        img = ImageOps.exif_transpose(img).convert("RGB")

        full = img.copy()
        full.thumbnail((FULL_MAX, FULL_MAX), Image.LANCZOS)
        thumb = ImageOps.fit(img, (THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)

    full_key = f"albums/{album}/full/{src.stem}.jpg"
    thumb_key = f"albums/{album}/thumb/{src.stem}.jpg"
    entry = {
        "name": src.stem,
        "taken": taken,
        "full": full_key,
        "width": full.width,
        "height": full.height,
        "thumb": thumb_key,
        "thumbWidth": thumb.width,
        "thumbHeight": thumb.height,
    }
    return entry, {full_key: encode_jpeg(full, 85), thumb_key: encode_jpeg(thumb, 80)}


def r2_client():
    missing = [v for v in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
               if not os.environ.get(v)]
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


def upload(client, bucket: str, key: str, data: bytes) -> bool:
    """Upload unless an identical object already exists. Returns True if uploaded."""
    md5 = hashlib.md5(data).hexdigest()
    try:
        head = client.head_object(Bucket=bucket, Key=key)
        if head.get("ETag", "").strip('"') == md5:
            return False
    except client.exceptions.ClientError:
        pass
    client.put_object(Bucket=bucket, Key=key, Body=data,
                      ContentType="image/jpeg", CacheControl=CACHE_CONTROL)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder of original photos, e.g. photos/spain")
    parser.add_argument("--album", help="album name (default: folder name); must match content/albums/<album>/")
    parser.add_argument("--no-upload", action="store_true", help="skip uploading to R2")
    parser.add_argument("--out", type=Path, help="also write processed images to this local folder")
    args = parser.parse_args()

    load_dotenv(REPO_ROOT / ".env")
    album = args.album or args.folder.resolve().name.lower()
    sources = sorted(p for p in args.folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    if not sources:
        sys.exit(f"No photos found in {args.folder}")

    print(f"Processing {len(sources)} photos for album '{album}'...")
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(lambda p: process(p, album), sources))

    # Oldest first; photos without a capture date go last, by filename.
    entries = sorted((r[0] for r in results), key=lambda e: (e["taken"] is None, e["taken"] or "", e["name"]))
    files = {k: v for _, f in results for k, v in f.items()}

    if args.out:
        for key, data in files.items():
            dest = args.out / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        print(f"Wrote {len(files)} images to {args.out}")

    if not args.no_upload:
        client = r2_client()
        bucket = os.environ["R2_BUCKET"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            uploaded = sum(pool.map(lambda kv: upload(client, bucket, *kv), files.items()))
        print(f"Uploaded {uploaded} images to r2://{bucket} ({len(files) - uploaded} unchanged)")

    manifest = REPO_ROOT / "data" / "albums" / f"{album}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"photos": entries}, indent=2) + "\n")
    total_mb = sum(len(v) for v in files.values()) / 1e6
    print(f"Wrote {manifest.relative_to(REPO_ROOT)} ({len(entries)} photos, {total_mb:.1f} MB of images)")


if __name__ == "__main__":
    main()
