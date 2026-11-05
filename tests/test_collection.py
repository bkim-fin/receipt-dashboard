from email.message import EmailMessage
from email import policy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from receipt_calendar_matcher.card_import import parse_statement, ImportIssue
from receipt_calendar_matcher.collection import Collection
from receipt_calendar_matcher.xlsx_writer import write_workbook, SheetSpec


HEADER = ["카드번호", "본인가족구분", "승인일자", "승인시각", "가맹점명", "승인금액(원)",
          "일시불할부구분", "할부개월", "승인번호", "취소여부"]


def card(path, rows=None):
    if rows is None:
        rows = [["1234****5678", "본인", "2026.07.31", "12:30", "Coffee", "10000", "일시불", "", "12345", ""]]
    write_workbook(path, [SheetSpec("Transactions", HEADER, rows)])
    os.utime(path, (1, 1))
    return path


def mail(payload=None, filename="transactions.xlsx", subject="[삼성카드] 이용내역", sender="cardweb@samsungcard.com", authenticated=True):
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = sender
    message["To"] = "receipts@example.com"
    message["Date"] = "Thu, 5 Nov 2026 09:00:00 +0900"
    message["Subject"] = subject
    if authenticated:
        message["Authentication-Results"] = "mx.google.com; dmarc=pass header.from=samsungcard.com"
    message.set_content("Your statement is attached.")
    if payload is not None:
        message.add_attachment(payload, maintype="application", subtype="octet-stream", filename=filename)
    return message.as_bytes()


@pytest.fixture(autouse=True)
def receipts_account(monkeypatch):
    monkeypatch.setenv("RECEIPT_GMAIL_ACCOUNT", "receipts@example.com")


@pytest.fixture
def collection(tmp_path):
    obj = Collection(tmp_path / "text")
    yield obj
    obj.close()


def test_repeated_and_renamed_statement_is_idempotent(collection, tmp_path):
    source = card(tmp_path / "a.xlsx")
    before = source.read_bytes()
    result = collection.import_statement(source, "samsung")
    assert result["new_transactions"] == 1
    source2 = tmp_path / "renamed.xlsx"; source2.write_bytes(before)
    assert collection.import_statement(source2, "samsung")["new_transactions"] == 0
    assert collection.db.execute("select count(*) from transactions").fetchone()[0] == 1
    assert collection.db.execute("select count(*) from origins").fetchone()[0] == 2
    assert source.read_bytes() == before


def test_overlapping_statements_keep_all_provenance_without_double_count(collection, tmp_path):
    one = ["card", "본인", "2026.07.31", "12:30", "Coffee", "10000", "일시불", "", "12345", ""]
    two = ["card", "본인", "2026.08.01", "13:30", "Lunch", "15000", "일시불", "", "12346", ""]
    collection.import_statement(card(tmp_path / "one.xlsx", [one]), "samsung")
    assert collection.import_statement(card(tmp_path / "two.xlsx", [one, two]), "samsung")["new_transactions"] == 1
    assert collection.db.execute("select count(*) from transaction_sources").fetchone()[0] == 3
    assert len(collection.transactions_for_month("2026-07")) == 1
    assert len(collection.transactions_for_month("2026-08")) == 1


def test_unknown_format_is_pending_not_zero_success(collection, tmp_path):
    source = tmp_path / "statement.pdf"; source.write_bytes(b"%PDF unrecognized statement")
    result = collection.import_statement(source, "samsung")
    assert result["status"] == "needs_attention"
    assert collection.snapshot()["pending_sources"]
    saved = collection.db.execute("select archive_path from assets").fetchone()[0]
    assert (collection.root / saved).read_bytes() == source.read_bytes()


