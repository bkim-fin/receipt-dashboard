from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from difflib import SequenceMatcher
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from .dext import display_compare_status
from .tax import calculate_tax

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


@dataclass(frozen=True)
class CardTransaction:
    source: str
    date: str
    time: str
    merchant: str
    amount: float
    currency: str
    status: str
    approval_no: str = ""


PERSONAL_MERCHANT_KEYWORDS = [
    "아파트관리비",
    "관리비",
    "메리츠화재",
    "보험",
    "통신요금",
    "통신료",
    "sk통신",
    "kt ",
    "다이소",
    "daiso",
    "올리브영",
    "뉴코아아울렛",
    "the body shop",
    "miniso",
    "pop mart",
    "삼성전자",
    "구글플레이",
    "google play",
]

REIMBURSEMENT_HINTS = [
    "우버",
    "uber",
    "taxi",
    "taxime",
    "transit",
    "지하철",
    "버스",
    "agoda",
    "hotel",
    "hostel",
    "wizz air",
    "flight",
    "flix",
    "omio",
    "viator",
    "restaurant",
    "ristorante",
    "caffe",
    "cafe",
    "coffee",
    "bakery",
    "kitchen",
    "bar ",
    "pasticceria",
    "뚜레쥬르",
    "스타벅스",
    "genspakr",
    "genspark",
    "renaissance",
]

TRAVEL_INSURANCE_KEYWORDS = [
    "화재해상보험",
    "여행자보험",
    "여행자 보험",
    "travel insurance",
]

TELECOM_KEYWORDS = [
    "통신요금",
    "통신료",
    "sk통신",
    "kt ",
]

VIRTUAL_CALL_KEYWORDS = [
    "teams",
    "microsoft teams",
    "zoom",
    "google meet",
    "webex",
    "virtual call",
    "online call",
    "weekly call",
    "whitelabel call",
    "broker call",
    "leverage",
    "webinar",
]


def load_card_transactions(card_folder: Path, month: str) -> list[CardTransaction]:
    if not card_folder.exists():
        return []
    transactions: list[CardTransaction] = []
    for path in sorted(card_folder.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        lower = path.name.lower()
        if "일시불" in path.name and lower.endswith(".xlsx"):
            transactions.extend(_parse_samsung_domestic(path))
        elif "해외승인" in path.name and lower.endswith(".xlsx"):
            transactions.extend(_parse_samsung_overseas(path))
        elif lower.endswith(".xls"):
            transactions.extend(_parse_kb_xls(path))
    # Overlapping downloads must not produce repeated rows for the same approval.
    result, seen = [], set()
    for txn in transactions:
        if not txn.date.startswith(month):
            continue
        key = transaction_id(txn)
        if txn.approval_no and key in seen:
            continue
        seen.add(key)
        result.append(txn)
    return result


def transaction_id(txn: CardTransaction) -> str:
    identity = [txn.source, txn.date, txn.currency, format(txn.amount, ".15g"), txn.status]
    identity += [txn.approval_no] if txn.approval_no else [txn.time, txn.merchant]
    return "card:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def compare_cards_to_receipts(
    transactions: list[CardTransaction],
    receipt_rows: list[dict],
    tax_rate: float,
    business_travel_dates: set[str] | None = None,
) -> list[list]:
    rows = []
    business_travel_dates = business_travel_dates or set()
    # Resolve the whole bipartite graph, not the first matching row in input order.
    # Conflicts are left for review; an earlier transaction never steals a receipt.
    candidates = [_candidate_receipts(txn, receipt_rows) if not _is_excluded_transaction(txn) else []
                  for txn in transactions]
    use_counts = Counter(_receipt_key(row) for group in candidates for row in group)
    for txn, group in zip(transactions, candidates):
        matched = group[0] if len(group) == 1 and use_counts[_receipt_key(group[0])] == 1 else None
        compare_status, risk, reason = _classify(txn, matched, business_travel_dates)
        if group and matched is None:
            compare_status, risk, reason = "already_in_needs_review", "High", "Ambiguous receipt match; one-to-one assignment required"
        elif matched and compare_status == "already_in_dext_ready" and (
            txn.currency != matched.get("Currency") or not matched.get("_merchant")
        ):
            compare_status, risk, reason = "already_in_needs_review", "Medium", "Amount/date candidate; merchant or FX verification required"
        elif not group and not _is_excluded_transaction(txn) and any(_amount_candidate(txn, row) for row in receipt_rows):
            compare_status, risk, reason = "already_in_needs_review", "High", "Amount/date agree but merchant conflicts; verify receipt"
        total_amount, tax_amount = calculate_tax(txn.amount, tax_rate)
        rows.append([
            txn.source,
            txn.date,
            txn.time,
            txn.merchant,
            matched.get("Class", "") if matched else _class_for_merchant(txn.merchant),
            matched.get("Description", "") if matched else _description_for_merchant(txn.merchant),
            txn.currency,
            total_amount if total_amount is not None else "",
            tax_amount if tax_amount is not None else "",
            txn.amount,
            matched.get("Receipt", "") if matched else "",
            matched.get("_sheet", "") if matched else "",
            matched.get("Calendar Match", "") if matched else "",
            display_compare_status(compare_status),
            risk,
            reason,
        ])
    return rows


