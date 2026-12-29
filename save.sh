#!/bin/sh
# Commit live/ to the `data` branch. Refuses if any saved prediction or outcome changed.
set -e
cd live
git add -A
changed=$(git diff --cached --numstat -- predictions outcomes.csv | awk '$2 > 0')
if [ -n "$changed" ]; then
  echo "A saved prediction or outcome was changed. Refusing to publish."
  exit 1
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git diff --cached --quiet || git commit -q -m "$1 $(date -u +%FT%H:%MZ)"
git push -q origin HEAD:data
