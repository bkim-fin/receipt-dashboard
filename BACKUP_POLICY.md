# Collection database backups

Automatic scans may run every minute. A successful scan is not, by itself, a reason to make another full backup.

`Collection.backup()` now computes a consistent fingerprint of persistent business data: source assets, source/month links, card transactions, email ingestion state and dashboard confirmation records. Routine scan logs, `origins.last_seen`, and channel check timestamps/details do not trigger backups. Channel status changes do. Recovery snapshots still contain the full database, including telemetry as of the backup.

Backups are written under `data/backups/managed/` in a fixed ring of **14 slots**. A changed fingerprint creates the next snapshot; unchanged data returns the already verified snapshot. Concurrent callers share a file lock. A new SQLite snapshot must pass an integrity check before atomic publication. `state.json` identifies the latest slot, generation, fingerprint and SHA-256 checksum. A missing or corrupt current snapshot is repaired on the next backup call. An invalid manifest fails closed. Incomplete files from the current invocation are removed on failure.

The 14 slots represent the latest 14 meaningful database revisions, not necessarily 14 calendar days. At a database size of 6.4 MB they occupy about 90 MB, plus one temporary snapshot during writing. Their size grows with the actual database. These copies do not replace separate receipt originals, review ledgers or final Dext workbooks.

Legacy timestamped backups are deliberately untouched by the application. Existing excess copies require a reviewed cleanup plan and user authorization. Retain verified recovery points before moving selected redundant copies to Trash; do not empty Trash automatically. Google Drive quota recovery must be verified separately from a successful local move or sync request.

Tests cover unchanged repeated collection, the 14-file bound, legacy-file preservation, corrupt backup recovery, explicit confirmation changes and concurrent callers.
