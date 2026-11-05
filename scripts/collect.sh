#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${RECEIPT_MATCHER_HOME:-$HOME/.receipt-calendar-matcher}/venv"
cd "$ROOT_DIR"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$ROOT_DIR/src" "$VENV_DIR/bin/python" -m receipt_calendar_matcher.collect --config "$ROOT_DIR/config.yaml" "$@"
