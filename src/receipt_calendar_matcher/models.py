from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path


@dataclass
class ReceiptFields:
    receipt_date: date | None = None
    receipt_time: time | None = None
    merchant: str | None = None
    card_name: str | None = None
    amount: float | None = None
    currency: str | None = None
    confidence: int = 0
    issues: list[str] = field(default_factory=list)


@dataclass
class CalendarEvent:
    id: str
    title: str
    location: str
    notes: str
    start: datetime
    end: datetime
    calendar: str


@dataclass
class MatchResult:
    event: CalendarEvent | None
    score: int
    reasons: list[str]


@dataclass
class ProcessedReceipt:
    file_path: Path
    file_hash: str
    ocr_text: str
    ocr_confidence: float
    fields: ReceiptFields
    match: MatchResult
    subtotal_amount: float | None
    tax_amount: float | None
    total_amount: float | None
    status: str
