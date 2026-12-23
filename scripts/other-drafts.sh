#!/usr/bin/env bash
# Warns about every draft release layers-* other than TAG. Drafts are visible only to a token with contents: write.
# Env: GH_TOKEN, GITHUB_REPOSITORY, TAG (optional, default the current month).
set -euo pipefail
: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}"
TAG=${TAG:-layers-$(date -u +%Y-%m)}
[[ "$TAG" =~ ^layers-[0-9]{4}-[0-9]{2}[a-z0-9-]*$ ]] || { echo "Invalid TAG: $TAG" >&2; exit 2; }
gh api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate \
  --jq ".[]|select(.draft and (.tag_name|startswith(\"layers-\")) and .tag_name != \"$TAG\")|.tag_name" \
  | while read -r other; do echo "::warning::Another draft release exists: $other (this run writes $TAG)"; done
