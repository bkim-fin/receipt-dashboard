from __future__ import annotations

import logging
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .config import AppConfig
from .files import wait_until_stable
from .helpers import fetch_calendar_events, run_ocr
from .matching import match_event
from .models import ProcessedReceipt
from .parser import parse_receipt
from .sheets import SheetsClient
from .state import ProcessedState, hash_file
from .tax import calculate_tax

LOGGER = logging.getLogger(__name__)


class ReceiptPipeline:
    def __init__(self, config: AppConfig):
        self.config = config
        self.processing = config.data["processing"]
        self.matching = config.data["matching"]
        self.state = ProcessedState(config.path_from_root("local_state_file"))

    def process_file(
        self,
        path: Path,
        sheets: SheetsClient | None = None,
        move_file: bool | None = None,
        update_state: bool = True,
        wait_for_stable: bool = True,
    ) -> ProcessedReceipt | None:
        if move_file:
            raise ValueError("Original receipts are immutable; move_file=True is not allowed")
        if wait_for_stable:
            LOGGER.info("Waiting for stable file: %s", path)
            stable = wait_until_stable(
                path,
                checks=int(self.processing["stable_checks"]),
                interval_seconds=float(self.processing["stable_interval_seconds"]),
            )
            if not stable:
                LOGGER.warning("File disappeared before it became stable: %s", path)
                return None

        file_hash = hash_file(path)
        if update_state and self.state.has_hash(file_hash):
            LOGGER.info("Skipping duplicate file hash: %s", path)
            return None

        if path.suffix.lower() == ".txt":
            ocr_text = path.read_text(encoding="utf-8")
            ocr_confidence = 1.0
        else:
            ocr_text, ocr_confidence = run_ocr(self.config.path_from_root("ocr_helper"), path)
        fallback_date = datetime.fromtimestamp(path.stat().st_mtime).date()
        fields = parse_receipt(ocr_text, fallback_date=fallback_date, ocr_confidence=ocr_confidence)

        events = []
        if fields.receipt_date:
            try:
                events = fetch_calendar_events(self.config.path_from_root("calendar_helper"), fields.receipt_date)
            except subprocess.CalledProcessError as error:
                LOGGER.warning("Calendar lookup failed for %s: %s", fields.receipt_date, error.stderr.strip())
        match = match_event(fields, events, self.matching)
        total_amount, tax_amount = calculate_tax(fields.amount, float(self.config.data["tax"]["rate"]))

        status = self._status(fields.confidence, match.score, fields.issues)
        processed = ProcessedReceipt(
            file_path=path,
            file_hash=file_hash,
            ocr_text=ocr_text,
            ocr_confidence=ocr_confidence,
            fields=fields,
            match=match,
            subtotal_amount=fields.amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            status=status,
        )

        if sheets:
            sheets.append_processed(processed)

        final_path = path
        # Preserve originals even if an old config still requests moving files.

        if update_state:
            self.state.mark(file_hash, {
                "file_name": final_path.name,
                "file_path": str(final_path),
                "processed_at": datetime.now(timezone.utc).isoformat(),
                "status": status,
            })
        LOGGER.info("Processed %s as %s", final_path, status)
        return processed

    def _status(self, field_confidence: int, match_score: int, issues: list[str]) -> str:
        if issues:
            return "Need Review"
        if field_confidence < int(self.matching["review_threshold"]):
            return "Need Review"
        if match_score >= int(self.matching["ready_threshold"]):
            return "Ready"
        return "Need Review"