def test_bad_row_does_not_partially_commit_file(collection, tmp_path):
    valid = ["card", "본인", "2026.07.31", "12:30", "Coffee", "10000", "일시불", "", "12345", ""]
    broken = valid.copy(); broken[5] = "unreadable"; broken[8] = "other"
    result = collection.import_statement(card(tmp_path / "bad.xlsx", [valid, broken]), "samsung")
    assert result["status"] == "needs_attention"
    assert collection.db.execute("select count(*) from transactions").fetchone()[0] == 0


def test_same_approval_conflict_does_not_overwrite_previous(collection, tmp_path):
    valid = ["card", "본인", "2026.07.31", "12:30", "Coffee", "10000", "일시불", "", "12345", ""]
    other = valid.copy(); other[4] = "Different merchant"
    collection.import_statement(card(tmp_path / "one.xlsx", [valid]), "samsung")
    result = collection.import_statement(card(tmp_path / "two.xlsx", [other]), "samsung")
    assert result["error"] == "identity_conflict"
    assert collection.db.execute("select merchant from transactions").fetchone()[0] == "Coffee"


def test_no_approval_is_not_silently_merged(collection, tmp_path):
    row = ["card", "본인", "2026.07.31", "12:30", "Coffee", "10000", "일시불", "", "", ""]
    result = collection.import_statement(card(tmp_path / "both.xlsx", [row, row]), "samsung")
    assert result["new_transactions"] == 2
    with pytest.raises(ValueError, match="Ambiguous duplicate"):
        collection.transactions_for_month("2026-07")


def test_sparse_excel_columns_and_zero_amount_are_validated(tmp_path):
    path = card(tmp_path / "zero.xlsx", [["card", "본인", "2026.07.31", "", "Free", "0", "", "", "123", ""]])
    records = parse_statement(path, "samsung")
    assert records[0].amount_text == "0"
    assert records[0].transaction.merchant == "Free"
    assert records[0].transaction.approval_no == "123"


def test_protected_html_is_preserved_without_execution(collection, tmp_path):
    path = tmp_path / "secure.html"
    path.write_text('<html>보안메일 비밀번호<script>fetch("https://example.invalid")</script></html>')
    result = collection.import_statement(path, "samsung")
    assert result["error"] == "needs_unlock"
    assert collection.db.execute("select count(*) from transactions").fetchone()[0] == 0


def test_email_attachment_import_and_duplicate_mail(collection, tmp_path):
    source = card(tmp_path / "card.xlsx")
    raw = mail(source.read_bytes())
    result = collection.ingest_mail(raw, "gmail123")
    assert result["status"] == "imported" and result["new_transactions"] == 1
    assert collection.ingest_mail(raw, "gmail123")["status"] == "already_recorded"
    assert collection.db.execute("select count(*) from emails").fetchone()[0] == 1
    raw_path = collection.db.execute("select a.archive_path from assets a join emails e on e.raw_sha256=a.sha256").fetchone()[0]
    assert (collection.root / raw_path).read_bytes() == raw
    # The transaction month comes from the charge, not the November delivery date.
    assert collection.snapshot()["months"][0]["month"] == "2026-07"


def test_notification_mail_is_not_a_statement(collection):
    result = collection.ingest_mail(mail(subject="[삼성카드] 정보변경 사항이 반영되었습니다"), "notice")
    assert result["status"] == "ignored_notice"
    assert not collection.snapshot()["pending_sources"]


def test_mail_sender_requires_authenticated_card_domain(collection, tmp_path):
    raw = mail(card(tmp_path / "card.xlsx").read_bytes(), authenticated=False)
    assert collection.ingest_mail(raw, "untrusted")["status"] == "needs_attention"
    assert collection.db.execute("select count(*) from transactions").fetchone()[0] == 0


def test_retry_blocked_email_keeps_attachment_links(collection):
    raw = mail("<html>보안 비밀번호</html>".encode(), "secure.html")
    assert collection.ingest_mail(raw, "blocked")["status"] == "needs_attention"
    assert collection.ingest_mail(raw, "blocked", retry=True)["status"] == "needs_attention"
    assert collection.db.execute("select count(*) from mail_parts").fetchone()[0] == 1


