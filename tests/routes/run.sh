#!/usr/bin/env bash
# Pull request check of the route tags without a download: scripts/addfmreltags.pl on routes.osm (one route relation per way, osmosis is
# a stub) writes the expected fmrel* tags, each of them is in mapping/tourist.xml, and scripts/gen-tourist-mapping.py gives that file.
set -euo pipefail
T=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$T/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
cp "$T/routes.osm" "$work/routes.osm"
PATH="$T/stub:$PATH" perl "$R/scripts/addfmreltags.pl" "$work/routes.osm" "$work" | tee "$work/out.txt"
python3 -I - "$work/routes.osm-fmrel.osm" "$R/mapping/tourist.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET
ways = {w.get('id'): sorted(t.get('k') for t in w.iter('tag') if t.get('k').startswith('fmrel')) for w in ET.parse(sys.argv[1]).getroot().iter('way')}
# brown, orange and purple only for bicycle and mtb; another colour, and these three for the other route types, are default.
expected = {'1': ['fmrelbicyclebrown'], '2': ['fmrelbicycleorange'], '3': ['fmrelmtbpurple'], '4': ['fmrelmtbdefault'],
            '5': ['fmrelhikingdefault', 'fmrelhikingunknowndefault'], '6': ['fmrelhorsedefault'], '7': ['fmrelskidefault'],
            '8': ['fmrelbicyclered']}
if ways != expected:
    sys.exit('FAIL: route tags %s, expected %s' % (ways, expected))
mapped = {t.get('key') for t in ET.parse(sys.argv[2]).getroot().iter('{http://mapsforge.org/tag-mapping}osm-tag')}
missing = {k for keys in ways.values() for k in keys} - mapped
if missing:
    sys.exit('FAIL: not in mapping/tourist.xml: %s' % sorted(missing))
PY
grep -q '^Route relations: fmrelbicyclebrown 1, fmrelbicycleorange 1, ' "$work/out.txt" || fail "no count of the route relations"
python3 "$R/scripts/gen-tourist-mapping.py" "$work/tourist.xml"
cmp "$work/tourist.xml" "$R/mapping/tourist.xml" || fail "mapping/tourist.xml is not the output of scripts/gen-tourist-mapping.py"
echo "All route tag checks passed"
