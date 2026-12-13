#!/usr/bin/env bash
# Keep the `data` branch as ONE commit (amended each run) so history doesn't bloat.
# Pushing from the existing worktree means only new/changed blobs are uploaded.
set -euo pipefail
cd store
git config user.name "oddsbot"; git config user.email "oddsbot@users.noreply.github.com"
git add -A
if git rev-parse -q --verify HEAD >/dev/null; then
  git commit -q --amend -m "data snapshot $(date -u +%Y-%m-%dT%H:%MZ)" || true
else
  git commit -q -m "data snapshot $(date -u +%Y-%m-%dT%H:%MZ)"
fi
git push -q -f origin HEAD:data
