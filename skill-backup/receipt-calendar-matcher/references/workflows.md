# Receipt Calendar Matcher Workflows

## Run Local Processing

1. Locate the project.
2. Run:

```bash
bash scripts/run_local.sh
```

3. If macOS Vision or Calendar access fails in sandbox, rerun with escalated local permissions.
4. Summarize:
   - total rows
   - status counts
   - issue counts
   - matched event title counts
   - suspicious excluded events remaining
5. Ensure Finder-visible outputs are current:

```bash
cp .state/local_results.csv ../receipt_test_results.csv
```

If needed, regenerate `receipt_test_summary.md` and `receipt_event_filter_comparison.csv` from current and no-filter CSVs.

## Update Exclusion Rules

Edit `config.yaml` under `matching`.

Use `excluded_event_keywords` for safe phrases:

```yaml
- "weekly call"
- "whitelabel call"
- "webinar"
```

Use `excluded_event_exact_titles` for short ambiguous titles:

```yaml
- "PO"
```

After changes:

```bash
$HOME/.receipt-calendar-matcher/venv/bin/python -m pytest tests
bash scripts/run_local.sh
```

Check that excluded/suspicious event matches remaining is zero.

## Improve Parsing

Core files:

```text
src/receipt_calendar_matcher/parser.py
src/receipt_calendar_matcher/matching.py
src/receipt_calendar_matcher/pipeline.py
tests/
```

Add or update focused tests before changing parsing logic. Keep OCR local-only.

Useful checks:

```bash
$HOME/.receipt-calendar-matcher/venv/bin/python -m pytest tests
$HOME/.receipt-calendar-matcher/venv/bin/python -m compileall src tests
```

## Migration

For a new Mac, use project docs:

```text
MIGRATION.md
scripts/bootstrap_new_mac.sh
scripts/run_local.sh
```

Expected bootstrap:

```bash
cd "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
bash scripts/bootstrap_new_mac.sh
bash scripts/run_local.sh
```

The bootstrap script creates runtime at:

```text
$HOME/.receipt-calendar-matcher/venv
```

Do not rely on a `.venv` inside Google Drive.

## Known Caveats

- Google Drive may expose decomposed Korean path forms. Prefer quoting paths and using discovered project paths.
- Codex sandbox may block macOS Vision; rerun OCR/processing with escalated local permissions when needed.
- Google Sheets integration requires `credentials/google_oauth_client.json`; local review does not.
