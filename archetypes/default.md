---
title: "{{ replace .File.ContentBaseName "-" " " | title }}"
date: {{ .Date | time.Format "2006-01-02" }}
draft: true
# One broad category: Life, Travel, Food, Fitness or Outdoors.
categories: []
# Specific lowercase-hyphenated tags; reuse existing ones from /tags/ where possible.
tags: []
# Images: put originals in photos/posts/<this post's path>/, reference them by
# filename (![caption](beach.jpg) or a cover image like below), then run
# scripts/publish_post_images.py <this post's path> to upload them to R2.
# cover:
#   image: "beach.jpg"
# Threads: after the post is live, scripts/publish_threads.py <this post's path>
# shares this text, the cover image and a link to the post on Threads.
# threads:
#   text: "A short description for Threads."
---
