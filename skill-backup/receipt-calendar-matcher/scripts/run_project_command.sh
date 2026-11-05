#!/usr/bin/env bash
set -euo pipefail

COMMAND="${1:-run-local}"

candidate_paths=(
  "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
  "$HOME/Library/CloudStorage/GoogleDrive-receipts@example.com/내 드라이브/Business_Receipts/receipt-calendar-matcher"
  "$HOME/Google Drive/내 드라이브/Business_Receipts/receipt-calendar-matcher"
)

project_dir=""
for path in "${candidate_paths[@]}"; do
  if [[ -d "$path" ]]; then
    project_dir="$path"
    break
  fi
done

if [[ -z "$project_dir" ]]; then
  project_dir="$(find "$HOME" -path '*Business_Receipts/receipt-calendar-matcher' -type d 2>/dev/null | head -n 1 || true)"
fi

if [[ -z "$project_dir" ]]; then
  echo "receipt-calendar-matcher project not found" >&2
  exit 1
fi

cd "$project_dir"

case "$COMMAND" in
  bootstrap)
    exec bash scripts/bootstrap_new_mac.sh
    ;;
  run-local)
    exec bash scripts/run_local.sh
    ;;
  test)
    exec "$HOME/.receipt-calendar-matcher/venv/bin/python" -m pytest tests
    ;;
  path)
    echo "$project_dir"
    ;;
  *)
    echo "Unknown command: $COMMAND" >&2
    echo "Use one of: bootstrap, run-local, test, path" >&2
    exit 64
    ;;
esac
