"""Read workbook values, including Excel shared strings and sparse cells."""
from __future__ import annotations

import posixpath
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from .xlsx_writer import Formula

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def read_workbook(path: Path) -> dict[str, list[dict]]:
    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = ["".join(t.text or "" for t in item.findall(".//a:t", NS))
                      for item in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
        rels = {item.attrib["Id"]: item.attrib["Target"]
                for item in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))}
        result = {}
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        properties = workbook.find("a:workbookPr", NS)
        epoch = datetime(1904, 1, 1) if properties is not None and properties.get("date1904") in {"1", "true"} else datetime(1899, 12, 30)
        for sheet in workbook.findall("a:sheets/a:sheet", NS):
            target = rels[sheet.attrib[RID]]
            target = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            rows = ET.fromstring(archive.read(target)).findall("a:sheetData/a:row", NS)
            headers = None
            records = []
            for row in rows:
                values = {}
                for cell in row.findall("a:c", NS):
                    col = "".join(c for c in cell.attrib["r"] if c.isalpha())
                    formula = cell.find("a:f", NS)
                    value = cell.find("a:v", NS)
                    raw = value.text or "" if value is not None else ""
                    kind = cell.attrib.get("t")
                    if formula is not None:
                        value = Formula(formula.text or "")
                    elif kind == "s":
                        value = shared[int(raw)] if raw else ""
                    elif kind == "inlineStr":
                        value = "".join(t.text or "" for t in cell.findall(".//a:t", NS))
                    elif kind in {"str", "e"} or not raw:
                        value = raw
                    elif kind == "b":
                        value = raw == "1"
                    else:
                        try:
                            value = float(raw)
                        except ValueError:
                            value = raw
                    values[col] = value
                if headers is None:
                    headers = {col: str(value) for col, value in values.items() if value != ""}
                else:
                    record = {name: values.get(col, "") for col, name in headers.items()}
                    for field in ("Date", "Card Date"):
                        if isinstance(record.get(field), (int, float)):
                            record[field] = (epoch + timedelta(days=record[field])).date().isoformat()
                    records.append(record)
            result[sheet.attrib["name"]] = records
        return result
