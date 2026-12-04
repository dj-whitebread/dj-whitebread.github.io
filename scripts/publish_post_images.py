#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow>=11", "boto3>=1.35"]
# ///
"""Publish blog post images to Cloudflare R2.

Original photos for a post live in the gitignored folder
photos/posts/<post path>/, mirroring content/posts/<post path>/index.md, e.g.
photos/posts/2026/12/4/my-post/beach.jpg. Posts refer to them by filename:
![caption](beach.jpg), or `cover: {image: "beach.jpg"}` in front matter.

For each image this:
  * makes a web-sized copy (max 2048px, Exif rotation applied, metadata and
    HDR gain maps stripped) in the same format and with the same filename,
  * uploads it to the R2 bucket as posts/<post path>/<filename>,
  * records it in data/post_images.json, which the Hugo templates read.
It then checks that every image referenced by a post has been published.

Usage:
  scripts/publish_post_images.py                    # all posts in photos/posts/
  scripts/publish_post_images.py 2026/12/4/my-post  # just these posts
  scripts/publish_post_images.py --no-upload        # only regenerate manifest
  scripts/publish_post_images.py --check            # only check references

Upload credentials: see scripts/_r2.py.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps

from _r2 import REPO_ROOT, load_dotenv, upload_all, write_local

PHOTOS_DIR = REPO_ROOT / "photos" / "posts"
CONTENT_DIR = REPO_ROOT / "content" / "posts"
MANIFEST = REPO_ROOT / "data" / "post_images.json"
MAX_SIZE = 2048
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                 ".gif": "image/gif", ".webp": "image/webp"}
PIL_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}

MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
COVER_IMAGE = re.compile(r"^cover:\s*\n(?:[ \t]+.*\n)*?[ \t]+image:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", re.M)


def process(src: Path) -> tuple[bytes, int, int]:
    ext = src.suffix.lower()
    with Image.open(src) as img:
        if ext == ".gif":
            # Keep GIFs (possibly animated) byte-for-byte.
            return src.read_bytes(), img.width, img.height
        img = ImageOps.exif_transpose(img)
        img.thumbnail((MAX_SIZE, MAX_SIZE), Image.LANCZOS)
        buf = io.BytesIO()
        fmt = PIL_FORMATS[ext]
        if fmt == "JPEG":
            img.convert("RGB").save(buf, fmt, quality=85, optimize=True, progressive=True)
        elif fmt == "WEBP":
            img.save(buf, fmt, quality=85)
        else:
            img.save(buf, fmt, optimize=True)
        return buf.getvalue(), img.width, img.height


def post_dirs(selected: list[str]) -> list[Path]:
    if selected:
        dirs = []
        for s in selected:
            rel = s.strip("/").removeprefix("photos/posts/").removeprefix("content/posts/")
            d = PHOTOS_DIR / rel
            if not d.is_dir():
                sys.exit(f"No folder {d.relative_to(REPO_ROOT)}")
            dirs.append(d)
        return dirs
    return sorted({p.parent for p in PHOTOS_DIR.rglob("*") if p.suffix.lower() in CONTENT_TYPES})


def strip_front_matter_comments(text: str) -> str:
    """Drop YAML comment lines (e.g. the archetype's example image) from front matter."""
    m = re.match(r"---\n(.*?\n)---\n", text, re.S)
    if not m:
        return text
    fm = re.sub(r"^[ \t]*#.*\n", "", m.group(1), flags=re.M)
    return f"---\n{fm}---\n{text[m.end():]}"


def referenced_images() -> dict[str, set[str]]:
    """{post path: {image filenames}} for relative image references in posts."""
    refs: dict[str, set[str]] = {}
    for md in CONTENT_DIR.rglob("index.md"):
        text = strip_front_matter_comments(md.read_text())
        names = MD_IMAGE.findall(text) + COVER_IMAGE.findall(text)
        names = {n.removeprefix("./") for n in names if not re.match(r"^(https?:)?//|^/", n)}
        if names:
            refs[md.parent.relative_to(CONTENT_DIR).as_posix()] = names
    return refs


def check(manifest: dict) -> bool:
    missing = [f"{post}/{name}" for post, names in sorted(referenced_images().items())
               for name in sorted(names) if name not in manifest.get(post, {})]
    if missing:
        print(f"\n{len(missing)} referenced image(s) not published "
              f"(add them to photos/posts/<post>/ and re-run):")
        for m in missing:
            print(f"  {m}")
        return False
    print("All images referenced by posts are published.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("posts", nargs="*", help="post paths, e.g. 2026/12/4/my-post (default: all)")
    parser.add_argument("--no-upload", action="store_true", help="skip uploading to R2")
    parser.add_argument("--out", type=Path, help="also write processed images to this local folder")
    parser.add_argument("--check", action="store_true", help="only check that referenced images are published")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    if args.check:
        sys.exit(0 if check(manifest) else 1)

    load_dotenv()
    dirs = post_dirs(args.posts)
    sources = [p for d in dirs for p in sorted(d.iterdir()) if p.suffix.lower() in CONTENT_TYPES]
    skipped = [p for d in dirs for p in d.iterdir() if p.is_file() and p.suffix.lower() not in CONTENT_TYPES
               and not p.name.startswith(".")]
    for p in skipped:
        print(f"Skipping unsupported file {p.relative_to(REPO_ROOT)} (export as JPEG/PNG)")
    if not sources:
        sys.exit("No images found to publish.")

    print(f"Processing {len(sources)} images from {len(dirs)} posts...")
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(process, sources))

    files: dict[str, tuple[bytes, str]] = {}
    for d in dirs:
        manifest[d.relative_to(PHOTOS_DIR).as_posix()] = {}
    for src, (data, w, h) in zip(sources, results):
        post = src.parent.relative_to(PHOTOS_DIR).as_posix()
        files[f"posts/{post}/{src.name}"] = (data, CONTENT_TYPES[src.suffix.lower()])
        manifest[post][src.name] = {"width": w, "height": h}

    if args.out:
        write_local(files, args.out)
    if not args.no_upload:
        upload_all(files)

    manifest = {k: dict(sorted(v.items())) for k, v in sorted(manifest.items()) if v}
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    total_mb = sum(len(d) for d, _ in files.values()) / 1e6
    print(f"Wrote {MANIFEST.relative_to(REPO_ROOT)} ({len(files)} images, {total_mb:.1f} MB)")
    if not check(manifest):
        sys.exit(1)


if __name__ == "__main__":
    main()
