#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${RECEIPT_MATCHER_HOME:-$HOME/.receipt-calendar-matcher}/venv"

if [[ ! -x "$VENV_DIR/bin/receipt-calendar-matcher" ]]; then
  echo "Runtime not found. Run this first:"
  echo "  bash \"$ROOT_DIR/scripts/bootstrap_new_mac.sh\""
  exit 1
fi

cd "$ROOT_DIR"
PYTHONPATH="$ROOT_DIR/src" "$VENV_DIR/bin/python" -m receipt_calendar_matcher.cli --config "$ROOT_DIR/config.yaml" run-local "$@"
