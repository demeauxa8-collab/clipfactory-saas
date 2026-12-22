#!/bin/bash
# Daily statistics snapshot of the private research base (videos and channels).
# Not scheduled by default: see apps/worker/app/refmine/README.md to enable it.
set -euo pipefail

repo="$(cd "$(dirname "$0")/../../.." && pwd)"
home="${REFMINE_HOME:-$HOME/clipfactory-research}"
python="${REFMINE_PYTHON:-}"
if [ -z "$python" ]; then
  for candidate in "$repo/.venv/bin/python" "$repo/apps/worker/.venv/bin/python"; do
    if [ -x "$candidate" ]; then python="$candidate"; break; fi
  done
fi
if [ -z "$python" ]; then
  echo "No Python environment found; set REFMINE_PYTHON" >&2
  exit 1
fi
cd "$repo"
PYTHONPATH=apps/worker exec "$python" apps/worker/scripts/refmine.py snapshot \
  --db "$home/refmine.sqlite" --env-file "$home/.env" \
  --unit-budget "${REFMINE_UNIT_BUDGET:-3000}"
