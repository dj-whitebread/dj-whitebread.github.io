---
name: publish-post
description: 'Publish a blog post on djwhitebread.com, or create a new one. Use when the user says "publish post", "publish the new post", "publish <title>", "the post isn''t showing up", or asks to create a new blog post. Cleans up the post''s front matter and markdown, uploads its images to Cloudflare R2 with scripts/publish_post_images.py, clears the draft flag, verifies the build, commits/pushes, confirms the post is live, and shares it on Threads with scripts/publish_threads.py when the front matter has threads.text.'
argument-hint: '<post title or path under content/posts/>'
---

# Publish a Blog Post

Posts live at `content/posts/<Y>/<M>/<D>/<slug>/index.md` (year, month and day are
**not** zero-padded in the path, e.g. `2025/7/16/our-european-workcation`).
Post images are **never committed to git**: originals live in the gitignored
`photos/posts/<post path>/` and
[scripts/publish_post_images.py](../../../scripts/publish_post_images.py) resizes
and uploads them to R2, recording them in `data/post_images.json`.

Two things silently keep a post off the site, so always check both:
- `draft: true` (the archetype adds it). The production build has
  `buildDrafts = false` and skips drafts without failing.
- A `date` in the future. `buildFuture = false`, and a bare date means midnight UTC.

## Procedure

### 1. Find or create the post
- Match the user's title or path against `content/posts/**/index.md`. When it's
  ambiguous, prefer uncommitted or most recently changed posts (`git status`, `git log`),
  and ask if it's still unclear.
- **New post:** build the slug from the title (lowercase, words joined with hyphens,
  punctuation dropped) and use today's date:
  ```sh
  hugo new content posts/<Y>/<M>/<D>/<slug>/index.md
  mkdir -p photos/posts/<Y>/<M>/<D>/<slug>
  ```
  Set `title` to the user's exact wording. If they want it shared on Threads,
  uncomment the `threads:` example and leave `text` for them to fill in. Tell the
  user where to put photos and stop here unless they also asked to publish it.

### 2. Clean up front matter
- `title`: quoted and in the user's wording.
- `date`: `YYYY-MM-DD`, zero-padded (Hugo fails on `2026-12-3`), and not later than
  today. It normally matches the path date.
- **Remove `draft: true`.**
- `categories`: exactly one of `Life`, `Travel`, `Food`, `Fitness`, `Outdoors`.
- `tags`: lowercase and hyphenated. Reuse existing tags. To list them, run:
  `grep -rh '^tags:' content/posts | tr -d '[]"' | sed 's/tags://' | tr ',' '\n' | sed 's/^ *//' | sort | uniq -c | sort -rn`.
  Lowercase any capitalised tag (`Christmas` becomes `christmas`). Ask before
  inventing several new tags.
- Delete the archetype's instruction comments (`# One broad category…`,
  `# Specific lowercase…`, `# Images: …`, `# Threads: …`, `# Shared on Threads…`
  and the commented `# cover:` and `# threads:` examples).
- `cover.image`: keep it if set. If it's unset and the post has images, offer to use
  the first one.
- `threads.text`: keep it if set; it's shared in step 8. Fix formatting only, like the
  body. It plus a blank line and the post URL must fit in 500 characters. If it's
  empty or missing, ask whether the user wants to share the post on Threads and, if
  so, what text to use; don't write it for them. Remove an empty `threads:` block if
  they don't.

### 3. Clean up the markdown body
Fix formatting only. **Don't rewrite the user's prose.** Point out likely typos or
garbled sentences, and change wording only if the user agrees.
- Put one blank line between paragraphs, images and headings. Remove trailing
  whitespace and runs of blank lines. End the file with exactly one newline.
- Images: `![alt](FILENAME)`, using a bare filename from the post's photo folder
  with the exact case. Suggest short alt text where it's empty.
- Links to the site use `https://djwhitebread.com/...`. If there's a matching
  album under `content/albums/`, offer to link to it.
- Body headings start at `##`, because the title is the H1.

### 4. Upload images
- Every image referenced by the body or `cover.image` must exist in
  `photos/posts/<post path>/`. Formats are `.jpg`, `.jpeg`, `.png`, `.gif` and
  `.webp`. HEIC isn't supported, so ask the user to export as JPEG. If a file is
  missing, list it and stop.
- Check `.env` key names only (`sed -E 's/=.*//' .env`): it needs `R2_ACCOUNT_ID`,
  `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `R2_BUCKET`. **Never print the values.**
- Run it for just this post. Re-running is safe because unchanged images are skipped:
  ```sh
  scripts/publish_post_images.py <Y>/<M>/<D>/<slug>
  ```
  It must end with `All images referenced by posts are published.` Check that
  `git diff data/post_images.json` only **adds** this post's entry.
- The manifest records each image's size. If images are under about 1000px on the
  long side, mention that they're small exports.

### 5. Verify
- `curl -s -o /dev/null -w "%{http_code}"` each
  `<params.photos.baseURL>/posts/<post path>/<filename>`. Each must return `200`.
- Run `hugo --minify -d "$(mktemp -d)"`. It must succeed: an unpublished image
  is a build **error** for non-draft posts. Confirm that
  `posts/<post path>/index.html` exists, that its `<img>` tags point at the photo
  host, and that the home page `index.html` links to the post. Delete the
  temporary directory afterwards.

### 6. Commit and push
- Stage **only** the post's `index.md`, `data/post_images.json` and any posts or
  albums edited at the user's request. Leave unrelated changes unstaged.
- `git diff --cached --name-only` must not contain image files.
- Use the commit message `Publish "<Title>" post`, then run `git push origin main`.

### 7. Confirm it's live
- Wait for the deploy: run `gh run watch <id> --exit-status`, getting the id from
  `gh run list -L1`.
- `curl` `https://djwhitebread.com/posts/<post path>/`. It must return `200`.

### 8. Share on Threads
Skip this step if the post has no `threads.text`, or it already has `threads.id`
(it was shared before; never share a post twice).
- Check `.env` key names only: it needs `THREADS_ACCESS_TOKEN` and `THREADS_USER_ID`.
  If they're missing, or the script reports an expired or invalid token, ask the user
  to get a new authorization code (the link is in the header comment of
  `threads_token.sh`) and run `./threads_token.sh '<code>'`.
- Run it for just this post:
  ```sh
  scripts/publish_threads.py <Y>/<M>/<D>/<slug>
  ```
  It checks the post is live and the cover image is published, refreshes the
  60-day token in `.env`, posts the text + cover image + post link, and writes
  `threads.id` and `threads.url` back to the front matter. Use `--dry-run` to preview.
- Commit only the post's `index.md` with the message `Share "<Title>" on Threads`
  and run `git push origin main`. This records that the post was shared.

### 9. Report
- Report the URL, the category and tags, the image count (uploaded vs unchanged),
  the Threads post URL (if shared), any prose issues you flagged, and the commit hashes.
