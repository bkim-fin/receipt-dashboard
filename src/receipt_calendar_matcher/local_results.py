from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from .models import ProcessedReceipt

HEADERS = [
    "processed_at",
    "status",
    "file_name",
    "file_path",
    "receipt_date",
    "receipt_time",
    "merchant",
    "card_name",
    "amount",
    "currency",
    "tax_amount",
    "total_amount",
    "matched_event_title",
    "matched_event_start",
    "match_score",
    "match_reasons",
    "confidence",
    "issues",
    "ocr_confidence",
]


def write_local_results(path: Path, receipts: list[ProcessedReceipt]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        for receipt in receipts:
            writer.writerow(row_for(receipt))


def row_for(receipt: ProcessedReceipt) -> list:
    now = datetime.now(timezone.utc).isoformat()
    fields = receipt.fields
    event = receipt.match.event
    return [
        now,
        receipt.status,
        receipt.file_path.name,
        str(receipt.file_path),
        fields.receipt_date.isoformat() if fields.receipt_date else "",
        fields.receipt_time.isoformat(timespec="minutes") if fields.receipt_time else "",
        fields.merchant or "",
        fields.card_name or "",
        fields.amount if fields.amount is not None else "",
        fields.currency or "",
        receipt.tax_amount if receipt.tax_amount is not None else "",
        receipt.total_amount if receipt.total_amount is not None else "",
        event.title if event else "",
        event.start.isoformat() if event else "",
        receipt.match.score,
        ", ".join(receipt.match.reasons),
        fields.confidence,
        ", ".join(fields.issues),
        round(receipt.ocr_confidence, 3),
    ]
