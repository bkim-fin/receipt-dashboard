from __future__ import annotations

import re
from datetime import date, datetime, time

from .models import ReceiptFields

CARD_PATTERNS = [
    re.compile(r"\b(visa|mastercard|master card|amex|american express|discover|chase|wise|revolut|monzo)\b", re.I),
    re.compile(r"\b(card\s*(?:ending|no\.?|number)?\s*[:#]?\s*(?:x{2,}|\*{2,})?\d{2,4})\b", re.I),
]

AMOUNT_PATTERNS = [
    re.compile(r"(?:total|amount|paid|balance|결제금액|합계|총액)\s*[:\-]?\s*((?:HK\$|US\$|[₩$€£])?\s*[\d,]+(?:\.\d{2})?)\s*([A-Z]{3})?", re.I),
    re.compile(r"((?:HK\$|US\$|[₩$€£])\s*[\d,]+(?:\.\d{2})?)"),
    re.compile(r"\b([A-Z]{3})\s*([\d,]+(?:\.\d{2})?)\b"),
    re.compile(r"\b([\d,]+(?:\.\d{2})?)\s*([A-Z]{3})\b"),
]

DATE_PATTERNS = [
    re.compile(r"\b(20\d{2})[./\-년 ]+(\d{1,2})[./\-월 ]+(\d{1,2})\b"),
    re.compile(r"\b(\d{1,2})[./\-](\d{1,2})[./\-](20\d{2})\b"),
]

TIME_PATTERN = re.compile(r"\b([01]?\d|2[0-3])[:시]([0-5]\d)\b")

CURRENCY_SYMBOLS = {
    "HK$": "HKD",
    "US$": "USD",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₩": "KRW",
}

VALID_CURRENCY_CODES = {
    "AED",
    "AUD",
    "BGN",
    "CAD",
    "CHF",
    "CNY",
    "CZK",
    "DKK",
    "EUR",
    "GBP",
    "HKD",
    "HUF",
    "JPY",
    "KRW",
    "NOK",
    "PLN",
    "RON",
    "SEK",
    "SGD",
    "TRY",
    "USD",
}

NOISY_MERCHANT_WORDS = {
    "receipt",
    "invoice",
    "tax invoice",
    "order",
    "total",
    "amount",
    "payment",
    "approved",
    "카드",
    "영수증",
    "매출전표",
}


def parse_receipt(text: str, fallback_date: date | None = None, ocr_confidence: float = 0) -> ReceiptFields:
    from .grab import parse
    ride = parse(text)
    if ride:
        fields, booking = ride
        if booking:
            fields.issues = _issues(fields)
            fields.confidence = _confidence(fields, ocr_confidence)
        return fields
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "\n".join(lines)
    fields = ReceiptFields()
    fields.receipt_date = _extract_date(joined) or fallback_date
    fields.receipt_time = _extract_time(joined)
    fields.amount, fields.currency = _extract_amount(joined)
    fields.card_name = _extract_card(joined)
    fields.merchant = _extract_merchant(lines)
    fields.issues = _issues(fields)
    fields.confidence = _confidence(fields, ocr_confidence)
    return fields


def _extract_date(text: str) -> date | None:
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            groups = [int(item) for item in match.groups()]
            if groups[0] > 1900:
                year, month, day = groups
            else:
                month, day, year = groups
            try:
                return date(year, month, day)
            except ValueError:
                continue
    return None


def _extract_time(text: str) -> time | None:
    match = TIME_PATTERN.search(text)
    if not match:
        return None
    return time(int(match.group(1)), int(match.group(2)))


