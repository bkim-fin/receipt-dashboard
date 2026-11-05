from datetime import date, datetime, time, timezone
from pathlib import Path

from receipt_calendar_matcher.dext import (
    CARD_COMPARE_DISPLAY_HEADERS,
    CARD_COMPARE_HEADERS,
    CARD_COMPARE_LEGEND_HEADERS,
    CARD_COMPARE_LEGEND_ROWS,
    DEXT_READY_DISPLAY_HEADERS,
    FIND_RECEIPTS_DISPLAY_HEADERS,
    NEEDS_REVIEW_DISPLAY_HEADERS,
    WORKBOOK_COLOR_RULES,
    display_compare_status,
    display_review_reason,
)
from receipt_calendar_matcher.models import CalendarEvent, MatchResult, ProcessedReceipt, ReceiptFields
from receipt_calendar_matcher.sheets import HEADERS, dext_ready_row, review_row


def test_dext_ready_headers_follow_dext_entry_order():
    assert HEADERS["Dext_Ready"] == [
        "receipt_file",
        "receipt_date",
        "dext_class",
        "description",
        "currency",
        "total_amount",
        "tax_amount",
        "net_amount",
        "matched_calendar_event",
        "ocr_confidence",
        "dext_status",
    ]


def test_workbook_display_headers_are_short_and_human_readable():
    assert DEXT_READY_DISPLAY_HEADERS == [
        "Receipt",
        "Date",
        "Class",
        "Description",
        "Currency",
        "Total",
        "Tax",
        "Net",
        "Calendar Match",
        "OCR",
        "Status",
    ]
    assert NEEDS_REVIEW_DISPLAY_HEADERS == DEXT_READY_DISPLAY_HEADERS + ["Review Reason"]
    assert CARD_COMPARE_DISPLAY_HEADERS == [
        "Card Source",
        "Card Date",
        "Card Time",
        "Card Merchant",
        "Class",
        "Description",
        "Currency",
        "Card Total",
        "Card Tax",
        "Card Net",
        "Matched Receipt",
        "Matched Sheet",
        "Calendar Match",
        "Compare Status",
        "Risk",
        "Reason",
    ]
    assert FIND_RECEIPTS_DISPLAY_HEADERS == [
        "Status",
        "Action",
        "Card Date",
        "Card Time",
        "Card Merchant",
        "Currency",
        "Card Net",
        "Matched Receipt",
        "Reason",
    ]


def test_status_and_reason_display_values_are_short():
    assert display_compare_status("missing_receipt_candidate") == "Missing"
    assert display_compare_status("already_in_dext_ready") == "Confirmed"
    assert display_compare_status("pdf_needed") == "PDF Needed"
    assert display_compare_status("needs_manual_decision") == "Decide"
    assert display_review_reason("missing_amount, weak_calendar_match, low_ocr_confidence, pdf_receipt_needed") == (
        "Missing amount, Weak calendar, Low OCR, PDF receipt needed"
    )


def test_workbook_color_rules_cover_review_and_compare_keywords():
    assert WORKBOOK_COLOR_RULES["Dext_Ready"]["header"] == "#D9EAD3"
    assert WORKBOOK_COLOR_RULES["Needs_Review"]["row"] == "#FFF2CC"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["Confirmed"] == "#DDEBF7"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["Review"] == "#FFF2CC"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["PDF Needed"] == "#FCE5CD"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["Preauth"] == "#808080"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["Decide"] == "#EADCF8"
    assert WORKBOOK_COLOR_RULES["Card_Compare"]["Excluded"] == "#D9D9D9"
    for key in [
        "Confirmed",
        "Review",
        "PDF Needed",
        "Missing",
        "Preauth",
        "Excluded",
        "Personal",
        "Decide",
        "High",
        "Medium",
        "Low",
        "None",
    ]:
        assert key in WORKBOOK_COLOR_RULES["Card_Compare"]


