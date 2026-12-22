#!/usr/bin/env bash
# Uploads the built files into the release layers-YYYY-MM and merges layers.json.
# DIR/themes (scripts/theme-fetch.sh) adds the GeoKuk themes: both ZIPs are uploaded with their .sha256, and GeoKuk-tema.zip is written
# into layers.json (scripts/theme-catalog.py; GeoKuk-tema-PAWS.zip is an asset only).
# With DIR/themes only (no region), the themes are added to an existing draft release that has a layers.json (workflow themes.yml).
# Env: GH_TOKEN, GITHUB_REPOSITORY, MODE (draft|release), DIR (one sub-folder per region with its files and layers.json), TAG (optional).
set -euo pipefail
: "${GH_TOKEN:?}" "${GITHUB_REPOSITORY:?}" "${MODE:?}" "${DIR:?}"
# download-artifact puts a single artifact straight into DIR; keep one folder per region
if [ -f "$DIR/layers.json" ]; then
  mkdir -p "$DIR/single"
  find "$DIR" -maxdepth 1 -type f -exec mv {} "$DIR/single/" \;
fi
themes=
[ -s "$DIR/themes/themes.meta.json" ] && themes=1
regions=
ls "$DIR"/*/layers.json > /dev/null 2>&1 && regions=1
[ -n "$regions" ] || [ -n "$themes" ] || { echo "No built region to publish" >&2; exit 1; }
R=$(cd "$(dirname "$0")/.." && pwd)
TAG=${TAG:-layers-$(date -u +%Y-%m)}
[[ "$TAG" =~ ^layers-[0-9]{4}-[0-9]{2}[a-z0-9-]*$ ]] || { echo "Invalid TAG: $TAG" >&2; exit 2; }
# The check-draft job of layers.yml verifies the same draft.
[ -z "${GITHUB_OUTPUT:-}" ] || echo "tag=$TAG" >> "$GITHUB_OUTPUT"
api() { gh api "$@"; }
ID=$(api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate --jq ".[]|select(.tag_name==\"$TAG\")|.id" | head -1)
# Another draft release layers-* does not change this one, but finalize without TAG would refuse to choose; name it.
api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate \
  --jq ".[]|select(.draft and (.tag_name|startswith(\"layers-\")) and .tag_name != \"$TAG\")|.tag_name" \
  | while read -r other; do echo "::warning::Another draft release exists: $other (this run writes $TAG)"; done
if [ -z "$ID" ] && [ -z "$regions" ]; then
  echo "Release $TAG does not exist; themes are only added to an existing draft release" >&2
  exit 1
fi
if [ -z "$ID" ]; then
  ID=$(api -X POST "repos/$GITHUB_REPOSITORY/releases" -f tag_name="$TAG" -f name="Layers $TAG" -F draft=true \
    -f body="Offline map layers for GeoKuk (tourist, contours, elevation data). See README.md and layers.json." --jq .id)
  echo "Created draft release $TAG ($ID)"
fi
if [ "$MODE" = draft ] && [ "$(api "repos/$GITHUB_REPOSITORY/releases/$ID" --jq .draft)" != true ]; then
  echo "Release $TAG is already published; refusing to change it in draft mode" >&2
  exit 1
fi
mkdir -p "$DIR/existing"
asset_id() { api "repos/$GITHUB_REPOSITORY/releases/$ID/assets" --paginate --jq ".[]|select(.name==\"$1\")|.id" | head -1; }
download_catalog() { # $1 release id
  aid=$(api "repos/$GITHUB_REPOSITORY/releases/$1/assets" --paginate --jq '.[]|select(.name=="layers.json")|.id' | head -1)
  [ -n "$aid" ] && api -H "Accept: application/octet-stream" "repos/$GITHUB_REPOSITORY/releases/assets/$aid" > "$DIR/existing/layers.json" || return 1
}
if ! download_catalog "$ID"; then
  [ -n "$regions" ] || { echo "Release $TAG has no layers.json to add the themes to" >&2; exit 1; }
  latest=$(api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .id 2>/dev/null || true)
  [ -n "$latest" ] && download_catalog "$latest" || true
fi
# The fragments are merged with each other first: parts of a region built together make a complete layer, and only the parts that
# were not built are taken over from the existing catalogue.
cur=
for frag in "$DIR"/*/layers.json; do
  [ -f "$frag" ] && [ "$frag" != "$DIR/existing/layers.json" ] || continue
  if [ -n "$cur" ]; then
    python3 "$R/scripts/merge-catalog.py" "$cur" "$frag" "$DIR/merged.json"
    mv "$DIR/merged.json" "$DIR/layers.json"
  else
    cp "$frag" "$DIR/layers.json"
  fi
  cur="$DIR/layers.json"
done
if [ -z "$regions" ]; then
  cp "$DIR/existing/layers.json" "$DIR/layers.json"
elif [ -s "$DIR/existing/layers.json" ]; then
  python3 "$R/scripts/merge-catalog.py" "$DIR/existing/layers.json" "$DIR/layers.json" "$DIR/merged.json"
  mv "$DIR/merged.json" "$DIR/layers.json"
fi
if [ -n "$themes" ]; then
  python3 "$R/scripts/theme-catalog.py" "$DIR/layers.json" "$DIR/themes" "$TAG"
fi
LIMIT=$((2 * 1024 * 1024 * 1024))
python3 "$R/scripts/omit-large.py" "$DIR/layers.json" "$LIMIT"
cat "$R/licenses/OSM.txt" > "$DIR/LICENSES.txt"; printf '\n\n' >> "$DIR/LICENSES.txt"; cat "$R/licenses/COPERNICUS.txt" >> "$DIR/LICENSES.txt"
for f in "$DIR"/*/*.map "$DIR"/*/*.dem*.zip "$DIR"/*/*.poly "$DIR"/themes/*.zip "$DIR"/themes/*.zip.sha256 "$DIR"/LICENSES.txt "$DIR"/layers.json; do
  [ -f "$f" ] || continue
  name=$(basename "$f")
  size=$(stat -c %s "$f")
  if [ "$size" -ge "$LIMIT" ]; then
    echo "::warning::$name is 2 GiB or larger and is not uploaded"
    continue
  fi
  for attempt in 1 2 3 4; do
    old=$(asset_id "$name" || true)
    [ -z "$old" ] || api -X DELETE "repos/$GITHUB_REPOSITORY/releases/assets/$old"
    curl -fsS --retry 3 --retry-all-errors -X POST -H "Authorization: Bearer $GH_TOKEN" -H "Content-Type: application/octet-stream" \
      -T "$f" "https://uploads.github.com/repos/$GITHUB_REPOSITORY/releases/$ID/assets?name=$name" > /dev/null || true
    got=$(api "repos/$GITHUB_REPOSITORY/releases/$ID/assets" --paginate --jq ".[]|select(.name==\"$name\" and .state==\"uploaded\")|.size" | head -1)
    [ "$got" = "$size" ] && break
    [ "$attempt" -lt 4 ] || { echo "Upload of $name failed" >&2; exit 1; }
  done
  echo "uploaded $name"
done
# MODE=release does not publish here: the job publish of layers.yml runs scripts/finalize.sh next, which publishes the draft only when
# all its checks pass (the same as finalize).
