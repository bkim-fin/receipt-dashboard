from receipt_calendar_matcher.card_compare import (
    CardTransaction,
    _currency_from_amount_header,
    _samsung_overseas_transaction_from_row,
    compare_cards_to_receipts,
)


def test_card_compare_uses_total_tax_net_order():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-06-01",
                time="12:00",
                merchant="스타벅스",
                amount=100.0,
                currency="EUR",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][7:10] == [122.0, 22.0, 100.0]


def test_card_compare_excludes_teams_call_transactions():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung overseas",
                date="2026-06-03",
                time="09:00",
                merchant="Microsoft Teams call",
                amount=12.0,
                currency="USD",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][13] == "Excluded"
    assert rows[0][14] == "None"
    assert "Virtual call" in rows[0][15]


def test_card_compare_marks_uber_text_receipts_as_pdf_needed():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-06-25",
                time="23:13",
                merchant="우버택시",
                amount=30300.0,
                currency="KRW",
                status="-",
            )
        ],
        receipt_rows=[
            {
                "Receipt": "uber_2026-06-25_2237_30300.txt",
                "Date": "2026-06-25",
                "Class": "Transportation",
                "Description": "Uber ride - business travel",
                "Currency": "KRW",
                "Net": 30300.0,
                "_sheet": "Needs_Review",
            }
        ],
        tax_rate=0.22,
    )

    assert rows[0][10] == "uber_2026-06-25_2237_30300.txt"
    assert rows[0][13] == "PDF Needed"
    assert "download original Uber PDF" in rows[0][15]


def test_card_compare_matches_overseas_uber_card_to_hkd_pdf_receipt():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung overseas",
                date="2026-06-25",
                time="15:14",
                merchant="UBER",
                amount=40.81,
                currency="USD",
                status="-",
            )
        ],
        receipt_rows=[
            {
                "Receipt": "receipt_6d127f22.pdf",
                "Date": "2026-06-25",
                "Class": "Transportation",
                "Description": "Uber ride - business travel",
                "Currency": "HKD",
                "Net": 319.94,
                "_sheet": "Needs_Review",
            }
        ],
        tax_rate=0.22,
    )

    assert rows[0][10] == "receipt_6d127f22.pdf"
    assert rows[0][11] == "Needs_Review"
    assert rows[0][13] == "Review"


def test_samsung_overseas_parser_keeps_local_currency_and_amount():
    txn = _samsung_overseas_transaction_from_row([
        "379183******619",
        "",
        "본인",
        "2026.06.25",
        "15:14:20",
        "택시요금-TAXICABS AND LIMOUSINES",
        "UBER",
        "40.81",
        "319.94",
        "HKD",
        "163854",
    ])

    assert txn.amount == 319.94
    assert txn.currency == "HKD"


def test_card_amount_header_currency_detection_keeps_non_usd_codes():
    assert _currency_from_amount_header("해외이용금액\n(HKD)") == "HKD"
    assert _currency_from_amount_header("해외이용금액\n(EUR)") == "EUR"
    assert _currency_from_amount_header("해외이용금액\n(JPY)") == "JPY"
    assert _currency_from_amount_header("해외이용금액\n($)") == "USD"


def test_card_compare_marks_uber_preauth_as_dark_grey_preauth():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-06-01",
                time="18:51",
                merchant="우버택시_가승인",
                amount=45000.0,
                currency="KRW",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][13] == "Preauth"
    assert rows[0][14] == "None"


def test_card_compare_marks_large_telecom_as_review():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-06-20",
                time="12:00",
                merchant="통신요금",
                amount=35000.0,
                currency="KRW",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][13] == "Review"
    assert "Telecom charge over 30000 KRW" in rows[0][15]


def test_card_compare_marks_genspakr_as_missing_receipt_candidate():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung overseas",
                date="2026-06-20",
                time="12:00",
                merchant="GENSPARK.AI",
                amount=20.0,
                currency="USD",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][4] == "Software"
    assert rows[0][13] == "Missing"
    assert "Company expense merchant" in rows[0][15]


def test_card_compare_marks_fire_marine_insurance_as_missing_receipt_candidate():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-07-15",
                time="08:48",
                merchant="메리츠화재해상보험㈜",
                amount=33330.0,
                currency="KRW",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][4] == "Travel"
    assert rows[0][13] == "Missing"
    assert "Travel insurance" in rows[0][15]


def test_card_compare_marks_foreign_expense_on_business_trip_as_missing():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="KB card",
                date="2026-06-25",
                time="10:12",
                merchant="RENAISSANCE HARBOUR VI",
                amount=45.79,
                currency="USD",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
        business_travel_dates={"2026-06-25"},
    )

    assert rows[0][4] == "Travel"
    assert rows[0][13] == "Missing"
    assert "overseas business trip" in rows[0][15]


def test_card_compare_excludes_pop_mart_as_personal():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="KB card",
                date="2026-06-25",
                time="15:20",
                merchant="Pop Mart Hong Kong Lim",
                amount=20.68,
                currency="USD",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
        business_travel_dates={"2026-06-25"},
    )

    assert rows[0][13] == "Personal"
    assert rows[0][14] == "Low"


def test_card_compare_excludes_daiso_as_personal():
    rows = compare_cards_to_receipts(
        [
            CardTransaction(
                source="Samsung domestic",
                date="2026-06-20",
                time="12:00",
                merchant="다이소 강남점",
                amount=8000.0,
                currency="KRW",
                status="-",
            )
        ],
        receipt_rows=[],
        tax_rate=0.22,
    )

    assert rows[0][13] == "Personal"
    assert rows[0][14] == "Low"
