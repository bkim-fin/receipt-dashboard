from pathlib import Path
from types import SimpleNamespace

from receipt_calendar_matcher.cli import default_workbook_output, month_receipt_folder
from receipt_calendar_matcher.dext import DEXT_UPDATE_DISPLAY_HEADERS
from receipt_calendar_matcher.workbook import (
    FX_RATE_ROWS,
    _checked_usd_formula,
    _dext_update_data_rows,
    _dext_update_rows,
    _find_receipt_rows,
)


def test_default_workbook_output_stays_in_working_copy(tmp_path):
    receipt_drop = tmp_path / "Receipt_Drop"
    month_folder = receipt_drop / "2026_07"
    month_folder.mkdir(parents=True)
    config = SimpleNamespace(root_dir=tmp_path / "text", receipt_drop_folder=receipt_drop, archive_root_folder=tmp_path / "Business_Receipts")

    output = default_workbook_output(config, "2026-07")

    assert output == tmp_path / "text" / "results" / "2026-07" / "dext_reimbursement_workbook_2026-07.xlsx"


def test_month_receipt_folder_prefers_folder_with_actual_receipts(tmp_path):
    drive_root = tmp_path / "My Drive"
    archive_root = drive_root / "Business_Receipts"
    receipt_drop_month = archive_root / "Receipt_Drop" / "2026_07"
    actual_month = drive_root / "2026-07"
    receipt_drop_month.mkdir(parents=True)
    actual_month.mkdir(parents=True)
    (receipt_drop_month / "uber_text.txt").write_text("Uber text", encoding="utf-8")
    (actual_month / "receipt.jpg").write_text("receipt", encoding="utf-8")
    (actual_month / "receipt.pdf").write_text("receipt", encoding="utf-8")
    (actual_month / "카드내역").mkdir()
    (actual_month / "카드내역" / "statement.pdf").write_text("not a receipt", encoding="utf-8")
    config = SimpleNamespace(receipt_drop_folder=archive_root / "Receipt_Drop", archive_root_folder=archive_root)

    folder = month_receipt_folder(config, "2026-07")

    assert folder == actual_month


def test_find_receipt_rows_include_pdf_needed_and_missing_only():
    card_rows = [
        [
            "Samsung domestic",
            "2026-06-25",
            "23:13",
            "우버택시",
            "Transportation",
            "Uber ride - business travel",
            "KRW",
            36966.0,
            6666.0,
            30300.0,
            "uber_2026-06-25_2237_30300.txt",
            "Needs_Review",
            "",
            "PDF Needed",
            "High",
            "Gmail text receipt matched; download original Uber PDF for Dext attachment",
        ],
        [
            "Samsung domestic",
            "2026-06-04",
            "18:21",
            "우버택시_0",
            "Transportation",
            "Business transportation",
            "KRW",
            62342.0,
            11242.0,
            51100.0,
            "",
            "",
            "",
            "Missing",
            "High",
            "Expense-like card transaction without receipt match",
        ],
        [
            "Samsung domestic",
            "2026-06-29",
            "15:04",
            "우버택시_0",
            "Transportation",
            "Uber ride - business travel",
            "KRW",
            74786.0,
            13486.0,
            61300.0,
            "receipt_493b6e16.pdf",
            "Needs_Review",
            "",
            "Review",
            "None",
            "Matched receipt OCR output",
        ],
    ]

    rows = _find_receipt_rows(card_rows)

    assert rows == [
        [
            "PDF Needed",
            "Download original Uber PDF and attach it in Dext",
            "2026-06-25",
            "23:13",
            "우버택시",
            "KRW",
            30300.0,
            "uber_2026-06-25_2237_30300.txt",
            "Gmail text receipt matched; download original Uber PDF for Dext attachment",
        ],
        [
            "Missing",
            "Find or request the missing receipt",
            "2026-06-04",
            "18:21",
            "우버택시_0",
            "KRW",
            51100.0,
            "",
            "Expense-like card transaction without receipt match",
        ],
    ]


def test_dext_update_rows_exclude_grey_statuses_and_drop_card_time():
    card_rows = [
        [
            "Samsung domestic",
            "2026-06-25",
            "23:13",
            "우버택시",
            "Transportation",
            "Business transportation",
            "KRW",
            36966.0,
            6666.0,
            30300.0,
            "receipt.pdf",
            "Needs_Review",
            "Client dinner",
            "Review",
            "None",
            "Matched receipt OCR output",
        ],
        [
            "Samsung domestic",
            "2026-06-01",
            "12:00",
            "다이소",
            "Other",
            "다이소",
            "KRW",
            12200.0,
            2200.0,
            10000.0,
            "",
            "",
            "",
            "Personal",
            "Low",
            "Likely personal or recurring item",
        ],
    ]

    rows = _dext_update_data_rows(card_rows)

    assert DEXT_UPDATE_DISPLAY_HEADERS == [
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
    assert rows == [[
        "☐",
        "Samsung domestic",
        "2026-06-25",
        "우버택시",
        "Transportation",
        "Business transportation",
        "KRW",
        36966.0,
        6666.0,
        30300.0,
        "receipt.pdf",
        "Client dinner",
        "Review",
        "Matched receipt OCR output",
    ]]


def test_dext_update_rows_append_checked_summary_formulas():
    rows = _dext_update_rows([
        ["☐", "Samsung domestic", "2026-06-25", "UBER", "Transportation", "Uber ride", "KRW", 1400.0, 0.0, 1400.0, "", "", "Review", ""],
        ["☐", "Samsung overseas", "2026-06-26", "Cafe", "Work Meal", "Business meal", "USD", 10.0, 0.0, 10.0, "", "", "Missing", ""],
    ])

    formula_texts = [getattr(row[1], "text", "") for row in rows if row and len(row) > 1]

    assert 'COUNTIF(A2:A3,"☑")' in formula_texts
    assert _checked_usd_formula("H", 3) in formula_texts


def test_fx_rates_rows_are_editable_usd_rate_defaults():
    assert FX_RATE_ROWS[0] == ["USD", 1.0, "Base currency"]
    assert FX_RATE_ROWS[1][0] == "KRW"
    assert getattr(FX_RATE_ROWS[1][1], "text", "") == "1/1400"
    assert ["HKD", "", "Enter 1 HKD in USD"] in FX_RATE_ROWS