def test_card_compare_legend_explains_status_colors():
    assert CARD_COMPARE_LEGEND_HEADERS == ["Status", "Color", "Meaning"]
    statuses = {row[0] for row in CARD_COMPARE_LEGEND_ROWS}
    assert {"Confirmed", "Review", "Excluded", "Personal"}.issubset(statuses)
    assert [
        "PDF Needed",
        "Light orange",
        "Gmail text receipt is captured, but Dext still needs the original Uber PDF attachment",
    ] in CARD_COMPARE_LEGEND_ROWS
    assert ["Preauth", "Dark grey", "Uber preauthorization or matching reversal; not a Dext item"] in CARD_COMPARE_LEGEND_ROWS
    assert ["Decide", "Light violet", "No receipt match; decide business vs personal"] in CARD_COMPARE_LEGEND_ROWS


def test_needs_review_headers_follow_dext_order_with_reason_only():
    assert HEADERS["Review_Queue"] == [
        "receipt_file",
        "receipt_date",
        "dext_class",
        "description",
        "currency",
        "total_amount",
        "tax_amount",
        "net_amount",
        "matched_calendar_event",
        "ocr_confidence",
        "dext_status",
        "review_reason",
    ]
    assert "dext_category" not in HEADERS["Review_Queue"]
    assert "match_score" not in HEADERS["Review_Queue"]


def test_card_compare_headers_keep_card_context_and_dext_amount_order():
    assert CARD_COMPARE_HEADERS == [
        "card_source",
        "card_date",
        "card_time",
        "card_merchant",
        "dext_class",
        "description",
        "currency",
        "card_total_amount",
        "card_tax_amount",
        "card_net_amount",
        "matched_receipt_file",
        "matched_sheet",
        "matched_calendar_event",
        "compare_status",
        "missing_risk",
        "reason",
    ]
    assert "dext_category" not in CARD_COMPARE_HEADERS
    assert "match_score" not in CARD_COMPARE_HEADERS


def test_dext_ready_row_uses_total_tax_net_order_and_no_score():
    event = CalendarEvent(
        id="event-1",
        title="Samsung lunch",
        location="",
        notes="",
        start=datetime(2026, 6, 14, 12, 0, tzinfo=timezone.utc),
        end=datetime(2026, 6, 14, 13, 0, tzinfo=timezone.utc),
        calendar="Work",
    )
    receipt = ProcessedReceipt(
        file_path=Path("/tmp/receipt.jpg"),
        file_hash="hash",
        ocr_text="Restaurant\nTotal EUR 100",
        ocr_confidence=0.94,
        fields=ReceiptFields(
            receipt_date=date(2026, 6, 14),
            receipt_time=time(12, 30),
            merchant="Restaurant",
            amount=100.0,
            currency="EUR",
        ),
        match=MatchResult(event=event, score=85, reasons=["same day"]),
        subtotal_amount=100.0,
        tax_amount=22.0,
        total_amount=122.0,
        status="Ready",
    )

    row = dext_ready_row(receipt)

    assert row == [
        "receipt.jpg",
        "2026-06-14",
        "Work Meal",
        "Business meal - Samsung lunch",
        "EUR",
        122.0,
        22.0,
        100.0,
        "Samsung lunch",
        0.94,
        "Dext Ready",
    ]


def test_needs_review_row_matches_dext_order_and_adds_reason():
    receipt = ProcessedReceipt(
        file_path=Path("/tmp/review.jpg"),
        file_hash="hash",
        ocr_text="Unknown merchant",
        ocr_confidence=0.7,
        fields=ReceiptFields(
            receipt_date=date(2026, 6, 14),
            merchant="Unknown merchant",
            amount=None,
            currency=None,
            confidence=45,
            issues=["missing_amount", "missing_currency"],
        ),
        match=MatchResult(event=None, score=0, reasons=[]),
        subtotal_amount=None,
        tax_amount=None,
        total_amount=None,
        status="Need Review",
    )

    row = review_row(receipt, "2026-08-14T00:00:00+00:00")

    assert row == [
        "review.jpg",
        "2026-06-14",
        "Other",
        "Unknown merchant",
        "",
        "",
        "",
        "",
        "",
        0.7,
        "Needs Review",
        "missing_amount, missing_currency, low_field_confidence, low_ocr_confidence",
    ]
