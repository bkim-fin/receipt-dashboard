from __future__ import annotations

from pathlib import Path

from .card_compare import compare_cards_to_receipts, load_card_transactions, transaction_id
from .review_state import DECISIONS, review_session
from .dext import (
    CARD_COMPARE_DISPLAY_HEADERS,
    CARD_COMPARE_LEGEND_HEADERS,
    CARD_COMPARE_LEGEND_ROWS,
    DEXT_UPDATE_DISPLAY_HEADERS,
    DEXT_READY_DISPLAY_HEADERS,
    FX_RATES_DISPLAY_HEADERS,
    FIND_RECEIPT_ACTIONS,
    FIND_RECEIPTS_DISPLAY_HEADERS,
    NEEDS_REVIEW_DISPLAY_HEADERS,
    WORKBOOK_COLOR_RULES,
    description_for,
    dext_class_for,
    dext_status_for,
    display_review_reason,
)
from .models import ProcessedReceipt
from .sheets import review_reason_for
from .xlsx_writer import Formula, SheetSpec, write_workbook


GREY_COMPARE_STATUSES = {"Preauth", "Excluded", "Personal"}
DEXT_UPLOAD_UNCHECKED = "☐"
DEXT_UPLOAD_CHECKED = "☑"
FX_RATE_ROWS = [
    ["USD", 1.0, "Base currency"],
    ["KRW", Formula("1/1400"), "Edit this rate when converting KRW to USD"],
    ["HKD", "", "Enter 1 HKD in USD"],
    ["EUR", "", "Enter 1 EUR in USD"],
    ["JPY", "", "Enter 1 JPY in USD"],
    ["TRY", "", "Enter 1 TRY in USD"],
]


def write_monthly_workbook(
    path: Path,
    receipts: list[ProcessedReceipt],
    card_folder: Path | None,
    month: str,
    tax_rate: float,
    business_travel_dates: set[str] | None = None,
    import_review: Path | None = None,
    card_transactions: list | None = None,
    collection_warning: str | None = None,
) -> None:
    if path.suffix.lower() != ".xlsx":
        raise ValueError("Output must be an .xlsx workbook")
    if any(path.resolve() == receipt.file_path.resolve() for receipt in receipts):
        raise ValueError("Cannot overwrite an original receipt")
    with review_session(path) as review:
        if collection_warning:
            review.warnings.append(collection_warning)
        _write_monthly_workbook(path, receipts, card_folder, month, tax_rate, business_travel_dates, review, import_review, card_transactions)


