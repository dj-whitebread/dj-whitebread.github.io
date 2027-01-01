#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""Share a published blog post on Threads.

The post's front matter says what to share:

    cover:
      image: "COVER.jpeg"
    threads:
      text: "A short description for Threads."

This posts `threads.text` followed by a blank line and the post's URL. The
cover image is attached (from the photo host, so run
scripts/publish_post_images.py first). A post without a cover is shared as
text with a link preview. After posting, `threads.id` and `threads.url` are
written back to the front matter, and a post that already has `threads.id` is
never shared again.

The blog post must be live first: not a draft, and its URL must return 200.

Usage:
  scripts/publish_threads.py 2026/12/31/new-years-eve-ruck            # share it
  scripts/publish_threads.py 2026/12/31/new-years-eve-ruck --dry-run  # preview only

Credentials come from .env (see threads_token.sh): THREADS_ACCESS_TOKEN and
THREADS_USER_ID. Each run refreshes the 60-day access token in .env.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

from _r2 import REPO_ROOT, load_dotenv

CONTENT_DIR = REPO_ROOT / "content" / "posts"
ENV_FILE = REPO_ROOT / ".env"
SITE_URL = "https://djwhitebread.com"
PHOTOS_URL = "https://photos.djwhitebread.com"
API = "https://graph.threads.com/v1.0"
MAX_CHARS = 500
USER_AGENT = "djwhitebread-publish-threads/1.0"

FRONT_MATTER = re.compile(r"\A---\n(.*?\n)---\n", re.S)
THREADS_BLOCK = re.compile(r"^threads:[ \t]*\n(?:[ \t]+.*\n)*", re.M)


def api(method: str, path: str, **params) -> dict:
    params["access_token"] = os.environ["THREADS_ACCESS_TOKEN"]
    data = urllib.parse.urlencode(params)
    url = path if path.startswith("https://") else f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(f"{url}?{data}")
    else:
        req = urllib.request.Request(url, data=data.encode(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
            msg = err.get("error_user_msg") or err.get("message") or err
        except ValueError:
            msg = e.reason
        raise SystemExit(f"Threads API error ({method} {path.split('?')[0]}): {msg}") from None


def url_ok(url: str) -> bool:
    try:
        # Cloudflare blocks urllib's default User-Agent on the photo host.
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status == 200
    except urllib.error.URLError:
        return False


def refresh_token() -> None:
    """Extend the long-lived token another 60 days and save it to .env."""
    try:
        new = api("GET", "https://graph.threads.com/refresh_access_token",
                  grant_type="th_refresh_token")["access_token"]
    except SystemExit as e:
        # Tokens under 24 hours old can't be refreshed yet; the current one still works.
        print(f"Note: token not refreshed ({e})")
        return
    os.environ["THREADS_ACCESS_TOKEN"] = new
    lines = [l for l in ENV_FILE.read_text().splitlines()
             if not l.startswith("THREADS_ACCESS_TOKEN=")]
    lines.append(f"THREADS_ACCESS_TOKEN={new}")
    ENV_FILE.write_text("\n".join(lines) + "\n")
    print("Refreshed Threads access token (valid 60 days).")


def wait_until_ready(container_id: str) -> None:
    for _ in range(30):
        status = api("GET", container_id, fields="status,error_message")
        if status.get("status") == "FINISHED":
            return
        if status.get("status") in ("ERROR", "EXPIRED"):
            raise SystemExit(f"Threads couldn't prepare the post: {status.get('error_message', status)}")
        time.sleep(3)
    raise SystemExit("Timed out waiting for Threads to prepare the post.")


def record(index: Path, fm_text: str, threads: dict, media_id: str, permalink: str) -> None:
    """Add threads.id and threads.url to the front matter."""
    src = index.read_text()
    block = THREADS_BLOCK.search(fm_text)
    new_fm = None
    if block:
        indent = re.search(r"\n([ \t]+)\S", block.group(0)).group(1)
        added = f'{indent}id: "{media_id}"\n{indent}url: "{permalink}"\n'
        new_fm = fm_text[:block.end()] + added + fm_text[block.end():]
        parsed = yaml.safe_load(new_fm).get("threads", {})
        if {k: v for k, v in parsed.items() if k not in ("id", "url")} != threads:
            new_fm = None
    if new_fm is None:
        sys.exit(f"Posted, but couldn't update {index.relative_to(REPO_ROOT)} automatically.\n"
                 f'Add under threads:\n  id: "{media_id}"\n  url: "{permalink}"')
    index.write_text(src.replace(fm_text, new_fm, 1))
    print(f"Recorded threads.id and threads.url in {index.relative_to(REPO_ROOT)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("post", help="post path under content/posts/, e.g. 2026/12/31/my-post")
    ap.add_argument("--dry-run", action="store_true", help="show what would be posted, then stop")
    args = ap.parse_args()

    rel = args.post.strip("/").removeprefix("content/posts/").removesuffix("/index.md")
    index = CONTENT_DIR / rel / "index.md"
    if not index.is_file():
        sys.exit(f"No post at {index.relative_to(REPO_ROOT)}")
    fm_match = FRONT_MATTER.match(index.read_text())
    if not fm_match:
        sys.exit(f"{index.relative_to(REPO_ROOT)} has no YAML front matter")
    fm_text = fm_match.group(1)
    fm = yaml.safe_load(fm_text) or {}

    threads = fm.get("threads")
    if not isinstance(threads, dict) or not str(threads.get("text") or "").strip():
        sys.exit('Add Threads text to the front matter first:\nthreads:\n  text: "..."')
    if threads.get("id"):
        sys.exit(f"Already on Threads: {threads.get('url') or threads['id']}")
    if fm.get("draft"):
        sys.exit("The post is still a draft; publish it first.")

    post_url = f"{SITE_URL}/posts/{rel}/"
    text = f"{str(threads['text']).strip()}\n\n{post_url}"
    if len(text) > MAX_CHARS:
        sys.exit(f"Threads text plus link is {len(text)} characters; the limit is {MAX_CHARS}.")
    cover = (fm.get("cover") or {}).get("image")
    image_url = f"{PHOTOS_URL}/posts/{rel}/{cover}" if cover else None

    print(f"Text ({len(text)}/{MAX_CHARS} chars):\n{text}\n")
    print(f"Image: {image_url or '(none; link preview instead)'}")
    if not url_ok(post_url):
        sys.exit(f"{post_url} isn't live yet; publish the post first.")
    if image_url and not url_ok(image_url):
        sys.exit(f"{image_url} isn't published; run scripts/publish_post_images.py {rel}")
    if args.dry_run:
        return

    missing = [v for v in ("THREADS_ACCESS_TOKEN", "THREADS_USER_ID") if not os.environ.get(v)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)} (run ./threads_token.sh)")
    refresh_token()

    user = os.environ["THREADS_USER_ID"]
    if image_url:
        container = api("POST", f"{user}/threads", media_type="IMAGE", image_url=image_url, text=text)
    else:
        container = api("POST", f"{user}/threads", media_type="TEXT", text=text, link_attachment=post_url)
    wait_until_ready(container["id"])
    media_id = api("POST", f"{user}/threads_publish", creation_id=container["id"])["id"]
    permalink = api("GET", media_id, fields="permalink").get("permalink", "")
    print(f"Posted to Threads: {permalink or media_id}")
    record(index, fm_text, threads, media_id, permalink)


if __name__ == "__main__":
    load_dotenv()
    main()
