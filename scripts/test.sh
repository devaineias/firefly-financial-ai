#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "$0")/.."
python3 -m unittest discover -s scripts -p 'test_*.py' -v
(cd analytics-mcp && python3 -m unittest discover -v)
(cd receipt-sorter && python3 -m unittest discover -v)
if command -v kotlinc >/dev/null && command -v java >/dev/null; then
  bash mobile/test-quality.sh
else
  echo 'Skipping native Kotlin tests: install kotlinc and Java to run them.'
fi