def _write_monthly_workbook(path, receipts, card_folder, month, tax_rate, business_travel_dates, review, import_review, card_transactions=None):
    ready_rows = []
    review_rows = []
    receipt_lookup_rows = []
    seen_receipts = set()

    for receipt in receipts:
        if receipt.file_hash in seen_receipts:
            continue
        seen_receipts.add(receipt.file_hash)
        record_id = "receipt:" + receipt.file_hash
        values = dict(zip(DEXT_READY_DISPLAY_HEADERS, _receipt_display_row(receipt)))
        values = review.apply(record_id, values)
        outside_month = bool(values.get("Date")) and not str(values["Date"]).startswith(month + "-")
        if outside_month:
            values["Status"] = "Needs Review"
        row = [values[key] for key in DEXT_READY_DISPLAY_HEADERS]
        row_dict = dict(zip(DEXT_READY_DISPLAY_HEADERS, row))
        row_dict["_merchant"] = receipt.fields.merchant
        row_dict["_receipt_id"] = record_id
        if receipt.status == "Ready" and not outside_month:
            ready_rows.append(row + [record_id])
            row_dict["_sheet"] = "Dext_Ready"
        else:
            reason = display_review_reason(_review_reason_for_display(receipt))
            if outside_month:
                reason = ", ".join(filter(None, [reason, "Date outside target month"]))
            review_rows.append(row + [reason, record_id])
            row_dict["_sheet"] = "Needs_Review"
        receipt_lookup_rows.append(row_dict)

    card_rows = []
    if card_transactions is not None or (card_folder and card_folder.exists()):
        transactions = card_transactions if card_transactions is not None else load_card_transactions(card_folder, month)
        card_rows = compare_cards_to_receipts(
            transactions,
            receipt_lookup_rows,
            tax_rate,
            business_travel_dates=business_travel_dates,
        )
        for row, txn in zip(card_rows, transactions):
            row.append(transaction_id(txn))
        if not transactions:
            review.warnings.append("No card transactions loaded; card comparison is incomplete, not verified empty.")
    else:
        review.warnings.append("Card folder missing; card comparison is incomplete.")
    find_receipt_rows = _find_receipt_rows(card_rows)
    dext_update_data_rows = _dext_update_data_rows(card_rows, with_identity=True)
    dext_update_rows = _dext_update_rows(dext_update_data_rows)

    sheets = [
            SheetSpec(
                name="Dext_Ready",
                headers=DEXT_READY_DISPLAY_HEADERS + ["Record ID"],
                rows=ready_rows,
                header_fill=WORKBOOK_COLOR_RULES["Dext_Ready"]["header"],
                hidden_columns={"Record ID"},
            ),
            SheetSpec(
                name="Needs_Review",
                headers=NEEDS_REVIEW_DISPLAY_HEADERS + ["Record ID"],
                rows=review_rows,
                header_fill=WORKBOOK_COLOR_RULES["Needs_Review"]["header"],
                row_fill=WORKBOOK_COLOR_RULES["Needs_Review"]["row"],
                hidden_columns={"Record ID"},
            ),
            SheetSpec(
                name="Find_Receipts",
                headers=FIND_RECEIPTS_DISPLAY_HEADERS,
                rows=find_receipt_rows,
                header_fill="#D9EAD3",
                conditional_column="Status",
                conditional_fills=WORKBOOK_COLOR_RULES["Card_Compare"],
            ),
            SheetSpec(
                name="Dext Update",
                headers=DEXT_UPDATE_DISPLAY_HEADERS + ["Decision", "Note", "Record ID"],
                rows=dext_update_rows,
                header_fill="#D9EAD3",
                conditional_column="Status",
                conditional_fills=WORKBOOK_COLOR_RULES["Card_Compare"],
                data_validation_lists={"Uploaded": [DEXT_UPLOAD_UNCHECKED, DEXT_UPLOAD_CHECKED], "Decision": DECISIONS},
                data_validation_end_row=len(dext_update_data_rows) + 1,
                hidden_columns={"Record ID"},
            ),
            SheetSpec(
                name="FX_Rates",
                headers=FX_RATES_DISPLAY_HEADERS + ["Record ID"],
                rows=[row + ["fx:" + row[0]] for row in FX_RATE_ROWS],
                header_fill="#D9EAD3",
                hidden_columns={"Record ID"},
            ),
            SheetSpec(
                name="Card_Compare",
                headers=CARD_COMPARE_DISPLAY_HEADERS + ["Record ID"],
                rows=card_rows,
                header_fill="#D9EAD3",
                conditional_column="Compare Status",
                conditional_fills=WORKBOOK_COLOR_RULES["Card_Compare"],
                filter_column="Compare Status",
                hidden_filter_values=GREY_COMPARE_STATUSES,
                hidden_columns={"Record ID"},
            ),
            SheetSpec(
                name="Legend",
                headers=CARD_COMPARE_LEGEND_HEADERS,
                rows=CARD_COMPARE_LEGEND_ROWS,
                header_fill="#D9EAD3",
                conditional_column="Status",
                conditional_fills=WORKBOOK_COLOR_RULES["Card_Compare"],
            ),
        ]
    if import_review:
        review.import_legacy(import_review, sheets)
        # Receipt corrections must also feed the matching/classification in this export.
        return _write_monthly_workbook(path, receipts, card_folder, month, tax_rate, business_travel_dates, review, None, card_transactions)
    review.publish(sheets)


def _receipt_display_row(receipt: ProcessedReceipt) -> list:
    fields = receipt.fields
    event = receipt.match.event
    dext_class = dext_class_for(receipt)
    return [
        receipt.file_path.name,
        fields.receipt_date.isoformat() if fields.receipt_date else "",
        dext_class,
        description_for(receipt, dext_class),
        fields.currency or "",
        receipt.total_amount if receipt.total_amount is not None else "",
        receipt.tax_amount if receipt.tax_amount is not None else "",
        fields.amount if fields.amount is not None else "",
        event.title if event else "",
        round(receipt.ocr_confidence, 3),
        dext_status_for(receipt),
    ]


def _review_reason_for_display(receipt: ProcessedReceipt) -> str:
    reason = review_reason_for(receipt)
    if _needs_original_pdf(receipt):
        reason = f"{reason}, pdf_receipt_needed" if reason else "pdf_receipt_needed"
    return reason


