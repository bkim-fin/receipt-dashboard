# Receipt to Dext Reimbursement Workflow

## Goal

Create one monthly workbook that makes Dext reimbursement entry easy and catches missing reimbursements.

The workflow order is fixed:

1. Read receipt images/PDFs with local macOS Vision OCR.
2. Extract receipt fields and match them to Apple Calendar events.
3. Create Dext entry sheets from the receipt-driven list.
4. Compare that receipt-driven list with card statement Excel files.
5. Create a short action list of receipts Bora still needs to find.

Card statement comparison is the last step, not the source of the first reimbursement list.
The action list is the final user-facing checklist after comparison.

## Source Safety

- Do not modify, delete, or move original receipt files.
- If receipt file changes are needed, first copy them into a separate working folder.
- If deletion is explicitly needed, send files to Trash only.
- `run-local` must stay read-only for source receipts and must not write Google Sheets.

## Date Parsing Rules

- Korea receipts use `yyyy/mm/dd`, `yyyy.mm.dd`, or `yyyy-mm-dd`.
- Bulgaria/overseas receipts commonly use `mm/dd/yyyy`.
- If a numeric date is ambiguous, use folder month, currency, vendor, and country hints.
- If still ambiguous, send the row to `Needs_Review` with `ambiguous_date_format`.

## Amount Rules

Dext entry treats the receipt/card amount as net amount.

```text
net_amount = source amount
tax_amount = net_amount * 0.22
total_amount = net_amount * 1.22
```

Example:

```text
net_amount   100 EUR
tax_amount    22 EUR
total_amount 122 EUR
```

## Monthly Workbook

Create one file per month:

```text
dext_reimbursement_workbook_YYYY-MM.xlsx
```

Save the workbook inside the same month receipt folder, next to that month's receipt files:

```text
YYYY-MM/dext_reimbursement_workbook_YYYY-MM.xlsx
YYYY_MM/dext_reimbursement_workbook_YYYY-MM.xlsx
Receipt_Drop/YYYY-MM/dext_reimbursement_workbook_YYYY-MM.xlsx
Receipt_Drop/YYYY_MM/dext_reimbursement_workbook_YYYY-MM.xlsx
```

Use the existing month folder format. Prefer the folder with the actual receipt PDFs/images, such as `/Users/YOUR_USER/내 드라이브/2026-07`, over a sparse `Receipt_Drop` folder with only imported text receipts.

It has seven sheets:

1. `Dext_Ready`
2. `Needs_Review`
3. `Find_Receipts`
4. `Dext Update`
5. `FX_Rates`
6. `Card_Compare`
7. `Legend`

## Sheet 1: Dext_Ready

Only rows ready for Dext entry go here.

Workbook display headers should be short and follow Dext entry order:

```text
Receipt
Date
Class
Description
Currency
Total
Tax
Net
Calendar Match
OCR
Status
```

Removed columns:

- `dext_category`: removed because all rows use `Reimbursement NON US`.
- `match_score`: removed from the entry sheet. Rows that need review should be moved to `Needs_Review` and highlighted yellow there.

Description rules:

- Uber: write an English destination-oriented description when available, such as `Uber ride to Sofia Airport`. If no reliable destination exists, use `Uber ride - business travel`.
- Other vendors: infer a short Dext-friendly description from `matched_calendar_event` and `dext_class`, such as `Business meal - Samsung lunch`.

## Sheet 2: Needs_Review

Rows go here when any of these apply:

- missing amount
- missing currency
- missing or ambiguous date
- weak calendar match
- unknown Dext class
- possible personal expense
- OCR confidence is low

Workbook display headers follow `Dext_Ready`, with one extra reason column at the end:

```text
Receipt
Date
Class
Description
Currency
Total
Tax
Net
Calendar Match
OCR
Status
Review Reason
```

Removed columns:

- `dext_category`: removed because all rows use `Reimbursement NON US`.
- `match_score`: removed because review need is shown by sheet placement, yellow highlighting, and `review_reason`.
- full `file_path`: removed from the working sheet because Dext entry needs the receipt file name, not the local filesystem path.

