#!/bin/zsh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$ROOT/src"
export PYTHONDONTWRITEBYTECODE=1
exec "${RECEIPT_MATCHER_HOME:-$HOME/.receipt-calendar-matcher}/venv/bin/python" -m receipt_calendar_matcher.dashboard --config "$ROOT/config.yaml" --background "$@"
