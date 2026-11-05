---
name: receipt-calendar-matcher
description: Manage Bora's local-first Receipt Calendar Matcher project for receipt OCR, Apple Calendar matching, Google Drive Receipt_Drop processing, review CSV generation, rule updates, and migration/bootstrap on another Mac. Use when the user asks to process receipts, rerun Receipt_Drop, inspect receipt matching results, update excluded calendar rules, improve receipt parsing, migrate/setup the project on another computer, or work on the receipt-calendar-matcher codebase.
---

# Receipt Calendar Matcher

Use this skill for Bora's local Mac receipt-processing project.

## Project Location

Find the project in one of these locations, preferring the first existing path:

```bash
$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher
$HOME/Library/CloudStorage/GoogleDrive-receipts@example.com/내 드라이브/Business_Receipts/receipt-calendar-matcher
$HOME/Google Drive/내 드라이브/Business_Receipts/receipt-calendar-matcher
```

If none exists, search narrowly:

```bash
find "$HOME" -path '*Business_Receipts/receipt-calendar-matcher' -type d 2>/dev/null
```

## Core Commands

Use the bundled helper first:

```bash
bash <skill>/scripts/run_project_command.sh run-local
```

Inside the project, the direct equivalent is:

```bash
bash scripts/run_local.sh
```

Bootstrap a new Mac:

```bash
bash scripts/bootstrap_new_mac.sh
```

Run tests:

```bash
$HOME/.receipt-calendar-matcher/venv/bin/python -m pytest tests
```

## Operating Rules

- Keep the project in Google Drive `Business_Receipts/receipt-calendar-matcher`.
- Keep Python runtime outside Google Drive at `$HOME/.receipt-calendar-matcher/venv`.
- Use `run-local` for review/test runs; it must not move source receipts or write Google Sheets.
- Only use `run-once` or `watch` when the user explicitly wants live processing.
- Do not use OpenAI, Claude, or any external LLM for receipt extraction.
- OCR is local macOS Vision through Swift helper binaries in `build/`.
- Calendar data is local Apple Calendar through EventKit.

## Result Files

The project writes internal output to:

```text
.state/local_results.csv
```

Finder-visible review files live one folder up in `Business_Receipts`:

```text
receipt_test_results.csv
receipt_test_summary.md
receipt_event_filter_comparison.csv
```

When the user says they cannot check results, copy or regenerate these Finder-visible files.

## Calendar Matching Rules

Preserve these rules unless the user changes them:

- Exclude personal events, exercise/music lessons, `PO` period entries, virtual calls, weekly/whitelabel/broker/leverage/webinar calls.
- Keep people-meeting events because food/coffee/transport costs can occur.
- Keep discussions, lunch, coffee chats, editor/journalist/partner meetings, and named-person meetings.
- Treat exact title `PO` specially; do not exclude broader words containing `po`.

For detailed procedures, read `references/workflows.md`.

For the current monthly Dext reimbursement workbook format, also read:

```text
$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher/WORKFLOW.md
```
