#!/usr/bin/env bash
# Starts the workflow Layers for the draft release of the current month (publish=draft, all regions and types); finalize stays manual.
# Does nothing when the month already has a published release. A draft release layers-* that waits for finalize is an error, so that
# drafts do not pile up and a draft in work is not rewritten.
# Env: GH_TOKEN (actions: write; contents: write, as drafts are visible only with it), GITHUB_REPOSITORY; optional DRY_RUN=1 (only the checks).
set -euo pipefail
: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}"
tag=layers-$(date -u +%Y-%m)
releases=$(gh api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate \
  --jq '.[]|select(.tag_name|startswith("layers-"))|"\(if .draft then "draft" else "published" end) \(.tag_name)"')
drafts=$(awk '$1 == "draft" {print $2}' <<< "$releases" | paste -sd ' ' -)
if [ -n "$drafts" ]; then
  echo "::error::Draft release $drafts waits for finalize; publish or delete it, then start Layers with publish=draft and tag=$tag" >&2
  exit 1
fi
if grep -qE "^published ${tag}[a-z]?\$" <<< "$releases"; then
  echo "::notice::$tag is already published, nothing to build"
  exit 0
fi
if [ "${DRY_RUN:-}" = 1 ]; then
  echo "Dry run: Layers with publish=draft and tag=$tag would start"
  exit 0
fi
gh api -X POST "repos/$GITHUB_REPOSITORY/actions/workflows/layers.yml/dispatches" -f ref=main \
  -f 'inputs[regions]=all' -f 'inputs[types]=all' -f 'inputs[publish]=draft' -f "inputs[tag]=$tag"
echo "Layers started with publish=draft and tag=$tag"