def _needs_original_pdf(receipt: ProcessedReceipt) -> bool:
    file_name = receipt.file_path.name.lower()
    merchant = (receipt.fields.merchant or "").lower()
    text = receipt.ocr_text.lower()
    return file_name.endswith(".txt") and ("uber" in file_name or "uber" in merchant or "uber" in text)


def _find_receipt_rows(card_rows: list[list]) -> list[list]:
    status_index = CARD_COMPARE_DISPLAY_HEADERS.index("Compare Status")
    wanted = {"PDF Needed", "Missing"}
    rows = []
    for row in card_rows:
        status = row[status_index]
        if status not in wanted:
            continue
        data = dict(zip(CARD_COMPARE_DISPLAY_HEADERS, row))
        rows.append([
            status,
            FIND_RECEIPT_ACTIONS.get(status, ""),
            data.get("Card Date", ""),
            data.get("Card Time", ""),
            data.get("Card Merchant", ""),
            data.get("Currency", ""),
            data.get("Card Net", ""),
            data.get("Matched Receipt", ""),
            data.get("Reason", ""),
        ])
    return rows


def _dext_update_data_rows(card_rows: list[list], with_identity: bool = False) -> list[list]:
    rows = []
    for card_row in card_rows:
        data = dict(zip(CARD_COMPARE_DISPLAY_HEADERS + ["Record ID"], card_row))
        status = data.get("Compare Status", "")
        if status in GREY_COMPARE_STATUSES:
            continue
        rows.append([
            DEXT_UPLOAD_UNCHECKED,
            data.get("Card Source", ""),
            data.get("Card Date", ""),
            data.get("Card Merchant", ""),
            data.get("Class", ""),
            data.get("Description", ""),
            data.get("Currency", ""),
            data.get("Card Total", ""),
            data.get("Card Tax", ""),
            data.get("Card Net", ""),
            data.get("Matched Receipt", ""),
            data.get("Calendar Match", ""),
            status,
            data.get("Reason", ""),
        ])
        if with_identity:
            rows[-1].extend(["Undecided", "", data.get("Record ID", "")])
    return rows


def _dext_update_rows(data_rows: list[list]) -> list[list]:
    if not data_rows:
        return data_rows
    end_row = len(data_rows) + 1
    return data_rows + [
        [],
        ["Checked Summary"],
        ["Checked Rows", Formula(f'COUNTIF(A2:A{end_row},"{DEXT_UPLOAD_CHECKED}")')],
        [
            "Checked Total USD",
            Formula(_checked_usd_formula("H", end_row)),
        ],
        [
            "Checked Tax USD",
            Formula(_checked_usd_formula("I", end_row)),
        ],
        [
            "Checked Net USD",
            Formula(_checked_usd_formula("J", end_row)),
        ],
        *[[f"Checked {currency} Total", Formula(f'SUMIFS(H2:H{end_row},A2:A{end_row},"{DEXT_UPLOAD_CHECKED}",G2:G{end_row},"{currency}")')]
          for currency in ("HKD", "EUR", "JPY", "TRY")],
    ]


def _checked_usd_formula(amount_column: str, end_row: int) -> str:
    currencies = [str(row[0]) for row in FX_RATE_ROWS]
    terms = "+".join(
        f'IF(COUNTIFS(A2:A{end_row},"{DEXT_UPLOAD_CHECKED}",G2:G{end_row},"{currency}")=0,0,'
        f'IF(IFERROR(VLOOKUP("{currency}",FX_Rates!$A$2:$B${len(FX_RATE_ROWS) + 1},2,FALSE),0)>0,'
        f'SUMIFS({amount_column}2:{amount_column}{end_row},A2:A{end_row},"{DEXT_UPLOAD_CHECKED}",G2:G{end_row},"{currency}")'
        f'*VLOOKUP("{currency}",FX_Rates!$A$2:$B${len(FX_RATE_ROWS) + 1},2,FALSE),NA()))'
        for currency in currencies
    )
    covered = "+".join(f'COUNTIFS(A2:A{end_row},"{DEXT_UPLOAD_CHECKED}",G2:G{end_row},"{currency}")' for currency in currencies)
    return f'IF(COUNTIF(A2:A{end_row},"{DEXT_UPLOAD_CHECKED}")<>({covered}),NA(),{terms})'


def _belongs_to_month(receipt: ProcessedReceipt, month: str) -> bool:
    receipt_date = receipt.fields.receipt_date
    if not receipt_date:
        return True
    return f"{receipt_date:%Y-%m}" == month