def _parse_samsung_domestic(path: Path) -> list[CardTransaction]:
    rows = _xlsx_rows(path)
    transactions = []
    for row in rows[1:]:
        if len(row) < 10:
            continue
        transactions.append(CardTransaction(
            source="Samsung domestic",
            date=_normal_date(row[2]),
            time=row[3],
            merchant=row[4],
            amount=_money(row[5]),
            currency="KRW",
            status=row[9],
            approval_no=row[8],
        ))
    return transactions


def _parse_samsung_overseas(path: Path) -> list[CardTransaction]:
    rows = _xlsx_rows(path)
    transactions = []
    for row in rows[1:]:
        if len(row) < 11:
            continue
        transactions.append(_samsung_overseas_transaction_from_row(row))
    return transactions


def _samsung_overseas_transaction_from_row(row: list[str]) -> CardTransaction:
    local_amount = _money(row[8])
    local_currency = _normal_currency(row[9])
    return CardTransaction(
        source="Samsung overseas",
        date=_normal_date(row[3]),
        time=row[4],
        merchant=row[6],
        amount=local_amount or _money(row[7]),
        currency=local_currency or "USD",
        status=row[1],
        approval_no=row[10],
    )


def _parse_kb_xls(path: Path) -> list[CardTransaction]:
    with tempfile.TemporaryDirectory(prefix="receipt-card-") as temp_dir:
        temp_path = Path(temp_dir)
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "csv", "--outdir", str(temp_path), str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
        csv_path = temp_path / f"{path.stem}.csv"
        with csv_path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
    try:
        header_index = next(index for index, row in enumerate(rows) if row and row[0] == "이용일")
    except StopIteration:
        return []
    transactions = []
    for row in rows[header_index + 1:]:
        if len(row) < 14 or not re.match(r"^20\d{2}-\d{2}-\d{2}$", row[0]):
            continue
        krw = _money(row[5])
        foreign = _money(row[6])
        foreign_currency = _currency_from_amount_header(rows[header_index][6])
        transactions.append(CardTransaction(
            source="KB card",
            date=row[0],
            time=row[1],
            merchant=row[4],
            amount=foreign if foreign else krw,
            currency=foreign_currency if foreign else "KRW",
            status=row[11],
            approval_no=row[13],
        ))
    return transactions


def _xlsx_rows(path: Path, sheet: str = "xl/worksheets/sheet2.xml") -> list[list[str]]:
    with ZipFile(path) as archive:
        shared = []
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
        for item in root.findall("a:si", NS):
            shared.append("".join((text.text or "") for text in item.findall(".//a:t", NS)))
        root = ET.fromstring(archive.read(sheet))
        rows = []
        for row in root.findall(".//a:row", NS):
            values = []
            for cell in row.findall("a:c", NS):
                value = cell.find("a:v", NS)
                text = "" if value is None else value.text or ""
                if cell.attrib.get("t") == "s" and text:
                    text = shared[int(text)]
                values.append(text.strip())
            rows.append(values)
        return rows


def _is_excluded_transaction(txn: CardTransaction) -> bool:
    return (txn.amount <= 0 or "가승인" in txn.merchant or "취소" in txn.status
            or any(word in txn.merchant.lower() for word in VIRTUAL_CALL_KEYWORDS))


