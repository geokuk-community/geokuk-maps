#!/usr/bin/env bash
# Checks the GeoKuk themes in DIR (scripts/theme-fetch.sh) against the headers of every tourist and contours map of a published release
# of the layers; only reads.
# Env: GH_TOKEN, GITHUB_REPOSITORY, DIR, TAG (optional, default the latest release).
set -euo pipefail
: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}" "${DIR:?}"
R=$(cd "$(dirname "$0")/.." && pwd)
TAG=${TAG:-}
[ -z "$TAG" ] || [[ "$TAG" =~ ^layers-[0-9]{4}-[0-9]{2}[a-z0-9-]*$ ]] || { echo "Invalid TAG: $TAG" >&2; exit 2; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
api() { gh api "$@"; }
assets() { # $1 release tag: writes $work/<tag>.assets.json
  local id
  id=$(python3 -c 'import json,sys; print(next((r["id"] for r in json.load(open(sys.argv[1])) if r["tag_name"] == sys.argv[2] and not r["draft"]), ""))' "$work/releases.json" "$1")
  [ -n "$id" ] || { echo "Release $1 is not published" >&2; return 1; }
  api "repos/$GITHUB_REPOSITORY/releases/$id/assets" --paginate > "$work/$1.assets.json"
}
api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate > "$work/releases.json"
[ -n "$TAG" ] || TAG=$(api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .tag_name)
echo "Layers release $TAG"
assets "$TAG"
aid=$(python3 "$R/scripts/finalize-check.py" asset-id "$work/$TAG.assets.json" layers.json)
api -H "Accept: application/octet-stream" "repos/$GITHUB_REPOSITORY/releases/assets/$aid" > "$work/layers.json"
others=$(python3 "$R/scripts/finalize-check.py" other-tags "$work/layers.json" "$TAG")
for other in $others; do assets "$other"; done
"$R/scripts/layer-tags.sh" "$work/layers.json" "$TAG" "$work" > "$work/tags.txt"
python3 "$R/scripts/theme-check.py" geokuk "$DIR/GeoKuk-tema.zip" --tags "$work/tags.txt" --notice
python3 "$R/scripts/theme-check.py" paws "$DIR/GeoKuk-tema-PAWS.zip"
