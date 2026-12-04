---
title: "{{ replace .File.ContentBaseName "-" " " | title }}"
date: {{ .Date | time.Format "2006-01-02" }}
draft: true
# One broad category: Life, Travel, Food, Fitness or Outdoors.
categories: []
# Specific lowercase-hyphenated tags; reuse existing ones from /tags/ where possible.
tags: []
---
