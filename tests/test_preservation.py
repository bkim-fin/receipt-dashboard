from datetime import date, time
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from receipt_calendar_matcher.card_compare import CardTransaction, compare_cards_to_receipts, transaction_id
from receipt_calendar_matcher.config import AppConfig
from receipt_calendar_matcher.files import archive_file
from receipt_calendar_matcher.models import ReceiptFields, ProcessedReceipt, MatchResult
from receipt_calendar_matcher.pipeline import ReceiptPipeline
from receipt_calendar_matcher.review_state import ReviewState, review_session
from receipt_calendar_matcher.workbook import write_monthly_workbook, _dext_update_rows
from receipt_calendar_matcher.xlsx_reader import read_workbook
from receipt_calendar_matcher.xlsx_writer import Formula, SheetSpec, write_workbook


def transaction(merchant="Cafe A", amount=100, approval="one", currency="USD", status="approved"):
    return CardTransaction("test card", "2026-07-01", "12:00", merchant, amount, currency, status, approval)


def receipt(tmp_path, name="receipt.jpg", merchant="Cafe A", amount=100, currency="USD", status="Ready"):
    source = tmp_path / name
    source.write_bytes(b"original receipt " + name.encode())
    return ProcessedReceipt(source, hashlib.sha256(source.read_bytes()).hexdigest(), "receipt text", 0.99,
                            ReceiptFields(date(2026, 7, 1), time(12, 0), merchant, None, amount, currency, 100, []),
                            MatchResult(None, 90, []), amount, amount * .22, amount * 1.22, status)


def edit_book(path, edit):
    book = read_workbook(path)
    edit(book)
    specs = []
    for name, records in book.items():
        if not records:
            continue
        headers = list(records[0])
        specs.append(SheetSpec(name, headers, [[row.get(key, "") for key in headers] for row in records]))
    write_workbook(path, specs)


def card_rows(path):
    return [row for row in read_workbook(path)["Dext Update"] if row.get("Record ID")]


def setup_book(tmp_path, monkeypatch):
    sources = tmp_path / "originals"
    sources.mkdir()
    receipts = [receipt(sources)]
    txns = [transaction()]
    monkeypatch.setattr("receipt_calendar_matcher.workbook.load_card_transactions", lambda *a: list(txns))
    output = tmp_path / "text" / "results" / "2026-07" / "review.xlsx"
    def regenerate(**kwargs):
        write_monthly_workbook(output, receipts, sources, "2026-07", .22, **kwargs)
    regenerate()
    return output, receipts, txns, regenerate


def test_user_decisions_edits_upload_and_fx_survive_reorder(tmp_path, monkeypatch):
    output, receipts, txns, regenerate = setup_book(tmp_path, monkeypatch)
    source_hash = hashlib.sha256(receipts[0].file_path.read_bytes()).hexdigest()
    first_id = card_rows(output)[0]["Record ID"]
    def edits(book):
        row = next(row for row in book["Dext Update"] if row.get("Record ID"))
        row.update(Uploaded="☑", Decision="Personal", Description="My correction", Class="Software",
                   Total=222, Tax=22, Net=200, Note="Keep receipt for tax accountant")
        book["Dext_Ready"][0]["Description"] = "Corrected receipt description"
        book["FX_Rates"][1]["USD Rate"] = Formula("1/1350")
        book["FX_Rates"][2]["USD Rate"] = .13
    edit_book(output, edits)
    txns.insert(0, transaction("Cafe B", 50, "two"))
    receipts.insert(0, receipt(receipts[0].file_path.parent, "second.jpg", "Cafe B", 50))
    regenerate()
    rows = {row["Record ID"]: row for row in card_rows(output)}
    saved = rows[first_id]
    assert (saved["Uploaded"], saved["Decision"], saved["Description"], saved["Net"]) == ("☑", "Personal", "My correction", 200)
    assert saved["Note"] == "Keep receipt for tax accountant"
    assert next(row for key, row in rows.items() if key != first_id)["Uploaded"] == "☐"
    book = read_workbook(output)
    assert book["FX_Rates"][1]["USD Rate"] == Formula("1/1350")
    assert book["FX_Rates"][2]["USD Rate"] == .13
    assert any(row["Description"] == "Corrected receipt description" for row in book["Dext_Ready"])
    regenerate()  # another unchanged run must not undo overrides
    assert {row["Record ID"]: row for row in card_rows(output)}[first_id] == saved
    assert hashlib.sha256(receipts[1].file_path.read_bytes()).hexdigest() == source_hash
    assert list((output.parent / ".history").glob("*.xlsx"))


def test_deleted_row_returns_but_explicit_decision_is_retained(tmp_path, monkeypatch):
    output, _, _, regenerate = setup_book(tmp_path, monkeypatch)
    edit_book(output, lambda book: book["Dext Update"][0].update(Decision="Personal"))
    regenerate()
    edit_book(output, lambda book: book["Dext Update"].pop(0))
    regenerate()
    assert card_rows(output)[0]["Decision"] == "Personal"
    assert "deletion is not an exclusion" in str(read_workbook(output)["Review_Guide"])


