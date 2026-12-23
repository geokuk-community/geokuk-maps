#!/usr/bin/env bash
# Pull request check of scripts/monthly-draft.sh against a stub of gh: when it starts Layers, with which inputs, and when it does not.
set -euo pipefail
T=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$T/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tag=layers-$(date -u +%Y-%m)
fail() { cat "$work/out.txt"; echo "FAIL: $*" >&2; exit 1; }
run() { # $1 = releases, $2 = DRY_RUN
  rm -f "$work/posted"
  PATH="$T/stub:$PATH" RELEASES="$1" POSTED="$work/posted" GH_TOKEN=x GITHUB_REPOSITORY=o/r DRY_RUN="${2:-}" \
    bash "$R/scripts/monthly-draft.sh" > "$work/out.txt" 2>&1
}
old='{"tag_name": "layers-2020-01", "draft": false}, {"tag_name": "v1", "draft": true}'
run "[$old]" || fail "it did not start"
for want in ref=main 'inputs[regions]=all' 'inputs[types]=all' 'inputs[publish]=draft' "inputs[tag]=$tag"; do
  grep -qxF "$want" "$work/posted" || fail "Layers was not started with $want"
done
# Every input is an input of layers.yml.
sed -nE 's/^inputs\[(.+)\]=.*/\1/p' "$work/posted" | while read -r input; do
  grep -qE "^      $input:\$" "$R/.github/workflows/layers.yml" || { echo "FAIL: layers.yml has no input $input" >&2; exit 1; }
done
run "[$old]" 1 || fail "the dry run failed"
[ ! -e "$work/posted" ] || fail "the dry run started Layers"
for published in "$tag" "${tag}b"; do
  run "[$old, {\"tag_name\": \"$published\", \"draft\": false}]" || fail "an error although $published is published"
  [ ! -e "$work/posted" ] || fail "Layers started although $published is published"
done
if run "[$old, {\"tag_name\": \"layers-2020-02\", \"draft\": true}]"; then fail "no error although a draft waits"; fi
grep -q 'Draft release layers-2020-02 waits for finalize' "$work/out.txt" && [ ! -e "$work/posted" ] || fail "wrong handling of a waiting draft"
echo "All checks of the monthly draft passed"
