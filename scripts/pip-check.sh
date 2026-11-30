#!/usr/bin/env bash
# Runs "pip check" on the venv of the layers (scripts/requirements.txt, installed with --no-deps) and fails on any conflict between
# the pins, except the caps of PyDrive2 on cryptography (<44) and pyOpenSSL (<=24.2.1). pyhgtmap imports PyDrive2 (only its Google
# Drive source uses it, which the layers do not), and the newest PyDrive2 still has these caps; meeting them would keep cryptography
# and pyOpenSSL on old releases, so the pins stay current and these two lines are tolerated.
# Usage: pip-check.sh path/to/pip
set -euo pipefail
pip=${1:?usage: pip-check.sh path/to/pip}
out=$("$pip" check 2>&1 || true)
problems=$(printf '%s\n' "$out" | grep -vE '^No broken requirements found\.$|^pydrive2 [0-9.]+ has requirement (cryptography<44|pyOpenSSL<=24\.2\.1,>=19\.1\.0), ' | grep -v '^$' || true)
tolerated=$(printf '%s\n' "$out" | grep -cE '^pydrive2 [0-9.]+ has requirement (cryptography<44|pyOpenSSL<=24\.2\.1,>=19\.1\.0), ' || true)
if [ -n "$problems" ]; then
  echo "::error::pip check found conflicts between the pins of scripts/requirements.txt:"
  printf '%s\n' "$problems"
  exit 1
fi
echo "pip check: no conflicts (${tolerated} tolerated cap(s) of PyDrive2 on cryptography/pyOpenSSL)"