def test_explicit_chat_style_override_survives_unchanged_excel(tmp_path, monkeypatch):
    output, _, _, regenerate = setup_book(tmp_path, monkeypatch)
    key = card_rows(output)[0]["Record ID"]
    with review_session(output) as state:
        state.set(key, "Decision", "Hold")
        state.set(key, "Note", "User requested through chat")
        state.save()
    regenerate()
    assert card_rows(output)[0]["Decision"] == "Hold"
    assert card_rows(output)[0]["Note"] == "User requested through chat"


def test_missing_input_keeps_saved_review_and_restores_on_return(tmp_path, monkeypatch):
    output, _, txns, regenerate = setup_book(tmp_path, monkeypatch)
    edit_book(output, lambda book: book["Dext Update"][0].update(Uploaded="☑", Decision="Claim"))
    regenerate()
    saved = txns.pop()
    regenerate()
    assert "Saved_Reviews" in read_workbook(output)
    txns.append(saved)
    regenerate()
    assert card_rows(output)[0]["Uploaded"] == "☑"
    assert card_rows(output)[0]["Decision"] == "Claim"


def test_duplicate_ids_abort_without_overwrite(tmp_path, monkeypatch):
    output, _, _, regenerate = setup_book(tmp_path, monkeypatch)
    edit_book(output, lambda book: book["Dext Update"].append(dict(book["Dext Update"][0])))
    before = output.read_bytes()
    with pytest.raises(ValueError, match="Duplicate"):
        regenerate()
    assert output.read_bytes() == before


def test_interrupted_export_recovers_committed_workbook_state(tmp_path, monkeypatch):
    output, _, _, _ = setup_book(tmp_path, monkeypatch)
    state = ReviewState(output)
    pending = {"new_hash": hashlib.sha256(output.read_bytes()).hexdigest(), "old_hash": "different",
               "state": json.loads(state.path.read_text())}
    pending["state"]["recovered"] = True
    state.pending.write_text(json.dumps(pending))
    recovered = ReviewState(output)
    assert recovered.data["recovered"] is True
    assert not state.pending.exists()


def test_conflicting_update_during_export_preserves_user_file(tmp_path, monkeypatch):
    output, _, _, _ = setup_book(tmp_path, monkeypatch)
    with review_session(output) as state:
        edit_book(output, lambda book: book["Dext Update"][0].update(Note="just saved"))
        before = output.read_bytes()
        with pytest.raises(ValueError, match="changed during processing"):
            state.publish([])
        assert output.read_bytes() == before


def test_legacy_import_reads_original_and_preserves_edits(tmp_path, monkeypatch):
    output, receipts, txns, _ = setup_book(tmp_path, monkeypatch)
    legacy = tmp_path / "old.xlsx"
    write_workbook(legacy, [SheetSpec("Dext Update", ["Uploaded", "Card Source", "Date", "Merchant", "Description", "Net"],
                   [["☑", "test card", "2026-07-01", "Cafe A", "historical edit", 120],
                    ["☐", "unknown card", "2026-07-02", "other", "keep unmatched", 10]])])
    before = legacy.read_bytes()
    new_output = output.with_name("migrated.xlsx")
    write_monthly_workbook(new_output, receipts, receipts[0].file_path.parent, "2026-07", .22, import_review=legacy)
    assert card_rows(new_output)[0]["Description"] == "historical edit"
    assert card_rows(new_output)[0]["Net"] == 120
    assert card_rows(new_output)[0]["Uploaded"] == "☑"
    assert len(read_workbook(new_output)["Legacy_Unmatched"]) == 1
    assert legacy.read_bytes() == before


