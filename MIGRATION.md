# Migration Guide

Use this guide to restore the legacy CLI workflow on another Mac.

## Prerequisites

Set up the following on the new Mac.

- Google Drive for desktop
- Google Drive sync for the receipt account (shown here as `receipts@example.com`)
- Google Calendar synced to Apple Calendar
- Xcode Command Line Tools
- Python 3

If Xcode Command Line Tools are missing, run this command in Terminal.

```bash
xcode-select --install
```

## 1. Check Google Drive sync

In Finder, open My Drive (내 드라이브) and look for the following folder.

```text
Google Drive > 내 드라이브 > Business_Receipts
```

It should contain these folders and files.

```text
Receipt_Drop/
receipt-calendar-matcher/
receipt_test_results.csv
receipt_test_summary.md
receipt_event_filter_comparison.csv
```

## 2. Open the project folder

In Terminal, change to the `receipt-calendar-matcher` folder.

For a Drive folder mounted at the Korean-language path, run:

```bash
cd "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
```

If your mount path differs, type `cd ` in Terminal and drag the project folder from Finder into the window.

## 3. Set up the new Mac

Run the bootstrap script.

```bash
bash scripts/bootstrap_new_mac.sh
```

The script performs the following steps.

- Updates `config.yaml` with the Google Drive path on this Mac
- Creates a new local runtime at `$HOME/.receipt-calendar-matcher/venv`
- Installs Python dependencies
- Installs the local package
- Builds the macOS Vision OCR helper
- Builds the Apple Calendar helper
- Runs the tests

## 4. Test locally

```bash
source "$HOME/.receipt-calendar-matcher/venv/bin/activate"
receipt-calendar-matcher run-local
```

To run without activating the environment:

```bash
bash scripts/run_local.sh
```

The CLI writes its results here:

```text
Business_Receipts/receipt-calendar-matcher/.state/local_results.csv
```

To create a copy for sharing, run:

```bash
cp .state/local_results.csv ../receipt_test_results.csv
```

## 5. Grant permissions

On first use, macOS may request access to the following resources.

- Calendar
- Google Drive files

Without these permissions, calendar matching or OCR may fail.

## 6. Connect Google Sheets (optional)

Use `run-local` to test the workflow without Google Sheets.

To enable the Google Sheets integration, provide the OAuth client file at:

```text
credentials/google_oauth_client.json
```

Then initialize the sheet and run one processing pass.

```bash
receipt-calendar-matcher init-sheet
receipt-calendar-matcher run-once
```

## Calendar matching rules

Exclude these events from receipt matching:

- Personal appointments
- Exercise and music practice
- Period tracking entries marked `PO`
- virtual call
- Online calls such as weekly, white-label, broker, leverage and webinar calls

Keep these events as matching candidates:

- In-person appointments
- Discussions and meetings
- Lunch and coffee chats
- Meetings with editors, journalists and partners
