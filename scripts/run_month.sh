#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${RECEIPT_MATCHER_HOME:-$HOME/.receipt-calendar-matcher}/venv"
if [[ $# -lt 1 ]]; then
  echo 'Usage: bash scripts/run_month.sh YYYY-MM [--import-review /path/to/old.xlsx]'
  exit 2
fi
MONTH="$1"
shift
cd "$ROOT_DIR"
PYTHONPATH="$ROOT_DIR/src" "$VENV_DIR/bin/python" -m receipt_calendar_matcher.cli --config "$ROOT_DIR/config.yaml" workbook --month "$MONTH" "$@"