def test_two_transactions_cannot_consume_same_receipt():
    receipt_rows = [{"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "receipt.jpg", "_sheet": "Dext_Ready"}]
    txns = [transaction(), transaction("Shop B", approval="two")]
    for sequence in [txns, list(reversed(txns))]:
        rows = compare_cards_to_receipts(sequence, receipt_rows, .22)
        assert all(row[10] == "" and row[13] == "Review" for row in rows)


def test_unique_merchant_resolves_same_amount_and_prevents_wrong_match():
    receipts = [{"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "a.jpg", "_merchant": "Cafe A", "_sheet": "Dext_Ready"},
                {"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "b.jpg", "_merchant": "Shop B", "_sheet": "Dext_Ready"}]
    rows = compare_cards_to_receipts([transaction("Shop B", approval="two"), transaction()], receipts, .22)
    assert [row[10] for row in rows] == ["b.jpg", "a.jpg"]
    wrong = compare_cards_to_receipts([transaction("Other Place")], receipts, .22)[0]
    assert wrong[10] == "" and wrong[13] == "Review"


def test_missing_merchant_never_auto_confirms():
    rows = compare_cards_to_receipts([transaction()], [{"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "a.jpg", "_sheet": "Dext_Ready"}], .22)
    assert rows[0][13] == "Review"


def test_cancellation_does_not_steal_valid_receipt():
    rows = compare_cards_to_receipts([transaction(status="취소"), transaction()],
         [{"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "a.jpg", "_merchant": "Cafe A", "_sheet": "Dext_Ready"}], .22)
    assert rows[0][10] == "" and rows[0][13] == "Excluded"
    assert rows[1][10] == "a.jpg" and rows[1][13] == "Confirmed"


def test_multiple_foreign_uber_candidates_are_ambiguous():
    rows = compare_cards_to_receipts([transaction("UBER", 40)],
          [{"Date": "2026-07-01", "Currency": "HKD", "Net": value, "Receipt": name,
            "Description": "Uber", "_sheet": "Dext_Ready"} for name, value in [("a.pdf", 310), ("b.pdf", 315)]], .22)
    assert rows[0][10] == "" and rows[0][13] == "Review"


def test_unequal_cents_do_not_match():
    rows = compare_cards_to_receipts([transaction(amount=100.50)],
          [{"Date": "2026-07-01", "Currency": "USD", "Net": 100, "Receipt": "a.jpg"}], .22)
    assert rows[0][10] == ""


def test_out_of_month_ocr_date_stays_visible_for_review(tmp_path, monkeypatch):
    output, receipts, _, regenerate = setup_book(tmp_path, monkeypatch)
    receipts[0].fields.receipt_date = date(2026, 11, 1)
    regenerate()
    rows = read_workbook(output)["Needs_Review"]
    assert len(rows) == 1
    assert "Date outside target month" in rows[0]["Review Reason"]
    assert receipts[0].file_path.exists()


def test_receipt_edit_survives_move_between_review_sheets(tmp_path, monkeypatch):
    output, receipts, _, regenerate = setup_book(tmp_path, monkeypatch)
    edit_book(output, lambda book: book["Dext_Ready"][0].update(Description="Keep correction"))
    receipts[0].status = "Need Review"
    regenerate()
    assert read_workbook(output)["Needs_Review"][0]["Description"] == "Keep correction"


def test_excel_numeric_dates_normalize_for_legacy_identity(tmp_path):
    output = tmp_path / "dates.xlsx"
    write_workbook(output, [SheetSpec("Dates", ["Date", "Net"], [[46204, 100]])])
    assert read_workbook(output)["Dates"][0]["Date"] == "2026-07-01"


def test_cli_rejects_output_into_original_folder_before_processing(tmp_path, monkeypatch):
    from receipt_calendar_matcher import cli
    config = SimpleNamespace(root_dir=tmp_path / "text")
    monkeypatch.setattr(cli, "load_config", lambda *a: config)
    monkeypatch.setattr("sys.argv", ["receipt-calendar-matcher", "workbook", "--month", "2026-07",
                                    "--output", str(tmp_path / "originals" / "original.xlsx")])
    with pytest.raises(ValueError, match="original folders are read-only"):
        cli.main()
    assert not (tmp_path / "originals").exists()


def test_missing_id_aborts_instead_of_losing_manual_edits(tmp_path, monkeypatch):
    output, _, _, regenerate = setup_book(tmp_path, monkeypatch)
    edit_book(output, lambda book: book["Dext Update"][0].update({"Record ID": "", "Note": "keep this"}))
    before = output.read_bytes()
    with pytest.raises(ValueError, match="Missing Record ID"):
        regenerate()
    assert output.read_bytes() == before


def test_summary_uses_real_columns_and_does_not_zero_missing_fx():
    rows = _dext_update_rows([["☑", "card", "2026-07-01", "Cafe", "Meal", "description", "EUR", 122, 22, 100]])
    summary = {row[0]: row[1] for row in rows if len(row) == 2}
    for label, col in [("Total", "H"), ("Tax", "I"), ("Net", "J")]:
        formula = summary[f"Checked {label} USD"].text
        assert f"SUMIFS({col}2:{col}2" in formula
        assert 'G2:G2,"EUR"' in formula
        assert "NA()" in formula
    assert 'SUMIFS(H2:H2' in summary["Checked EUR Total"].text


def test_pipeline_preserves_original_even_with_legacy_move_config(tmp_path, monkeypatch):
    original = tmp_path / "original.jpg"
    original.write_bytes(b"unaltered photo")
    config = AppConfig(tmp_path / "text", {"processing": {"move_processed_files": True,
              "local_state_file": ".state/processed.json", "ocr_helper": "unused", "calendar_helper": "unused"},
              "matching": {"review_threshold": 50, "ready_threshold": 80}, "tax": {"rate": .22}})
    monkeypatch.setattr("receipt_calendar_matcher.pipeline.run_ocr", lambda *a: ("Cafe\n2026-07-01\nUSD 100", .99))
    monkeypatch.setattr("receipt_calendar_matcher.pipeline.fetch_calendar_events", lambda *a: [])
    pipeline = ReceiptPipeline(config)
    pipeline.process_file(original, wait_for_stable=False)
    assert original.read_bytes() == b"unaltered photo"
    with pytest.raises(ValueError, match="immutable"):
        pipeline.process_file(original, move_file=True, wait_for_stable=False)
    copied = archive_file(original, tmp_path / "text" / "copies", "Ready", date(2026, 7, 1))
    assert copied != original and copied.read_bytes() == original.read_bytes()
