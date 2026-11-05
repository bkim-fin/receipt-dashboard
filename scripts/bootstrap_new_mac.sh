#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUSINESS_RECEIPTS_DIR="$(cd "$ROOT_DIR/.." && pwd)"
CONFIG_FILE="$ROOT_DIR/config.yaml"
LOCAL_HOME="${RECEIPT_MATCHER_HOME:-$HOME/.receipt-calendar-matcher}"
VENV_DIR="$LOCAL_HOME/venv"

echo "Project: $ROOT_DIR"
echo "Business_Receipts: $BUSINESS_RECEIPTS_DIR"
echo "Local runtime: $LOCAL_HOME"

mkdir -p "$BUSINESS_RECEIPTS_DIR/Receipt_Drop"
mkdir -p "$BUSINESS_RECEIPTS_DIR/Processed"
mkdir -p "$BUSINESS_RECEIPTS_DIR/Need_Review"
mkdir -p "$ROOT_DIR/.state"
mkdir -p "$ROOT_DIR/credentials"
mkdir -p "$LOCAL_HOME"

if [[ ! -f "$CONFIG_FILE" ]]; then cp "$ROOT_DIR/config.example.yaml" "$CONFIG_FILE"; fi

python3 - "$CONFIG_FILE" "$BUSINESS_RECEIPTS_DIR" <<'PY'
from pathlib import Path
import sys

config = Path(sys.argv[1])
business = Path(sys.argv[2])
drop = business / "Receipt_Drop"

lines = config.read_text(encoding="utf-8").splitlines()
updated = []
for line in lines:
    if line.startswith("receipt_drop_folder:"):
        updated.append(f'receipt_drop_folder: "{drop}"')
    elif line.startswith("archive_root_folder:"):
        updated.append(f'archive_root_folder: "{business}"')
    else:
        updated.append(line)
config.write_text("\n".join(updated) + "\n", encoding="utf-8")
print(f"Updated {config}")
PY

python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install -r "$ROOT_DIR/requirements-dev.txt" setuptools
"$VENV_DIR/bin/pip" install --no-build-isolation -e "$ROOT_DIR"

chmod +x "$ROOT_DIR/scripts/build_helpers.sh"
"$ROOT_DIR/scripts/build_helpers.sh"

"$VENV_DIR/bin/python" -m pytest "$ROOT_DIR/tests"
"$VENV_DIR/bin/receipt-calendar-matcher" --config "$CONFIG_FILE" --help >/dev/null

cat <<EOF

Migration bootstrap complete.

Next:
  cd "$ROOT_DIR"
  source "$VENV_DIR/bin/activate"
  receipt-calendar-matcher run-local

EOF
