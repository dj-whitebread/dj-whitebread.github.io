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
  scripts/publish_album.py photos/albums/spain                    # process + upload
  scripts/publish_album.py photos/albums/spain --no-upload        # only regenerate manifest
  scripts/publish_album.py photos/albums/spain --out /tmp/albums  # also write images locally

Upload credentials: see scripts/_r2.py.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from _r2 import REPO_ROOT, load_dotenv, upload_all, write_local

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
FULL_MAX = 2048
THUMB_SIZE = 400

EXIF_IFD = 0x8769
DATETIME_ORIGINAL = 36867
DATETIME = 306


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder of original photos, e.g. photos/albums/spain")
    parser.add_argument("--album", help="album name (default: folder name); must match content/albums/<album>/")
    parser.add_argument("--no-upload", action="store_true", help="skip uploading to R2")
    parser.add_argument("--out", type=Path, help="also write processed images to this local folder")
    args = parser.parse_args()

    load_dotenv()
    album = args.album or args.folder.resolve().name.lower()
    sources = sorted(p for p in args.folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    if not sources:
        sys.exit(f"No photos found in {args.folder}")

    print(f"Processing {len(sources)} photos for album '{album}'...")
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(lambda p: process(p, album), sources))

    # Oldest first; photos without a capture date go last, by filename.
    entries = sorted((r[0] for r in results), key=lambda e: (e["taken"] is None, e["taken"] or "", e["name"]))
    files = {k: (v, "image/jpeg") for _, f in results for k, v in f.items()}

    if args.out:
        write_local(files, args.out)
    if not args.no_upload:
        upload_all(files)

    manifest = REPO_ROOT / "data" / "albums" / f"{album}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"photos": entries}, indent=2) + "\n")
    total_mb = sum(len(d) for d, _ in files.values()) / 1e6
    print(f"Wrote {manifest.relative_to(REPO_ROOT)} ({len(entries)} photos, {total_mb:.1f} MB of images)")


if __name__ == "__main__":
    main()