def _receipt_key(row: dict) -> str:
    return str(row.get("_receipt_id") or row.get("Receipt") or id(row))


def _amount_candidate(txn: CardTransaction, row: dict) -> bool:
    if row.get("Date") != txn.date or row.get("Currency") != txn.currency:
        return False
    try:
        return row.get("Net") not in (None, "") and abs(float(row["Net"]) - txn.amount) < 0.005
    except (ValueError, TypeError):
        return False


def _merchant_agrees(txn: CardTransaction, row: dict) -> bool:
    merchant = row.get("_merchant")
    if not merchant:
        return True  # still provisional, never Confirmed from amount alone
    def normalize(value):
        value = re.sub(r"[^\w]", "", str(value).casefold()).replace("_", "")
        return value.replace("우버", "uber").replace("스타벅스", "starbucks")
    left, right = normalize(txn.merchant), normalize(merchant)
    return bool(left and right) and (left == right or
        (min(len(left), len(right)) >= 3 and (left in right or right in left)) or
        SequenceMatcher(None, left, right).ratio() >= 0.8)


def _candidate_receipts(txn: CardTransaction, rows: list[dict]) -> list[dict]:
    exact = [row for row in rows if _amount_candidate(txn, row) and _merchant_agrees(txn, row)]
    candidates = exact or _foreign_uber_candidates(txn, rows)
    return list({_receipt_key(row): row for row in candidates}.values())


def _match_receipt(txn: CardTransaction, receipt_rows: list[dict]) -> dict | None:
    candidates = _candidate_receipts(txn, receipt_rows)
    return candidates[0] if len(candidates) == 1 else None


def _match_foreign_uber_receipt(txn: CardTransaction, receipt_rows: list[dict]) -> dict | None:
    candidates = _foreign_uber_candidates(txn, receipt_rows)
    return candidates[0] if len(candidates) == 1 else None


def _foreign_uber_candidates(txn: CardTransaction, receipt_rows: list[dict]) -> list[dict]:
    if txn.currency != "USD" or "uber" not in txn.merchant.lower():
        return []
    candidates = []
    for row in receipt_rows:
        if row.get("Date") != txn.date:
            continue
        if row.get("Currency") != "HKD":
            continue
        if not _row_looks_like_uber(row):
            continue
        try:
            net_amount = float(row.get("Net") or 0)
        except ValueError:
            continue
        if txn.amount <= 0:
            continue
        implied_rate = net_amount / txn.amount
        if 6.5 <= implied_rate <= 8.8:
            candidates.append(row)
    return candidates


def _row_looks_like_uber(row: dict) -> bool:
    haystack = " ".join(str(row.get(key, "")) for key in ["Receipt", "Description", "Class"]).lower()
    return "uber" in haystack or "우버" in haystack


def _classify(txn: CardTransaction, matched: dict | None, business_travel_dates: set[str] | None = None) -> tuple[str, str, str]:
    merchant = txn.merchant.lower()
    business_travel_dates = business_travel_dates or set()
    if _is_uber_preauth_or_reversal(txn):
        return "preauth_or_reversal", "None", "Uber preauthorization/reversal; not a Dext item"
    if txn.amount <= 0 or "가승인" in txn.merchant or "취소" in txn.status:
        return "excluded_preauth_or_cancel", "None", "Preauth/cancel/reversal"
    if any(keyword in merchant for keyword in VIRTUAL_CALL_KEYWORDS):
        return "excluded_virtual_call", "None", "Virtual call or online meeting; no reimbursement expense"
    if matched:
        sheet = matched.get("_sheet", "")
        if _needs_original_pdf(txn, matched):
            return (
                "pdf_needed",
                "High",
                "Gmail text receipt matched; download original Uber PDF for Dext attachment",
            )
        return (
            "already_in_dext_ready" if sheet == "Dext_Ready" else "already_in_needs_review",
            "None",
            "Matched receipt OCR output",
        )
    if _is_large_telecom_charge(txn):
        return "needs_manual_review", "Medium", "Telecom charge over 30000 KRW; review business use"
    if _is_company_expense_merchant(txn):
        return "missing_receipt_candidate", "High", "Company expense merchant; receipt needed"
    if _is_travel_insurance(txn):
        return "missing_receipt_candidate", "High", "Travel insurance company expense; receipt needed"
    if any(keyword in merchant for keyword in PERSONAL_MERCHANT_KEYWORDS):
        return "likely_personal", "Low", "Likely personal or recurring item"
    if _is_overseas_business_travel_expense(txn, business_travel_dates):
        return "missing_receipt_candidate", "High", "Foreign card expense on overseas business trip date; receipt needed"
    if any(keyword in merchant for keyword in REIMBURSEMENT_HINTS):
        return "missing_receipt_candidate", "High", "Expense-like card transaction without receipt match"
    return "needs_manual_decision", "Medium", "No receipt match; needs business/personal decision"


