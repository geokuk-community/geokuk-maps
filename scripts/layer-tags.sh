#!/usr/bin/env bash
# Prints the tags (scripts/map-tags.py) in the headers of all tourist and contours maps of a layers.json, sorted and without duplicates;
# reads the first MiB of each map.
# Usage: layer-tags.sh layers.json tag dir   (dir/<release>.assets.json of every release that layers.json points to)
# Env: GH_TOKEN, GITHUB_REPOSITORY.
set -euo pipefail
: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}"
R=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/headers"
python3 "$R/scripts/finalize-check.py" map-assets "$1" "$2" "$3" > "$work/maps.txt"
echo "Reading the headers of $(wc -l < "$work/maps.txt") maps" >&2
export GH_TOKEN GITHUB_REPOSITORY
xargs -r -P 8 -L 1 "$R/scripts/map-header.sh" "$work/headers" < "$work/maps.txt"
for f in "$work"/headers/*.map; do python3 "$R/scripts/map-tags.py" "$f"; done | sort -u > "$work/tags.txt"
echo "Tags of the layers: $(wc -l < "$work/tags.txt")" >&2
cat "$work/tags.txt"