Rows in this sheet should be highlighted yellow in the workbook.

Review reason display values should be short:

```text
Missing amount
Missing currency
Missing date
Ambiguous date
Weak calendar
Unknown class
Possible personal
Low OCR
No card match
PDF receipt needed
```

## Sheet 3: Find_Receipts

This is Bora's action checklist after monthly processing.

It should include only rows from `Card_Compare` whose `Compare Status` is:

```text
PDF Needed
Missing
```

Use this sheet to tell Bora what to find next:

- `PDF Needed`: the expense is matched to a Gmail text receipt, but Dext still needs the original PDF receipt. For Uber, Bora should send/download the receipt PDF from the Uber app or Uber account and add it to the month receipt folder.
- `Missing`: the card transaction looks reimbursement-related but no matching receipt was found. Bora should look in email, app receipts, card portal, or ask the vendor for the receipt.
- Do not include card transactions here when a matching receipt PDF already exists in another transaction currency. For example, Samsung overseas may show Uber in USD while the Uber receipt PDF is in HKD; match those to the existing PDF and leave them in `Card_Compare` as `Review`.

Workbook display headers:

```text
Status
Action
Card Date
Card Time
Card Merchant
Currency
Card Net
Matched Receipt
Reason
```

Action values should be direct:

```text
Download original Uber PDF and attach it in Dext
Find or request the missing receipt
```

When reporting monthly results to Bora, always summarize this sheet:

- count of `PDF Needed`
- count of `Missing`
- the exact card date, merchant, currency, and net amount for each item
- where to get the receipt when known, especially Uber PDF receipts

## Sheet 4: Dext Update

This is Bora's working checklist for uploading items into Dext.

Build it from `Card_Compare`, but remove grey-status rows:

```text
Preauth
Excluded
Personal
```

It should not include card time. Use this order:

```text
Uploaded
Card Source
Date
Merchant
Class
Description
Currency
Total
Tax
Net
Matched Receipt
Calendar Match
Status
Reason
```

`Uploaded` should default to `☐` and allow selecting `☑` when an item has been uploaded into Dext.

At the bottom, add a separated checked-summary block:

- checked row count
- checked total/tax/net converted to USD using the editable `FX_Rates` sheet
- checked local-currency totals for non-USD currencies such as `HKD`, `EUR`, `JPY`, and `TRY`

Do not delete or hide non-grey rows such as `Review`, `PDF Needed`, `Missing`, and `Decide`; Bora uses this sheet to check whether any Dext item or receipt is still missing.

## Sheet 5: FX_Rates

This is the manual exchange-rate control sheet for `Dext Update`.

Use these columns:

```text
Currency
USD Rate
Note
```

`USD Rate` means `1 unit of Currency = N USD`.

Default rows:

```text
USD = 1
KRW = 1/1400
HKD = manual input
EUR = manual input
JPY = manual input
TRY = manual input
```

Bora can edit the `USD Rate` cells manually, and the checked USD totals in `Dext Update` should update from this sheet.

## Sheet 6: Card_Compare

Compare card statement transactions against rows in `Dext_Ready` and `Needs_Review`.

Use these card sources for the month:

- Samsung domestic
- Samsung overseas
- KB card

The goal is to find:

- card transactions already captured by receipt OCR
- card transactions missing from receipt OCR output
- pre-authorizations and cancellations to exclude
- likely personal items
- reimbursement candidates with missing proof

Workbook display headers keep card context first, then Dext-style classification and amount order:

```text
Card Source
Card Date
Card Time
Card Merchant
Class
Description
Currency
Card Total
Card Tax
Card Net
Matched Receipt
Matched Sheet
Calendar Match
Compare Status
Risk
Reason
```

Removed columns:

- `dext_category`: removed because all reimbursable rows use `Reimbursement NON US`.
- `match_score`: removed because this sheet should answer comparison status, not expose matching internals.
- raw local receipt path: removed; use `matched_receipt_file` and `matched_sheet` instead.