def test_attachment_filename_cannot_escape_archive(collection, tmp_path):
    payload = card(tmp_path / "card.xlsx").read_bytes()
    assert collection.ingest_mail(mail(payload, "../../outside.xlsx"), "traversal")["status"] == "imported"
    assert not (tmp_path / "outside.xlsx").exists()


def test_photo_inventory_keeps_folder_month_separate_from_completeness(collection, tmp_path):
    drive = tmp_path / "Drive"; archive = drive / "Business_Receipts"; drop = archive / "Receipt_Drop"
    folder = drive / "2026-07"; folder.mkdir(parents=True); drop.mkdir(parents=True)
    (folder / "photo.jpg").write_bytes(b"original image")
    (folder / "duplicate.jpg").write_bytes(b"original image")
    (drop / "unassigned.jpg").write_bytes(b"unassigned image")
    config = SimpleNamespace(archive_root_folder=archive,receipt_drop_folder=drop)
    result = collection.scan(config)
    assert result["scanned_files"] == 3
    assert collection.snapshot()["months"][0]["unique_receipts"] == 1
    assert collection.snapshot()["months"][0]["complete"] is None
    assert collection.snapshot()["months"][0]["card_transactions"]["kb"] is None
    assert (folder / "photo.jpg").read_bytes() == b"original image"
    collection.scan(config)
    assert collection.db.execute("select count(*) from assets where kind='receipt'").fetchone()[0] == 2


def test_backup_is_readable_after_restart(collection, tmp_path):
    collection.import_statement(card(tmp_path / "card.xlsx"), "samsung")
    backup = collection.backup()
    import sqlite3
    connection = sqlite3.connect(backup)
    assert connection.execute("pragma integrity_check").fetchone()[0] == "ok"
    assert connection.execute("select count(*) from transactions").fetchone()[0] == 1
    connection.close()


def test_changed_archive_is_not_overwritten(collection, tmp_path):
    source = card(tmp_path / "card.xlsx")
    collection.import_statement(source, "samsung")
    path = collection.db.execute("select archive_path from assets").fetchone()[0]
    (collection.root / path).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash mismatch"):
        collection.import_statement(source, "samsung")


def test_database_transactions_feed_workbook_without_card_folder(collection, tmp_path):
    from receipt_calendar_matcher.workbook import write_monthly_workbook
    from receipt_calendar_matcher.xlsx_reader import read_workbook
    collection.import_statement(card(tmp_path / "card.xlsx"), "samsung")
    output = collection.root / "results" / "2026-07" / "book.xlsx"
    write_monthly_workbook(output, [], None, "2026-07", .22,
                           card_transactions=collection.transactions_for_month("2026-07"))
    rows=read_workbook(output)["Card_Compare"]
    assert len(rows)==1 and rows[0]["Card Net"]==10000
    assert rows[0]["Record ID"].startswith("card:")


def test_retry_cannot_replace_a_gmail_original(collection):
    original=mail(subject="information")
    collection.ingest_mail(original,"fixedid")
    with pytest.raises(ValueError,match="different original bytes"):
        collection.ingest_mail(mail(subject="changed"),"fixedid",retry=True)


def test_mail_requires_explicit_receipts_account(collection, monkeypatch):
    monkeypatch.delenv("RECEIPT_GMAIL_ACCOUNT")
    with pytest.raises(ValueError, match="Set RECEIPT_GMAIL_ACCOUNT"):
        collection.ingest_mail(mail(), "unconfigured")
    assert collection.db.execute("SELECT count(*) FROM emails").fetchone()[0] == 0


def test_mail_rejects_a_different_account(collection):
    with pytest.raises(ValueError, match="Unexpected Gmail account"):
        collection.ingest_mail(mail(), "wrongaccount", account="different@example.com")
    assert collection.db.execute("SELECT count(*) FROM emails").fetchone()[0] == 0
