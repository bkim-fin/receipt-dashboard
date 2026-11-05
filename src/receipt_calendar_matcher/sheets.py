from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .dext import DEXT_READY_HEADERS, NEEDS_REVIEW_HEADERS, description_for, dext_class_for, dext_status_for
from .models import ProcessedReceipt

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

HEADERS = {
    "Dashboard": ["metric", "value", "updated_at"],
    "Receipt_DB": [
        "processed_at", "status", "file_name", "file_path", "file_hash", "receipt_date",
        "receipt_time", "merchant", "card_name", "amount", "currency", "tax_amount",
        "total_amount", "matched_event_title", "matched_event_start", "matched_event_id",
        "match_score", "match_reasons", "confidence", "issues", "ocr_confidence",
    ],
    "Review_Queue": NEEDS_REVIEW_HEADERS,
    "Dext_Ready": DEXT_READY_HEADERS,
    "Rules": ["rule_type", "pattern", "value", "notes"],
    "Processing_Log": ["processed_at", "level", "message", "file_name"],
}


class SheetsClient:
    def __init__(self, spreadsheet_id: str, credentials_file: Path, token_file: Path, tab_names: dict[str, str]):
        self.spreadsheet_id = spreadsheet_id
        self.credentials_file = credentials_file
        self.token_file = token_file
        self.tab_names = tab_names
        self.service = build("sheets", "v4", credentials=self._credentials())

    def _credentials(self):
        creds = None
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        if self.token_file.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.credentials_file.exists():
                    raise FileNotFoundError(
                        f"Missing Google OAuth client file: {self.credentials_file}. "
                        "Create an OAuth Desktop client JSON and save it there."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), SCOPES)
                creds = flow.run_local_server(port=0)
            self.token_file.write_text(creds.to_json(), encoding="utf-8")
        return creds

    def ensure_tabs(self) -> None:
        spreadsheet = self.service.spreadsheets().get(spreadsheetId=self.spreadsheet_id).execute()
        existing = {sheet["properties"]["title"] for sheet in spreadsheet.get("sheets", [])}
        requests: list[dict[str, Any]] = []
        for tab in self.tab_names.values():
            if tab not in existing:
                requests.append({"addSheet": {"properties": {"title": tab}}})
        if requests:
            self.service.spreadsheets().batchUpdate(
                spreadsheetId=self.spreadsheet_id,
                body={"requests": requests},
            ).execute()

        for logical, tab in self.tab_names.items():
            headers = HEADERS.get(logical)
            if headers:
                self.service.spreadsheets().values().update(
                    spreadsheetId=self.spreadsheet_id,
                    range=f"{quote_tab(tab)}!A1",
                    valueInputOption="RAW",
                    body={"values": [headers]},
                ).execute()

    def append_processed(self, receipt: ProcessedReceipt) -> None:
        now = datetime.now(timezone.utc).isoformat()
        receipt_row = receipt_db_row(receipt, now)
        self._append(self.tab_names["Receipt_DB"], receipt_row)
        if receipt.status == "Ready":
            self._append(self.tab_names["Dext_Ready"], dext_ready_row(receipt))
        else:
            self._append(self.tab_names["Review_Queue"], review_row(receipt, now))
        self._append(self.tab_names["Processing_Log"], [now, "INFO", f"Processed as {receipt.status}", receipt.file_path.name])

    def _append(self, tab: str, row: list[Any]) -> None:
        self.service.spreadsheets().values().append(
            spreadsheetId=self.spreadsheet_id,
            range=f"{quote_tab(tab)}!A1",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()


def quote_tab(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def receipt_db_row(receipt: ProcessedReceipt, processed_at: str) -> list[Any]:
    event = receipt.match.event
    fields = receipt.fields
    return [
        processed_at,
        receipt.status,
        receipt.file_path.name,
        str(receipt.file_path),
        receipt.file_hash,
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
        event.id if event else "",
        receipt.match.score,
        ", ".join(receipt.match.reasons),
        fields.confidence,
        ", ".join(fields.issues),
        round(receipt.ocr_confidence, 3),
    ]


def review_row(receipt: ProcessedReceipt, processed_at: str) -> list[Any]:
    event = receipt.match.event
    fields = receipt.fields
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
        review_reason_for(receipt),
    ]


def dext_ready_row(receipt: ProcessedReceipt) -> list[Any]:
    event = receipt.match.event
    fields = receipt.fields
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


def review_reason_for(receipt: ProcessedReceipt) -> str:
    reasons = list(receipt.fields.issues)
    if receipt.status != "Ready" and not reasons:
        reasons.append("weak_calendar_match")
    if receipt.fields.confidence < 50:
        reasons.append("low_field_confidence")
    if receipt.ocr_confidence < 0.75:
        reasons.append("low_ocr_confidence")
    return ", ".join(dict.fromkeys(reasons))