def _class_for_merchant(merchant: str) -> str:
    text = merchant.lower()
    if text.strip()=="grab": return "Transportation"
    if any(keyword in text for keyword in ["uber", "우버", "taxi", "taxime", "transit", "지하철", "버스"]):
        return "Transportation"
    if any(keyword in text for keyword in ["restaurant", "ristorante", "cafe", "caffe", "bakery", "kitchen", "스타벅스", "뚜레쥬르"]):
        return "Work Meal"
    if any(keyword in text for keyword in ["hotel", "hostel", "agoda", "flight", "wizz", "flix", "omio", "viator", "renaissance"]):
        return "Travel"
    if any(keyword in text for keyword in TRAVEL_INSURANCE_KEYWORDS):
        return "Travel"
    if "genspakr" in text or "genspark" in text:
        return "Software"
    return "Other"


def _is_uber_preauth_or_reversal(txn: CardTransaction) -> bool:
    merchant = txn.merchant.lower()
    return ("uber" in merchant or "우버" in merchant) and (txn.amount <= 0 or "가승인" in txn.merchant or "취소" in txn.status)


def _is_large_telecom_charge(txn: CardTransaction) -> bool:
    merchant = txn.merchant.lower()
    return txn.currency == "KRW" and txn.amount >= 30000 and any(keyword in merchant for keyword in TELECOM_KEYWORDS)


def _is_company_expense_merchant(txn: CardTransaction) -> bool:
    merchant = txn.merchant.lower()
    return "genspakr" in merchant or "genspark" in merchant


def _is_travel_insurance(txn: CardTransaction) -> bool:
    merchant = txn.merchant.lower()
    return any(keyword in merchant for keyword in TRAVEL_INSURANCE_KEYWORDS)


def _is_overseas_business_travel_expense(txn: CardTransaction, business_travel_dates: set[str]) -> bool:
    if txn.date not in business_travel_dates:
        return False
    if txn.currency == "KRW":
        return False
    return True


def _needs_original_pdf(txn: CardTransaction, matched: dict) -> bool:
    receipt_name = str(matched.get("Receipt", "")).lower()
    merchant = txn.merchant.lower()
    description = str(matched.get("Description", "")).lower()
    return receipt_name.endswith(".txt") and (
        "uber" in merchant
        or "우버" in merchant
        or "uber" in receipt_name
        or "uber" in description
    )


def _description_for_merchant(merchant: str) -> str:
    class_name = _class_for_merchant(merchant)
    if class_name == "Transportation":
        return "Business transportation"
    if class_name == "Work Meal":
        return "Business meal"
    if class_name == "Travel":
        return "Business travel"
    return merchant or "Business expense"


def _normal_date(value: str) -> str:
    value = value.strip()
    if "." in value:
        return datetime.strptime(value, "%Y.%m.%d").strftime("%Y-%m-%d")
    return value


def _money(value: str) -> float:
    text = str(value).replace(",", "").strip()
    if not text:
        return 0.0
    return float(text)


def _normal_currency(value: str) -> str:
    text = str(value).strip().upper()
    replacements = {
        "$": "USD",
        "US$": "USD",
        "HK$": "HKD",
        "€": "EUR",
        "¥": "JPY",
        "￥": "JPY",
    }
    return replacements.get(text, text)


def _currency_from_amount_header(header: str) -> str:
    text = str(header).upper()
    if "(HKD)" in text or "(HK$)" in text:
        return "HKD"
    if "(EUR)" in text or "(€)" in text:
        return "EUR"
    if "(JPY)" in text or "(¥)" in text or "(￥)" in text:
        return "JPY"
    if "(USD)" in text or "($)" in text or "(US$)" in text:
        return "USD"
    return "USD"
