# Aside · Dext correction learning

The dashboard reads local Aside artifacts every 60 seconds while its backend is running. It does not log into Dext, scrape its internal storage, or submit anything. Closing the native window leaves the backend running; after a Mac restart, open the app to start it again.

Configure `pkm/dext/aside-config.json` locally with `{"sessions_root":"/absolute/path/to/Aside/sessions"}`. This ignored file must never be published. Only each session's `tmp/*claim*list*.json`, `tmp/*claim*details*.json`, and `tmp/dext-corrections*.json` are considered, plus `inbox/aside/dext-corrections*.json`. Generated PKM files are not inputs. Supported dated detail/list snapshots are parsed deterministically. Unsupported or incomplete exports remain visible as issues. No values are extracted by an LLM.

## Exact change export from Aside

For complete before/after/reason coverage, Aside must save one structured export after successfully verifying a Dext edit. A saved screen snapshot alone cannot establish who changed a field or why. Have the Aside task follow this instruction:

> Dext를 수정하기 전에 항목 ID, 청구 ID, 원래 값을 기록한다. 수정 후 실제 저장된 값을 다시 확인한다. 확인된 변경만 아래 receipt-dext-corrections/v1 형식으로 text/inbox/aside/dext-corrections-고유이름.json에 저장한다. 이유는 사용자가 밝힌 이유 또는 실제 작업 근거를 그대로 기록하며, 없으면 null로 둔다. actor는 실제 작업 주체를 기록한다. 실패하거나 아직 저장을 확인하지 못한 변경은 성공 사건으로 내보내지 않는다. 규칙 확정은 영수증 대시보드에서 사용자가 수행한다.

```json
{
  "schema": "receipt-dext-corrections/v1",
  "events": [{
    "event_id": "unique-operation-id",
    "claim_id": "stable-claim-id",
    "item_id": "stable-item-id",
    "at": "2026-11-20T09:00:00+09:00",
    "field": "Description",
    "before": "old description",
    "after": "confirmed description",
    "reason": "user-supplied explanation or null",
    "actor": "aside",
    "merchant": "Exact supplier name",
    "currency": "KRW"
  }]
}
```

Supported fields: Date (ISO date), Category, Class, Description, Net, Tax, Total (decimal, original currency), Currency, Decision (Claim/Personal/Duplicate/Hold/Undecided), Document reference, Note. `null` means unknown; an empty string is an explicit blank where valid. Deletion or absence from a list is never an exclusion decision. Currency conversion values are not learned as original amounts. A change not exported or saved by Aside cannot be automatically captured; the dashboard does not claim live Dext coverage.

## Durable records and rules

- `data/dext_learning.sqlite3`: append-only source, observation, change, user explanation, rule, suspension, and application records. Immutable tables reject updates/deletes. Parser attempt state is replaceable diagnostic data.
- `pkm/dext/sources/<sha256>.json`: exact source bytes preserved before importing. Source hashes and observed item IDs link each difference to evidence. Re-exported equivalent structured edits are deduplicated.
- `pkm/dext/learning.json`: recoverable projection included in the existing Obsidian sync. Canonical updates use Kernel capture/ingest hashes and preserve user edits.
- Corrections, proposals, and confirmed rules are separate. An imported `confirmed` claim never activates a rule. Only the authenticated local dashboard confirmation endpoint can do so.
- Rules match an exact merchant and original currency, start next month or later, and affect only derived settlement drafts/CSV. Existing workbook fields, explicit blanks, manual edits, judgment and upload status always win. Conflicting rules hold their value for review; no order-dependent winner. All rule outcomes are recorded. Rules can be suspended without deleting history.
- Rule output is displayed for review, never auto-submitted to Dext. Category and Class remain separate. Net/Tax/Total are separate fields; a rule does not invent tax rates or exchange rates.

The recent-events panel shows up to 100 rows; the local DB and immutable raw sources keep the full history. A screen whitespace difference or previously unknown value is marked observation-only, not proof of a user correction.