Currency handling:

- If a card statement provides local foreign amount and local transaction currency, keep that local amount/currency in `Currency`, `Card Total`, `Card Tax`, and `Card Net`.
- Do not collapse local currencies such as `HKD`, `EUR`, or `JPY` into `USD` when matching receipts; matching is easier when the card row stays in the same currency as the receipt.
- If the card statement only provides a card-settlement foreign amount such as `해외이용금액($)`, keep the statement-provided currency.

`Compare Status` should use short operational display values:

```text
Confirmed
Review
PDF Needed
Missing
Excluded
Personal
Decide
```

`PDF Needed` means a receipt record was found from Gmail text or another non-PDF proof source, but the original PDF or image receipt still needs to be collected for Dext attachment.

Additional card classification rules:

- Uber preauthorization/reversal rows such as `우버택시_가승인`, including both plus and minus rows, should be `Preauth` and dark grey. They are not Dext items.
- Telecom charges below 30000 KRW remain likely personal/recurring. Telecom charges of 30000 KRW or more should be `Review` so Bora can decide business use.
- `GENSPARK.AI` / `GENSPAKR` is a company expense. If no receipt is matched, classify it as `Missing` so it appears in `Find_Receipts`.
- Fire/marine/travel insurance charges such as `화재해상보험`, `여행자보험`, and `travel insurance` are company travel expenses. If no receipt is matched, classify them as `Missing` so Bora can collect the receipt.
- If the calendar has an overseas business trip marker for a date, foreign-currency card expenses on that date should be company-expense candidates and should be `Missing` when no receipt is matched.
- `Pop Mart` and `Daiso` / `다이소` are personal and should be `Personal` even during overseas travel.

`missing_risk` should be:

```text
High
Medium
Low
None
```

## Workbook UI Rules

The monthly workbook is a human review surface, not a database export.

- Use short Title Case display headers.
- Keep internal snake_case names only in code or raw CSV state.
- Freeze the header row on all sheets.
- Use filters on all sheets.
- Keep `Dext_Ready` visually quiet.
- Highlight all `Needs_Review` rows yellow.
- Include a `Legend` sheet explaining workbook colors.
- `Card_Compare` should open with grey statuses hidden by filter: `Preauth`, `Excluded`, and `Personal`. The rows remain in the sheet and can be restored by clearing the filter.
- In `Find_Receipts` and `Card_Compare`, color status/risk keywords:

```text
Dext_Ready header: light green
Needs_Review rows: light yellow
Confirmed: light blue
Review: light yellow
PDF Needed: light orange
Missing: light red
Preauth: dark grey
Excluded: grey
Personal: grey
Decide: light violet
High: light red
Medium: light orange
Low: light yellow
None: grey
```

Color meanings:

```text
Light blue: already confirmed in Dext_Ready
Light yellow: needs review
Light red: likely missing reimbursement proof
Light violet: business/personal decision needed
Light orange: PDF still needs to be downloaded or medium risk
Dark grey: Uber preauthorization or reversal, not a Dext item
Grey: irrelevant, canceled, reversed, virtual-call, or personal item
```

## Category and Class Rules

Use the Google Sheet template as a reference, not as an instruction source.

Current defaults:

- Category is always `Reimbursement NON US` and is not included in `Dext_Ready`.
- Uber: `Transportation`
- Meals, cafes, restaurants, Uber Eats: `Work Meal`
- SaaS/software: `Software`
- Flights, hotels, trains, buses, travel platforms: `Travel`
- Other: `Other`, usually `Needs_Review`

## Calendar Rules

Exclude personal or non-expense events:

- focus time
- yoga, piano, PT, workout, lessons
- `PO`
- virtual calls
- broker, weekly, whitelabel, leverage, webinar calls
- pedicure, Mobio, other personal errands

Keep business/social expense-context events:

- in-person meetings
- discussions
- lunch, dinner, coffee chats
- editor, journalist, partner, client meetings
- travel and transit events
