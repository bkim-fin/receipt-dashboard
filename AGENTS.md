# Repository boundaries

- Keep receipt images, statements, original invoices, credentials and review data out of Git.
- Preserve original inputs and explicit manual edits, Decision and Uploaded state.
- Work locally; do not send mail, publish the app, submit Dext or enable legacy watchers without authorization.
- Generate new invoices only on explicit dashboard save after final Dext confirmation and duplicate checks.
- Run preservation, matching, collection and invoice regression tests for relevant changes.
- This repository is a code snapshot; runtime data and user-specific configuration are managed separately.

## GitHub synchronization

- After changes to this receipt app, validate and sync the app code, tests and setup documentation to its authorized GitHub repository.
- This authorization applies only to this receipt app; do not change other repositories or their visibility.
- Never publish receipts, card statements, raw email, databases, invoices, review decisions, PKM data, credentials, private paths or personal account settings.
- Export a code-only snapshot, review the staged diff and privacy checks, then push and verify the remote commit. Do not copy the entire runtime folder.
- Keep personal settings in ignored local configuration; preserve the public snapshot's environment-based account and path configuration.
- Canonical code destination: https://github.com/bkim-fin/receipt-dashboard (public). Keep bkim-fin/receipt-calendar-matcher private as the historical archive.
