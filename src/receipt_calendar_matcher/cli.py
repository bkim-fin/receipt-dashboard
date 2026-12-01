from __future__ import annotations

import argparse
import logging
import time
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path

from .config import load_config
from .files import iter_supported_files
from .helpers import fetch_calendar_events
from .local_results import write_local_results
from .pipeline import ReceiptPipeline
from .sheets import SheetsClient
from .workbook import write_monthly_workbook


def main() -> None:
    parser = argparse.ArgumentParser(prog="receipt-calendar-matcher")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--log-level", default="INFO")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("init-sheet")
    subparsers.add_parser("run-once")
    local_parser = subparsers.add_parser("run-local")
    local_parser.add_argument("--month", help="Process only a month folder such as 2026-06")
    workbook_parser = subparsers.add_parser("workbook")
    workbook_parser.add_argument("--month", required=True, help="Month to process, such as 2026-06")
    workbook_parser.add_argument("--from-collection", action="store_true", help="Use all inventoried receipts for this month")
    workbook_parser.add_argument("--card-folder", help="Folder containing card statement Excel files")
    workbook_parser.add_argument("--output", help="Output .xlsx path")
    workbook_parser.add_argument("--import-review", help="Read-only, one-time import of edits from an existing workbook")
    review_parser = subparsers.add_parser("set-review")
    review_parser.add_argument("--month", required=True)
    review_parser.add_argument("--record-id", required=True)
    review_parser.add_argument("--field", required=True)
    review_parser.add_argument("--value", required=True)
    subparsers.add_parser("watch")
    ocr_parser = subparsers.add_parser("ocr")
    ocr_parser.add_argument("file")
    args = parser.parse_args()

    logging.basicConfig(level=getattr(logging, args.log_level.upper()), format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    if getattr(args, "month", None):
        import re
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", args.month):
            parser.error("month must be YYYY-MM")

    if args.command == "set-review":
        from .review_state import review_session
        output = default_workbook_output(config, args.month)
        with review_session(output) as review:
            if args.record_id not in review.data["exported"]:
                raise ValueError("Unknown Record ID")
            value = args.value
            if args.field in {"Total", "Tax", "Net", "USD Rate"} and value:
                value = float(value)
            review.set(args.record_id, args.field, value)
            review.save()
        print("Saved review. Regenerate workbook to refresh the view.")
        return

    if args.command == "ocr":
        from .helpers import run_ocr

        text, confidence = run_ocr(config.path_from_root("ocr_helper"), Path(args.file))
        print(f"confidence={confidence:.3f}")
        print(text)
        return

    if args.command == "run-local":
        pipeline = ReceiptPipeline(config)
        receipts = run_local(config, pipeline, month=args.month)
        output = config.root_dir / ".state" / "local_results.csv"
        write_local_results(output, receipts)
        print(f"Wrote {len(receipts)} rows to {output}")
        return

    if args.command == "workbook":
        output = Path(args.output).resolve() if args.output else default_workbook_output(config, args.month)
        if not output.resolve().is_relative_to((config.root_dir / "results").resolve()):
            raise ValueError("Workbook output must be under text/results; original folders are read-only")
        pipeline = ReceiptPipeline(config)
        receipts = [] if args.from_collection else run_local(config, pipeline, month=args.month)
        card_folder = Path(args.card_folder) if args.card_folder else default_card_folder(config, args.month)
        business_travel_dates = fetch_business_travel_dates(config, args.month)
        card_transactions = None
        collection_warning = None
        if (config.root_dir / "data" / "collection.sqlite3").exists():
            from .collection import Collection
            collection = Collection(config.root_dir)
            try:
                result = collection.scan(config)
                if args.from_collection:
                    from .state import hash_file
                    rows = collection.db.execute(
                        "SELECT DISTINCT a.sha256,a.archive_path FROM assets a JOIN origins o USING(sha256) "
                        "WHERE a.kind='receipt' AND o.folder_month=? ORDER BY a.sha256", (args.month,))
                    for row in rows.fetchall():
                        path = config.root_dir / row["archive_path"]
                        if hash_file(path) != row["sha256"]:
                            raise ValueError("Receipt archive verification failed")
                        origins = collection.db.execute("SELECT origin_key FROM origins WHERE sha256=? AND folder_month=? ORDER BY origin_key", (row["sha256"], args.month))
                        for origin in origins:
                            source = Path(origin[0])
                            if source.is_absolute() and source.is_file() and hash_file(source) == row["sha256"]:
                                path = source
                                break
                        receipts.append(pipeline.process_file(path, move_file=False, update_state=False, wait_for_stable=False))
                snapshot = collection.snapshot()
                card_transactions = collection.transactions_for_month(args.month)
                if result["issues"] or snapshot["pending_sources"]:
                    collection_warning = "Some collection sources need attention; imported transactions do not prove this month is complete. See data/collection_status.json."
            finally:
                collection.close()
        write_monthly_workbook(
            output,
            receipts,
            card_folder=card_folder,
            month=args.month,
            tax_rate=float(config.data["tax"]["rate"]),
            business_travel_dates=business_travel_dates,
            import_review=Path(args.import_review) if args.import_review else None,
            card_transactions=card_transactions,
            collection_warning=collection_warning,
        )
        print(f"Wrote monthly workbook to {output}")
        return

    sheets = make_sheets_client(config)
    if args.command == "init-sheet":
        sheets.ensure_tabs()
        print("Google Sheet tabs are ready.")
        return

    sheets.ensure_tabs()
    pipeline = ReceiptPipeline(config)
    if args.command == "run-once":
        run_once(config, pipeline, sheets)
        return

    while True:
        run_once(config, pipeline, sheets)
        time.sleep(float(config.data["processing"]["poll_interval_seconds"]))


def run_once(config, pipeline: ReceiptPipeline, sheets: SheetsClient) -> None:
    folder = config.receipt_drop_folder
    if not folder.is_dir():
        raise FileNotFoundError(f"Receipt input missing: {folder}")
    files = iter_supported_files(folder, config.data["supported_extensions"], recursive=True)
    for path in files:
        try:
            pipeline.process_file(path, sheets=sheets)
        except Exception:
            logging.exception("Failed to process %s", path)


def run_local(config, pipeline: ReceiptPipeline, month: str | None = None) -> list:
    folder = month_receipt_folder(config, month) if month else config.receipt_drop_folder
    if not folder.is_dir():
        raise FileNotFoundError(f"Receipt input missing: {folder}")
    files = iter_supported_files(folder, config.data["supported_extensions"], recursive=True)
    receipts = []
    for path in files:
        try:
            receipt = pipeline.process_file(
                path,
                sheets=None,
                move_file=False,
                update_state=False,
                wait_for_stable=False,
            )
            if receipt:
                receipts.append(receipt)
        except Exception:
            logging.exception("Failed to process %s", path)
            raise  # never publish an apparently complete workbook after a read/OCR failure
    return receipts


def month_receipt_folder(config, month: str | None) -> Path:
    if not month:
        return config.receipt_drop_folder
    drive_root = config.archive_root_folder.parent
    candidates = [
        drive_root / month,
        drive_root / month.replace("-", "_"),
        config.receipt_drop_folder / month,
        config.receipt_drop_folder / month.replace("-", "_"),
    ]
    existing = [candidate for candidate in candidates if candidate.exists()]
    if not existing:
        return candidates[0]
    return max(existing, key=_receipt_file_score)


def _receipt_file_score(folder: Path) -> int:
    receipt_extensions = {".jpg", ".jpeg", ".png", ".heic", ".pdf", ".txt"}
    score = 0
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        if "카드내역" in path.parts:
            continue
        if path.name.startswith(".") or path.name.startswith("~$"):
            continue
        if path.name.startswith("dext_reimbursement_workbook_"):
            continue
        if path.suffix.lower() in receipt_extensions:
            score += 1
    return score


def default_card_folder(config, month: str) -> Path:
    drive_root = config.archive_root_folder.parent
    return drive_root / month / "카드내역"


def default_workbook_output(config, month: str) -> Path:
    return config.root_dir / "results" / month / f"dext_reimbursement_workbook_{month}.xlsx"


def fetch_business_travel_dates(config, month: str) -> set[str]:
    dates: set[str] = set()
    for day in _month_days(month):
        try:
            events = fetch_calendar_events(config.path_from_root("calendar_helper"), day)
        except Exception:
            logging.exception("Failed to fetch calendar events for business travel detection on %s", day)
            continue
        if any(_is_business_travel_event(event) for event in events):
            dates.add(day.isoformat())
    return dates


def _month_days(month: str) -> list[date]:
    year, month_number = [int(part) for part in month.split("-")]
    days = monthrange(year, month_number)[1]
    start = date(year, month_number, 1)
    return [start + timedelta(days=offset) for offset in range(days)]


def _is_business_travel_event(event) -> bool:
    haystack = " ".join([event.title, event.location, event.notes]).casefold()
    keywords = [
        "해외 출장",
        "출장",
        "business trip",
        "overseas",
        "hong kong",
        "hk",
        "bulgaria",
        "sofia",
        "italy",
        "rome",
        "nice",
    ]
    return any(keyword in haystack for keyword in keywords)


def make_sheets_client(config) -> SheetsClient:
    sheet_cfg = config.data["google_sheet"]
    tab_names = {
        "Dashboard": sheet_cfg["dashboard_tab"],
        "Receipt_DB": sheet_cfg["receipt_db_tab"],
        "Review_Queue": sheet_cfg["review_queue_tab"],
        "Dext_Ready": sheet_cfg["dext_ready_tab"],
        "Rules": sheet_cfg["rules_tab"],
        "Processing_Log": sheet_cfg["processing_log_tab"],
    }
    return SheetsClient(
        spreadsheet_id=sheet_cfg["spreadsheet_id"],
        credentials_file=config.root_dir / sheet_cfg["credentials_file"],
        token_file=config.root_dir / sheet_cfg["token_file"],
        tab_names=tab_names,
    )


if __name__ == "__main__":
    main()
