# Final settlement and accountant handoff

The native dashboard now ends with **Complete settlement and prepare the accountant handoff** (정산 완료 · 세무사 전달 폴더).

1. Register the final Dext `.xlsx` and confirmed amount using the existing Invoice section. This preserves the uploaded Excel bytes.
2. Record actual Invoice sending with its reference and date. This is a user attestation; the app does not send or inspect email. Existing invoice duplicate checks also read this confirmation.
3. Choose all receipt months covered by the settlement. The app inventories all saved receipt hashes in those months and displays original names, effective dates and existing decisions. Files without a verified transaction date use the observed collection month, explicitly labelled.
4. Connect each receipt to an actual Dext sheet/row, or choose **Archive without submitting** (미제출 보관) with a reason. Exact unique filename/hash matches are suggestions only. Review unlinked Excel rows: explicitly attest they are headers, totals or other rows needing no receipt, and record a reason. Missing expense evidence must be supplied before that attestation.
5. Create the accountant folder. Originals stay in place. Each copied receipt keeps identical bytes and a stable numbered filename, grouped by month. The uploaded Dext Excel is copied unchanged. A separate Excel maps original and alternate duplicate names to new names, relative file links, hashes and Dext row addresses; a second sheet documents all Dext rows and explicit exceptions.
6. Review the displayed renamed list and run file verification. The app checks the exact file inventory and SHA-256 of every receipt and both workbooks.
7. Preview cleanup targets, choose the scope, tick the explicit confirmation and press **Clean up** (정리). Only then does the app use macOS System Trash. Trash is never emptied.

Output under `tax_handoff/<settlement-month>/<unique-package-id>/`:

- `01_영수증원본/YYYY-MM/R0001_...jpg` (or PDF/HEIC/TXT): preserved source bytes with mapped names.
- `02_Dext최종제출목록.xlsx`: unchanged final uploaded Excel.
- `03_영수증파일대조표.xlsx`: original-to-renamed mapping and Dext row coverage.

Manifests and progress journals remain in ignored `data/settlements/`. Never publish handoff folders, invoices, sources or journals. Package creation is explicit, not a recurring backup operation. Failed/incomplete folders are labelled and cannot authorize cleanup.

Cleanup supports input originals only, or input originals plus redundant internal archive copies. Input targets must be recorded receipt origins under configured monthly receipt folders or Receipt_Drop; unrelated paths and symlinks are not eligible. Internal cleanup switches `assets.archive_path` to the verified tax copy first. Existing receipt IDs, reviews, explicit dates, judgments and upload flags remain unchanged. Later collection of identical content reuses that canonical tax copy rather than recreating an internal duplicate. Previously completed handoff packages are never cleanup targets.

Every cleanup performs a fresh all-file preflight and rejects changed inputs, stale manifests, changed final Excel, missing files and unresolved interrupted moves. Each move is journaled before and after Trash. A failure stops the remaining moves and preserves the tax copies; no permanent deletion or automatic guessing of successful interrupted moves occurs. Local Trash success does not itself prove Google Drive quota recovery.