def _extract_amount(text: str) -> tuple[float | None, str | None]:
    candidates: list[tuple[float, str | None, int]] = []
    for pattern_index, pattern in enumerate(AMOUNT_PATTERNS):
        for match in pattern.finditer(text):
            raw = match.group(0)
            currency = None
            amount_text = match.group(match.lastindex or 1)
            groups = match.groups()
            if len(groups) == 2 and groups[0] and groups[0].isalpha():
                currency = groups[0].upper()
                if currency not in VALID_CURRENCY_CODES:
                    continue
                amount_text = groups[1]
            elif len(groups) == 2:
                amount_text = groups[0]
                if groups[1]:
                    currency = groups[1].upper()
                    if currency not in VALID_CURRENCY_CODES:
                        continue
            currency = currency or _currency_from_text(raw)
            amount = _to_float(amount_text)
            if amount is not None:
                candidates.append((amount, currency, pattern_index))
    fallback_currency = _infer_currency_from_context(text)
    for amount in _standalone_amount_candidates(text):
        candidates.append((amount, fallback_currency, len(AMOUNT_PATTERNS)))
    if not candidates:
        return None, None
    candidates = _prefer_dominant_explicit_currency(candidates)
    candidates.sort(key=lambda item: (item[2], -item[0]))
    amount, currency, _ = candidates[0]
    return amount, currency or "UNKNOWN"


def _currency_from_text(value: str) -> str | None:
    for symbol, code in CURRENCY_SYMBOLS.items():
        if symbol in value:
            return code
    return None


def _prefer_dominant_explicit_currency(candidates: list[tuple[float, str | None, int]]) -> list[tuple[float, str | None, int]]:
    counts: dict[str, int] = {}
    for _, currency, _ in candidates:
        if currency and currency != "UNKNOWN":
            counts[currency] = counts.get(currency, 0) + 1
    if not counts:
        return candidates
    max_count = max(counts.values())
    dominant = [currency for currency, count in counts.items() if count == max_count]
    if len(dominant) != 1 or max_count < 2:
        return candidates
    return [candidate for candidate in candidates if candidate[1] == dominant[0]]


def _to_float(value: str) -> float | None:
    cleaned = re.sub(r"[^\d.]", "", value.replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _standalone_amount_candidates(text: str) -> list[float]:
    amounts = []
    for line in text.splitlines():
        normalized = line.strip()
        if not re.fullmatch(r"\(?\s*\d{1,3}(?:\s*[,\.]\s*\d{3})+\s*\)?", normalized):
            continue
        amount = _to_whole_money(normalized)
        if amount is not None:
            amounts.append(amount)
    return amounts


def _to_whole_money(value: str) -> float | None:
    cleaned = re.sub(r"\D", "", value)
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _infer_currency_from_context(text: str) -> str | None:
    lowered = text.lower()
    if re.search(r"\d{3}-\d{2}-\d{5}", text):
        return "KRW"
    if re.search(r"\b(?:tel\s*:?\s*)?02[-)]?\d{3,4}[-)]?\d{4}\b", lowered):
        return "KRW"
    if ".co.kr" in lowered or "사업자" in text or "부가세" in text or "공급가" in text:
        return "KRW"
    return None


def _extract_card(text: str) -> str | None:
    for pattern in CARD_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    return None


def _extract_merchant(lines: list[str]) -> str | None:
    for line in lines[:8]:
        normalized = re.sub(r"[^A-Za-z0-9가-힣 &.'-]", "", line).strip()
        if len(normalized) < 2:
            continue
        if normalized.lower() in NOISY_MERCHANT_WORDS:
            continue
        if re.search(r"\d{4}[./\-년 ]+\d{1,2}", normalized):
            continue
        if re.search(r"total|amount|paid|합계|총액", normalized, re.I):
            continue
        return normalized[:120]
    return None


def _issues(fields: ReceiptFields) -> list[str]:
    issues: list[str] = []
    if not fields.receipt_date:
        issues.append("missing_date")
    if not fields.merchant:
        issues.append("missing_merchant")
    if fields.amount is None:
        issues.append("missing_amount")
    if not fields.currency:
        issues.append("missing_currency")
    return issues


def _confidence(fields: ReceiptFields, ocr_confidence: float) -> int:
    score = 0
    score += 25 if fields.receipt_date else 0
    score += 10 if fields.receipt_time else 0
    score += 20 if fields.merchant else 0
    score += 25 if fields.amount is not None else 0
    score += 10 if fields.currency and fields.currency != "UNKNOWN" else 0
    score += 10 if fields.card_name else 0
    if ocr_confidence:
        score = int(score * 0.85 + min(100, ocr_confidence * 100) * 0.15)
    return min(100, score)
