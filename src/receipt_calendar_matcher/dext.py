from __future__ import annotations

import re

from .models import ProcessedReceipt


DEFAULT_CLASS = "Other"
DEFAULT_STATUS_READY = "Dext Ready"

DEXT_READY_HEADERS = [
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

NEEDS_REVIEW_HEADERS = DEXT_READY_HEADERS + ["review_reason"]

CARD_COMPARE_HEADERS = [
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

DEXT_READY_DISPLAY_HEADERS = [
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

NEEDS_REVIEW_DISPLAY_HEADERS = DEXT_READY_DISPLAY_HEADERS + ["Review Reason"]

CARD_COMPARE_DISPLAY_HEADERS = [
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

FIND_RECEIPTS_DISPLAY_HEADERS = [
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

DEXT_UPDATE_DISPLAY_HEADERS = [
    "Uploaded",
    "Card Source",
    "Date",
    "Merchant",
    "Class",
    "Description",
    "Currency",
    "Total",
    "Tax",
    "Net",
    "Matched Receipt",
    "Calendar Match",
    "Status",
    "Reason",
]

FX_RATES_DISPLAY_HEADERS = [
    "Currency",
    "USD Rate",
    "Note",
]

COMPARE_STATUS_DISPLAY = {
    "already_in_dext_ready": "Confirmed",
    "already_in_needs_review": "Review",
    "pdf_needed": "PDF Needed",
    "missing_receipt_candidate": "Missing",
    "preauth_or_reversal": "Preauth",
    "excluded_preauth_or_cancel": "Excluded",
    "excluded_virtual_call": "Excluded",
    "likely_personal": "Personal",
    "needs_manual_review": "Review",
    "needs_manual_decision": "Decide",
}

REVIEW_REASON_DISPLAY = {
    "missing_amount": "Missing amount",
    "missing_currency": "Missing currency",
    "missing_date": "Missing date",
    "ambiguous_date_format": "Ambiguous date",
    "weak_calendar_match": "Weak calendar",
    "unknown_category": "Unknown class",
    "unknown_class": "Unknown class",
    "possible_personal": "Possible personal",
    "low_ocr_confidence": "Low OCR",
    "low_field_confidence": "Low confidence",
    "no_card_match": "No card match",
    "pdf_receipt_needed": "PDF receipt needed",
}

WORKBOOK_COLOR_RULES = {
    "Dext_Ready": {
        "header": "#D9EAD3",
        "row": "#FFFFFF",
    },
    "Needs_Review": {
        "header": "#FFF2CC",
        "row": "#FFF2CC",
    },
    "Card_Compare": {
        "Confirmed": "#DDEBF7",
        "Review": "#FFF2CC",
        "PDF Needed": "#FCE5CD",
        "Missing": "#F4CCCC",
        "Preauth": "#808080",
        "Excluded": "#D9D9D9",
        "Personal": "#D9D9D9",
        "Decide": "#EADCF8",
        "High": "#F4CCCC",
        "Medium": "#FCE5CD",
        "Low": "#FFF2CC",
        "None": "#D9D9D9",
    },
}

CARD_COMPARE_LEGEND_HEADERS = ["Status", "Color", "Meaning"]

CARD_COMPARE_LEGEND_ROWS = [
    ["Confirmed", "Light blue", "Already captured in Dext_Ready"],
    ["Review", "Light yellow", "Captured, but needs manual review before Dext entry"],
    ["PDF Needed", "Light orange", "Gmail text receipt is captured, but Dext still needs the original Uber PDF attachment"],
    ["Missing", "Light red", "Expense-like card transaction without a matched receipt"],
    ["Preauth", "Dark grey", "Uber preauthorization or matching reversal; not a Dext item"],
    ["Decide", "Light violet", "No receipt match; decide business vs personal"],
    ["Excluded", "Grey", "Canceled, reversed, virtual-call, or otherwise not relevant"],
    ["Personal", "Grey", "Likely personal or recurring non-reimbursement item"],
]

FIND_RECEIPT_ACTIONS = {
    "PDF Needed": "Download original Uber PDF and attach it in Dext",
    "Missing": "Find or request the missing receipt",
}


CLASS_RULES = [
    ("Transportation", ["uber", "우버", "taxi", "taxime", "transit", "지하철", "버스"]),
    ("Work Meal", ["restaurant", "ristorante", "cafe", "caffe", "coffee", "bakery", "kitchen", "lunch", "스타벅스", "뚜레쥬르"]),
    ("Travel", ["hotel", "hostel", "agoda", "wizz air", "flight", "flix", "omio", "viator"]),
    ("Software", ["saas", "software", "grok", "xai", "google"]),
]


def dext_class_for(receipt: ProcessedReceipt) -> str:
    merchant = (receipt.fields.merchant or "").lower()
    if merchant == "grab": return "Transportation"
    ocr_text = receipt.ocr_text.lower()
    haystack = f"{merchant}\n{ocr_text}"
    for class_name, keywords in CLASS_RULES:
        if any(keyword in haystack for keyword in keywords):
            return class_name
    return DEFAULT_CLASS


def description_for(receipt: ProcessedReceipt, class_name: str | None = None) -> str:
    class_name = class_name or dext_class_for(receipt)
    merchant = receipt.fields.merchant or ""
    event = receipt.match.event
    merchant_lower = merchant.lower()

    if "uber" in merchant_lower or "우버" in merchant_lower or "uber" in receipt.ocr_text.lower():
        destination = _english_text(event.location if event else "")
        if destination:
            return f"Uber ride to {destination}"
        event_title = _english_text(event.title if event else "")
        if event_title:
            return f"Uber ride for {event_title}"
        return "Uber ride - business travel"

    if event:
        event_title = _compact_text(event.title)
        if class_name == "Work Meal":
            return f"Business meal - {event_title}"
        if class_name == "Transportation":
            return f"Business transportation - {event_title}"
        if class_name == "Travel":
            return f"Business travel - {event_title}"
        if class_name == "Software":
            return f"Business software - {event_title}"
        return f"{class_name} - {event_title}"

    if class_name == "Work Meal":
        return "Business meal"
    if class_name == "Transportation":
        return "Business transportation"
    if class_name == "Travel":
        return "Business travel"
    if class_name == "Software":
        return "Business software subscription"
    return merchant or "Business expense"


def dext_status_for(receipt: ProcessedReceipt) -> str:
    return DEFAULT_STATUS_READY if receipt.status == "Ready" else "Needs Review"


def display_compare_status(status: str) -> str:
    return COMPARE_STATUS_DISPLAY.get(status, status)


def display_review_reason(reason: str) -> str:
    parts = [part.strip() for part in reason.split(",") if part.strip()]
    if not parts:
        return ""
    return ", ".join(REVIEW_REASON_DISPLAY.get(part, part) for part in parts)


def _english_text(value: str) -> str:
    text = _compact_text(value)
    if not text:
        return ""
    ascii_letters = sum(1 for char in text if char.isascii() and char.isalpha())
    letters = sum(1 for char in text if char.isalpha())
    if letters and ascii_letters / letters >= 0.8:
        return text
    return ""


def _compact_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()
