# Receipt Dashboard

A local macOS app for collecting receipts, reconciling card statements and preparing invoices. It preserves source records, manual corrections, review decisions and upload status. The public repository contains the implementation and tests. Operational records stay in your workspace.

## Open the Mac app

Install the dashboard as a standalone window with a Dock icon. It uses your existing data and review history.

```bash
python3 macos/build.py --install
```

Double-click `~/Applications/Receipt Dashboard.app`. The app starts the local server if needed.
It connects to the workspace and Python environment on this Mac. Local processing continues after you quit the app.
See the [Mac app guide](macos/README.md) for updates and recovery.

## Features

- Track monthly intake, photo counts by day, processing progress and Dext review coverage.
- Group receipts by review status: draft complete, needs review or missing information.
- Correct receipt dates, rerun card reconciliation and record correction patterns in your local knowledge base.
- Use Apple Calendar and border-crossing dates to identify possible business trips.
- Preserve original Samsung Card emails and attachments, parse supported formats with fixed rules and import KB statements manually. SQLite tracks duplicates.
- Generate a Word invoice after registering the final Dext workbook and confirming the amount.
- Check billing periods in existing Word and PDF invoices to prevent duplicate invoices.
- Copy the highest-numbered `BKdddd` template in the latest `YYYY-MM` folder and save the invoice in the folder for its issue month.

Saving an invoice and confirming it was sent are separate steps. Use the dashboard button to save. Email delivery and Dext submission are manual.

## Install and run

You need macOS, Python 3.10 or later, and Xcode Command Line Tools for Swift. Clone the project into the `text` folder shown below so the app can locate existing invoices.

```text
<data root>/
  2026-06/                  # Original receipts and card statements for the month
  invoice/YYYY-MM/          # Existing Word and PDF invoices
  Business_Receipts/
    Receipt_Drop/
    text/                   # This repository
```

```bash
git clone https://github.com/bkim-fin/receipt-dashboard.git text
cd text
cp config.example.yaml config.yaml
# Set receipt_drop_folder and archive_root_folder in config.yaml to your local paths.
python3 -m venv "$HOME/.receipt-calendar-matcher/venv"
"$HOME/.receipt-calendar-matcher/venv/bin/pip" install -r requirements-dev.txt
bash scripts/build_helpers.sh
bash scripts/dashboard.sh
```

Open http://127.0.0.1:8769 on this Mac. Grant Calendar access when you enable calendar matching. Set `RECEIPT_MATCHER_HOME` to use a different runtime directory.

## Collection and optional integrations

```bash
bash scripts/collect.sh scan
# Use the dedicated receipt address for the connected Gmail account.
export RECEIPT_GMAIL_ACCOUNT='your-receipts-account@example.com'
bash scripts/collect.sh mail --gmail-id MESSAGE_ID --raw-file /path/to/original.eml
```

An authorized external scheduler or connector handles Gmail sign-in, mailbox searches and raw message downloads. Installation alone creates no scheduled jobs. The email parser extracts amounts without an LLM and flags unsupported or encrypted formats for review. Place KB files in `inbox/kb/`.

Obsidian is optional. Without `pkm/obsidian-config.json`, the app uses only its local knowledge base. Knowledge Kernel integration requires a separate installation of `bora_kernel` and local path configuration. Personal vaults and settings stay outside Git.

## Run the tests

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$HOME/.receipt-calendar-matcher/venv/bin/python" -m pytest tests -q
```

The Obsidian integration tests skip when the optional dependency is unavailable. If installed, set `RECEIPT_KERNEL_ROOT` to its location. Tests create fixtures in temporary folders. Real receipts and invoice templates stay outside the repository.

## Data handling

Git excludes `config.yaml`, `.env`, credentials, `data/`, `archive/`, `inbox/`, `results/`, `pkm/`, `work/`, and actual receipts, statements and invoices. Routine processing preserves original files and keeps `.review.json` alongside operational data. Removing a workbook row does not mark the corresponding receipt as excluded.

`MIGRATION.md`, `WORKFLOW.md`, `skill-backup/` and the launchd example describe the legacy CLI. Follow the dashboard setup above for the current app. Legacy watchers, Google Sheets writes and launchd require separate authorization.

The Create Invoice button saves a new file and asks Microsoft Word to open it. The invoice stays in draft during review and editing. If Word fails to launch, reopen the saved file without creating a duplicate or overwriting it.
