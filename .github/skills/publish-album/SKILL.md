---
name: publish-album
description: 'Publish or update a photo album on djwhitebread.com from a folder under photos/albums/. Use when the user says "publish new album <name>", "publish album <name>", "add photo album", "update album <name>", or adds photos to photos/albums/<name>/. Uploads photos to Cloudflare R2, writes the album manifest and content page, verifies the build, and commits/pushes.'
argument-hint: '<album folder name under photos/albums/>'
---

# Publish a Photo Album

Album photos are **never committed to git**. Originals live in the gitignored
`photos/albums/<folder>/`; [scripts/publish_album.py](../../../scripts/publish_album.py)
resizes them, uploads them to Cloudflare R2 (served from `params.photos.baseURL`
in `hugo.toml`), and writes `data/albums/<slug>.json`. Hugo renders
`content/albums/<slug>/index.md` using that manifest.

## Procedure

### 1. Resolve the album
- `<folder>` is the user's name. Find `photos/albums/<folder>/` (match case-insensitively
  if needed). If missing, list the folders in `photos/albums/` and ask which one.
- Confirm it contains `.jpg`, `.jpeg`, `.png` or `.webp` files. HEIC isn't supported:
  ask the user to export as JPEG.
- `<slug>`: lowercase `<folder>`, with spaces/underscores replaced by hyphens and other
  punctuation removed (e.g. `New York` becomes `new-york`). The slug is the URL
  (`/albums/<slug>/`), the R2 prefix and the content folder name.
- If `content/albums/<slug>/index.md` already exists, this is an **update**.
  Keep the existing front matter and skip step 3's questions.

### 2. Check prerequisites
- `.env` at the repo root must define `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
  `R2_SECRET_ACCESS_KEY` and `R2_BUCKET`. Check key names only, e.g.
  `sed -E 's/=.*//' .env`. **Never print, echo or log the values.**
- `uv` must be on PATH (the script declares its own dependencies).

### 3. Ask for album details (new albums only)
Ask in one form, with defaults:
- **Title**: default is `<folder>` in title case.
- **Cover photo**: a filename from the folder; blank means the earliest photo.
- **Commit and push when done?**: default yes.

### 4. Upload and generate the manifest
```sh
scripts/publish_album.py photos/albums/<folder> --album <slug>
```
The script skips files already in R2 that haven't changed, so re-running it is safe.
It prints how many photos were processed and uploaded.

### 5. Create the content page (new albums only)
Create `content/albums/<slug>/index.md`. Set `date` to the date part of the
earliest non-null `taken` in `data/albums/<slug>.json`, or today if none:
```yaml
---
title: "<Title>"
date: <YYYY-MM-DD>
# Album cover shown on the Photo Albums page: the filename (extension optional)
# of any photo in this album. If omitted, the earliest photo is used.
coverPhoto: "<cover filename>"   # omit this line if no cover was chosen
---
```

### 6. Verify
- **Images are live:** read `baseURL` from `[params.photos]` in `hugo.toml`, then
  `curl -s -o /dev/null -w "%{http_code}"` the `thumb` and `full` URLs of the first
  photo in the manifest. Both must return `200`.
- **Build:** run `hugo --minify -d "$(mktemp -d)"`. It must succeed, with no
  warnings mentioning the album (a missing manifest or an unknown `coverPhoto`
  both warn). Confirm `albums/<slug>/index.html` exists, has one `album-thumb`
  per photo, and that `albums/index.html` links to `/albums/<slug>/`. Delete the
  temporary directory afterwards.

### 7. Offer to tag a related blog post
Look for posts in `content/posts/` that mention the album: a link to `/albums/<slug>/`,
or the trip name in the title or body, especially recent ones. If you find any, ask
whether to add the `photos` tag and the trip's place tag (e.g. `spain`) to their
front matter `tags` list. Keep existing tags, and use lowercase, hyphenated
names that match existing ones (see the `tags:` lines in other posts). Include
these edits in the commit in the next step.

### 8. Commit and push (if the user agreed)
- Stage **only** `data/albums/<slug>.json`, `content/albums/<slug>/`, and any
  posts tagged in step 7. Leave unrelated changes unstaged.
- Run `git diff --cached --name-only`. It must not contain image files. If it
  does, unstage them and stop.
- Commit message: `Add <Title> photo album (<N> photos)`, or for an update:
  `Update <Title> photo album (<N> photos)`.
- `git push origin main`. GitHub Actions then rebuilds the site.

### 9. Report
Give the album URL (`https://djwhitebread.com/albums/<slug>/`), the photo count and
date range, the cover used, how many images were uploaded vs unchanged, and the
commit hash if pushed.

## Notes
- Removing a photo from the folder and re-publishing drops it from the album, but
  its old R2 objects remain. That's harmless, so don't delete them unless asked.
- To change the title, date or cover later, edit `content/albums/<slug>/index.md`;
  no re-upload is needed.
