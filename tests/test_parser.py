from datetime import date, time

from receipt_calendar_matcher.parser import parse_receipt
from receipt_calendar_matcher.files import iter_supported_files


def test_parse_basic_receipt():
    text = """
    Pret A Manger
    2026-06-14 13:45
    Visa ****1234
    Total $12.30
    """

    fields = parse_receipt(text)

    assert fields.receipt_date == date(2026, 6, 14)
    assert fields.receipt_time == time(13, 45)
    assert fields.merchant == "Pret A Manger"
    assert fields.card_name.lower() == "visa"
    assert fields.amount == 12.30
    assert fields.currency == "USD"


def test_parse_review_when_missing_amount():
    fields = parse_receipt("Merchant\n2026-06-14")

    assert "missing_amount" in fields.issues


def test_parse_ignores_pos_as_currency_code():
    text = """
    STARBUCKS
    2026-06-09 11:37
    POS 1
    Total ₩5,500
    """

    fields = parse_receipt(text)

    assert fields.amount == 5500.0
    assert fields.currency == "KRW"


def test_parse_accepts_valid_currency_code():
    fields = parse_receipt("Cafe\n2026-06-09\nTotal USD 12.30")

    assert fields.amount == 12.30
    assert fields.currency == "USD"


def test_parse_korean_receipt_amount_without_total_label():
    text = """
    F: 04-0030
    000-00-00000 Tel :02)0000-0000
    POS:04-050305390
    2026/06/01 10:53
    6,500
    6,500
    5,909
    591
    6,500
    123456**********
    """

    fields = parse_receipt(text)

    assert fields.amount == 6500.0
    assert fields.currency == "KRW"


def test_parse_korean_receipt_amount_with_spaced_comma():
    text = """
    STARBUCKS®
    T: 0000-0000
    000-00-00000
    [DH ##9545 POS 01]
    2026-06-09 08:54:49
    6, 900
    1,700
    4, 700
    27,400
    27,
    400
    (2,490)
    27,400
    www. starbucks. co. kr
    """

    fields = parse_receipt(text)

    assert fields.amount == 27400.0
    assert fields.currency == "KRW"


def test_parse_korean_receipt_amount_with_dot_thousands_separator():
    text = """
    KYOBO E81
    A: 000-00-00000
    www.kyobobook.co.kr
    [EFN] 2026-06-06 18:41:02
    25,000
    20,000
    95.000
    95,000
    """

    fields = parse_receipt(text)

    assert fields.amount == 95000.0
    assert fields.currency == "KRW"


def test_parse_korean_receipt_currency_from_seoul_phone_number():
    text = """
    LINIS
    TO GO
    0000000000 Tel :02-000-0000
    [8 8] 2026-06-17 18:02:21 POS:01
    11.000
    10,000
    1,000
    11,000
    """

    fields = parse_receipt(text)

    assert fields.amount == 11000.0
    assert fields.currency == "KRW"


def test_parse_amount_with_currency_code_suffix():
    text = """
    Authorization confirmation
    Authorization amount
    53.87 HKD
    6.87 USD
    Authorization date(Y/M/D)
    2026/06/25
    UBER
    """

    fields = parse_receipt(text)

    assert fields.amount == 53.87
    assert fields.currency == "HKD"


def test_parse_uber_pdf_prefers_dominant_hk_currency_over_krw_fee():
    text = """
    Uber
    @ Uber One
    ₩2,856
    2026. 6. 25.
    HK$263.94
    HK$30.00
    HK$26.00
    HK$319.94
    UberX
    Example Airport Terminal
    """

    fields = parse_receipt(text)

    assert fields.amount == 319.94
    assert fields.currency == "HKD"


def test_iter_supported_files_recursive(tmp_path):
    nested = tmp_path / "2026-06" / "uber"
    nested.mkdir(parents=True)
    receipt = nested / "receipt.pdf"
    receipt.write_text("x")
    (tmp_path / ".DS_Store").write_text("x")

    files = iter_supported_files(tmp_path, [".pdf"], recursive=True)

    assert files == [receipt]
