"""Deterministic, header-validated card import. Unknown layouts never become zero rows."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import re
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

from .card_compare import CardTransaction

PARSER_VERSION = "collection-1"


class ImportIssue(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass
class ParsedTransaction:
    transaction: CardTransaction
    amount_text: str
    row_number: int
    account: str = ""


def _header(value):
    return re.sub(r"\s+", "", str(value)).casefold()


def _number(value: str) -> Decimal:
    text = re.sub(r"[,\s]", "", str(value))
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        result = Decimal(text)
    except InvalidOperation as error:
        raise ImportIssue("invalid_amount", "Missing or invalid amount; file retained for review") from error
    if not result.is_finite():
        raise ImportIssue("invalid_amount", "Non-finite amount")
    return result


def _date(value: str) -> str:
    text = str(value).strip()
    for pattern in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            pass
    raise ImportIssue("invalid_date", "Unrecognized transaction date")


def _xlsx_grids(path: Path):
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ["".join(t.text or "" for t in item.findall(".//a:t", ns))
                      for item in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        for name in archive.namelist():
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                continue
            grid = []
            for row in ET.fromstring(archive.read(name)).findall("a:sheetData/a:row", ns):
                values = []
                for cell in row.findall("a:c", ns):
                    index = 0
                    for letter in re.sub(r"\d", "", cell.attrib["r"]):
                        index = index * 26 + ord(letter) - 64
                    while len(values) < index:
                        values.append("")
                    if cell.find("a:f", ns) is not None:
                        # Do not trust stale cached formula results in card data.
                        values[index - 1] = "<formula>"
                        continue
                    item = cell.find("a:v", ns)
                    value = item.text or "" if item is not None else ""
                    if cell.get("t") == "s":
                        value = shared[int(value)] if value else ""
                    elif cell.get("t") == "inlineStr":
                        value = "".join(t.text or "" for t in cell.findall(".//a:t", ns))
                    values[index - 1] = value.strip()
                grid.append(values)
            yield grid


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None
    def handle_starttag(self, tag, attrs):
        if tag == "tr": self.row = []
        elif tag in {"td", "th"} and self.row is not None: self.cell = []
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append("".join(self.cell).strip()); self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row); self.row = None


def _text(payload):
    for encoding in ("utf-8-sig", "cp949"):
        try: return payload.decode(encoding)
        except UnicodeDecodeError: pass
    raise ImportIssue("unknown_encoding", "Unsupported statement encoding")


def parse_statement(path: Path, issuer: str):
    if issuer not in {"samsung", "kb", "shinhan"}:
        raise ImportIssue("unknown_issuer", "Unsupported card issuer")
    suffix = path.suffix.lower()
    payload = path.read_bytes()
    try:
        if payload.startswith(b"PK") and suffix == ".xlsx":
            grids = list(_xlsx_grids(path))
        elif suffix in {".html", ".htm"} or (suffix == ".xls" and payload.lstrip().startswith(b"<")):
            html = _text(payload)
            parser = _Tables(); parser.feed(html)
            grids = [parser.rows]
            if not any(any(_header(c) in {"승인일자", "이용일"} for c in row) for row in parser.rows):
                code = "needs_unlock" if re.search(r"보안|암호|비밀번호|inisafe|touchen|nprotect|xecure", html, re.I) else "unsupported_format"
                raise ImportIssue(code, "HTML has no recognized transaction table; original preserved")
        elif suffix == ".csv":
            grids = [list(csv.reader(_text(payload).splitlines()))]
        elif suffix == ".xls" and issuer == "kb":
            with tempfile.TemporaryDirectory(prefix="receipt-import-") as folder:
                temp = Path(folder)
                subprocess.run(["soffice", "-env:UserInstallation=" + (temp / "profile").as_uri(),
                                "--headless", "--convert-to", "csv", "--outdir", folder, str(path)],
                               check=True, capture_output=True, timeout=60)
                grids = [list(csv.reader((temp / (path.stem + ".csv")).read_text(encoding="utf-8").splitlines()))]
        elif payload.startswith(bytes.fromhex("D0CF11E0")) and suffix == ".xlsx":
            raise ImportIssue("needs_unlock", "Encrypted Office workbook; original preserved")
        else:
            raise ImportIssue("unsupported_format", "Statement format needs a verified parser; original preserved")
    except (BadZipFile, ET.ParseError, OSError, subprocess.SubprocessError) as error:
        raise ImportIssue("read_failed", "Could not read statement; original preserved") from error

    if issuer == "shinhan":
        return _shinhan(grids)
    result, recognized = [], False
    for grid in grids:
        for start, header in enumerate(grid):
            h = {_header(value): i for i, value in enumerate(header)}
            if issuer == "samsung" and {"승인일자", "가맹점명", "승인번호"} <= h.keys():
                mode = "overseas" if "승인금액(usd)" in h else "domestic" if "승인금액(원)" in h else None
            elif issuer == "kb" and {"이용일", "이용하신곳", "국내이용금액(원)", "승인번호"} <= h.keys():
                mode = "kb"
            else:
                continue
            if mode is None: continue
            recognized = True
            def get(row, key):
                index = h.get(_header(key))
                return row[index].strip() if index is not None and index < len(row) else ""
            for row_number, row in enumerate(grid[start + 1:], start + 2):
                if not any(str(x).strip() for x in row): continue
                raw_date = get(row, "이용일" if mode == "kb" else "승인일자")
                # Known footers are not transactions; any other nonempty row must parse or fail the whole file.
                if not raw_date and any(_header(c) in {"합계", "총합계", "이용금액합계"} for c in row): continue
                tx_date = _date(raw_date)
                if mode == "domestic":
                    amount, currency = _number(get(row, "승인금액(원)")), "KRW"
                    merchant, clock, status = get(row, "가맹점명"), get(row, "승인시각"), get(row, "취소여부")
                    label, account = "Samsung domestic", get(row, "카드번호")
                elif mode == "overseas":
                    local = get(row, "현지이용금액")
                    amount = _number(local if local else get(row, "승인금액(USD)"))
                    currency = get(row, "현지거래통화").upper() if local else "USD"
                    merchant, clock, status = get(row, "가맹점명"), get(row, "승인시각"), get(row, "취소구분")
                    label, account = "Samsung overseas", get(row, "카드번호")
                else:
                    foreign_column = next((key for key in h if key.startswith("해외이용금액")), "")
                    foreign_text = get(row, foreign_column)
                    foreign = _number(foreign_text) if foreign_text else Decimal(0)
                    currency = "KRW"
                    if foreign:
                        found = re.search(r"\((usd|hkd|eur|jpy|try|gbp|\$)\)", foreign_column)
                        currency = (found[1].upper().replace("$", "USD")) if found else ""
                    amount = foreign if foreign else _number(get(row, "국내이용금액(원)"))
                    merchant, clock, status = get(row, "이용하신곳"), get(row, "이용시간"), get(row, "상태")
                    label, account = "KB card", get(row, "이용카드명")
                if not re.fullmatch(r"[A-Z]{3}", currency) or not merchant:
                    raise ImportIssue("missing_fields", "Missing merchant/currency; no transactions committed")
                result.append(ParsedTransaction(CardTransaction(label, tx_date, clock, merchant, float(amount), currency,
                                                               status, get(row, "승인번호")), format(amount, "f"), row_number, account))
            break
    if not recognized or not result:
        raise ImportIssue("unsupported_or_empty", "No verified transaction rows; not marked complete")
    return result


def _shinhan(grids):
    """Validate PAY exports against their KRW footer before using local currency."""
    header = "거래일 카드구분 이용카드 가맹점명 업종 승인번호 금액 매입구분 이용구분 거래통화 최초결제일자 해외이용금액 취소상태".split()
    if len(grids) != 1 or not grids[0] or [v.strip() for v in grids[0][0]] != header:
        raise ImportIssue("unsupported_format", "Unrecognized Shinhan PAY header")
    rows, total, count = [], Decimal(0), 0
    footer = False
    for index, row in enumerate(grids[0][1:], 2):
        if not any(row):
            continue
        if footer and row[0].startswith("* 표시된 총 합계 금액") and not any(row[1:]):
            continue
        if footer or len(row) != len(header):
            raise ImportIssue("invalid_row", "Unexpected Shinhan PAY row")
        match = re.fullmatch(r"총\s*(\d+)건", row[3])
        if match and not row[0]:
            if int(match[1]) != count or total != _number(row[6]):
                raise ImportIssue("total_mismatch", "Check Shinhan PAY count and KRW total")
            footer = True
            continue
        try:
            dt = datetime.strptime(row[0], "%Y.%m.%d %H:%M")
        except ValueError as exc:
            raise ImportIssue("invalid_date", "Invalid Shinhan date") from exc
        count += 1
        krw = _number(row[6])
        if row[12] == "취소" and row[7] in ("승인취소", "거래취소") and krw <= 0:
            continue  # Already reflected in footer. Retained in immutable statement.
        if row[12] or row[7] not in ("승인", "결제확정") or not row[3] or krw <= 0:
            raise ImportIssue("unknown_status", "Check Shinhan payment status")
        total += krw
        currency = row[9].strip().upper()
        if bool(currency) != bool(row[11]) or (currency and not re.fullmatch("[A-Z]{3}", currency)):
            raise ImportIssue("missing_fields", "Check foreign amount and currency")
        amount = _number(row[11]) if currency else krw
        if amount <= 0:
            raise ImportIssue("invalid_amount", "Invalid Shinhan amount")
        txn = CardTransaction("Shinhan card", dt.date().isoformat(), dt.strftime("%H:%M"),
                              row[3], float(amount), currency or "KRW", row[7], row[5])
        rows.append(ParsedTransaction(txn, format(amount, "f"), index, row[2]))
    if not footer or not rows:
        raise ImportIssue("unsupported_or_empty", "Missing Shinhan PAY total or charges")
    return rows
