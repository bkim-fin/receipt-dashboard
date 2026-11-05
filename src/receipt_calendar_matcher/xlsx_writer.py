from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile


@dataclass(frozen=True)
class Formula:
    text: str


@dataclass(frozen=True)
class SheetSpec:
    name: str
    headers: list[str]
    rows: list[list[Any]]
    header_fill: str = "D9EAD3"
    row_fill: str | None = None
    conditional_column: str | None = None
    conditional_fills: dict[str, str] | None = None
    filter_column: str | None = None
    hidden_filter_values: set[str] | None = None
    data_validation_lists: dict[str, list[str]] | None = None
    data_validation_end_row: int | None = None
    hidden_columns: set[str] | None = None


def write_workbook(path: Path, sheets: list[SheetSpec]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _content_types(len(sheets)))
        zf.writestr("_rels/.rels", _root_rels())
        zf.writestr("xl/workbook.xml", _workbook_xml(sheets))
        zf.writestr("xl/_rels/workbook.xml.rels", _workbook_rels(len(sheets)))
        zf.writestr("xl/styles.xml", _styles_xml())
        for index, sheet in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{index}.xml", _worksheet_xml(sheet))


def _content_types(sheet_count: int) -> str:
    overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    for index in range(1, sheet_count + 1):
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(overrides)
        + "</Types>"
    )


def _root_rels() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )


def _workbook_rels(sheet_count: int) -> str:
    rels = []
    for index in range(1, sheet_count + 1):
        rels.append(
            f'<Relationship Id="rId{index}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
    rels.append(
        f'<Relationship Id="rId{sheet_count + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    )


def _workbook_xml(sheets: list[SheetSpec]) -> str:
    sheet_tags = []
    for index, sheet in enumerate(sheets, start=1):
        sheet_tags.append(
            f'<sheet name="{escape(sheet.name)}" sheetId="{index}" r:id="rId{index}"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        + "".join(sheet_tags)
        + "</sheets></workbook>"
    )


def _styles_xml() -> str:
    fills = [
        "FFFFFF",
        "D9EAD3",
        "DDEBF7",
        "FFF2CC",
        "F4CCCC",
        "808080",
        "D9D9D9",
        "EFEFEF",
        "EADCF8",
        "FCE5CD",
    ]
    fill_tags = [
        '<fill><patternFill patternType="none"/></fill>',
        '<fill><patternFill patternType="gray125"/></fill>',
    ]
    for color in fills:
        fill_tags.append(
            f'<fill><patternFill patternType="solid"><fgColor rgb="FF{color}"/><bgColor indexed="64"/></patternFill></fill>'
        )
    xfs = [
        '<xf numFmtId="0" fontId="0" fillId="2" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="1" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="4" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="5" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="6" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="7" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="8" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="9" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="10" borderId="0" xfId="0" applyFill="1"/>',
        '<xf numFmtId="0" fontId="0" fillId="11" borderId="0" xfId="0" applyFill="1"/>',
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Arial"/></font><font><b/><sz val="11"/><name val="Arial"/></font></fonts>'
        f'<fills count="{len(fill_tags)}">{"".join(fill_tags)}</fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="{len(xfs)}">{"".join(xfs)}</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )


def _worksheet_xml(sheet: SheetSpec) -> str:
    all_rows = [sheet.headers] + sheet.rows
    max_col = max((len(row) for row in all_rows), default=1)
    data_rows = []
    for row_index, row in enumerate(all_rows, start=1):
        cells = []
        for col_index in range(1, max_col + 1):
            value = row[col_index - 1] if col_index <= len(row) else ""
            style = _style_for_cell(sheet, row_index, col_index, row)
            cells.append(_cell(row_index, col_index, value, style))
        hidden = _row_hidden_by_filter(sheet, row_index, row)
        hidden_attr = ' hidden="1"' if hidden else ""
        data_rows.append(f'<row r="{row_index}"{hidden_attr}>{"".join(cells)}</row>')
    last_cell = f"{_col_name(max_col)}{max(len(all_rows), 1)}"
    cols = "".join(
        f'<col min="{index}" max="{index}" width="{_width_for_header(header)}" customWidth="1"'
        + (' hidden="1"' if header in (sheet.hidden_columns or set()) else '') + '/>'
        for index, header in enumerate(sheet.headers, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_cell}"/>'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f"<cols>{cols}</cols>"
        f'<sheetData>{"".join(data_rows)}</sheetData>'
        f'{_auto_filter_xml(sheet, max_col, len(all_rows))}'
        f'{_data_validations_xml(sheet, len(all_rows))}'
        "</worksheet>"
    )


def _style_for_cell(sheet: SheetSpec, row_index: int, col_index: int, row: list[Any]) -> int:
    if row_index == 1:
        return _style_id(sheet.header_fill, header=True)
    if sheet.row_fill:
        return _style_id(sheet.row_fill)
    if sheet.conditional_column and sheet.conditional_fills:
        try:
            condition_index = sheet.headers.index(sheet.conditional_column)
        except ValueError:
            return 0
        key = str(row[condition_index]) if condition_index < len(row) else ""
        color = sheet.conditional_fills.get(key)
        if color:
            return _style_id(color)
    return 0


def _row_hidden_by_filter(sheet: SheetSpec, row_index: int, row: list[Any]) -> bool:
    if row_index == 1 or not sheet.filter_column or not sheet.hidden_filter_values:
        return False
    try:
        condition_index = sheet.headers.index(sheet.filter_column)
    except ValueError:
        return False
    value = str(row[condition_index]) if condition_index < len(row) else ""
    return value in sheet.hidden_filter_values


def _auto_filter_xml(sheet: SheetSpec, max_col: int, row_count: int) -> str:
    ref = f"A1:{_col_name(max_col)}{max(row_count, 1)}"
    if not sheet.filter_column or not sheet.hidden_filter_values:
        return f'<autoFilter ref="{ref}"/>'
    try:
        condition_index = sheet.headers.index(sheet.filter_column)
    except ValueError:
        return f'<autoFilter ref="{ref}"/>'
    visible_values = _visible_filter_values(sheet, condition_index)
    if not visible_values:
        return f'<autoFilter ref="{ref}"/>'
    filters = "".join(f'<filter val="{escape(value)}"/>' for value in visible_values)
    return (
        f'<autoFilter ref="{ref}">'
        f'<filterColumn colId="{condition_index}"><filters>{filters}</filters></filterColumn>'
        "</autoFilter>"
    )


def _visible_filter_values(sheet: SheetSpec, condition_index: int) -> list[str]:
    values = []
    for row in sheet.rows:
        value = str(row[condition_index]) if condition_index < len(row) else ""
        if value and value not in sheet.hidden_filter_values and value not in values:
            values.append(value)
    return values


def _data_validations_xml(sheet: SheetSpec, row_count: int) -> str:
    if not sheet.data_validation_lists:
        return ""
    validations = []
    end_row = sheet.data_validation_end_row or row_count
    if end_row < 2:
        return ""
    for header, options in sheet.data_validation_lists.items():
        try:
            col_index = sheet.headers.index(header) + 1
        except ValueError:
            continue
        option_text = ",".join(options)
        ref = f"{_col_name(col_index)}2:{_col_name(col_index)}{end_row}"
        validations.append(
            '<dataValidation type="list" allowBlank="1" showDropDown="0" '
            f'sqref="{ref}"><formula1>"{escape(option_text)}"</formula1></dataValidation>'
        )
    if not validations:
        return ""
    return f'<dataValidations count="{len(validations)}">{"".join(validations)}</dataValidations>'


def _style_id(color: str, header: bool = False) -> int:
    color = color.replace("#", "").upper()
    if header and color == "D9EAD3":
        return 1
    return {
        "FFFFFF": 0,
        "D9EAD3": 0,
        "DDEBF7": 2,
        "FFF2CC": 3,
        "F4CCCC": 4,
        "808080": 5,
        "D9D9D9": 6,
        "EFEFEF": 7,
        "EADCF8": 8,
        "FCE5CD": 9,
    }.get(color, 0)


def _cell(row_index: int, col_index: int, value: Any, style: int) -> str:
    ref = f"{_col_name(col_index)}{row_index}"
    style_attr = f' s="{style}"' if style else ""
    if isinstance(value, Formula):
        return f'<c r="{ref}"{style_attr}><f>{escape(value.text)}</f></c>'
    if value is None or value == "":
        return f'<c r="{ref}"{style_attr}/>'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"{style_attr}><v>{value}</v></c>'
    if isinstance(value, (date, datetime)):
        value = value.isoformat()
    text = escape(str(value))
    return f'<c r="{ref}" t="inlineStr"{style_attr}><is><t>{text}</t></is></c>'


def _col_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _width_for_header(header: str) -> int:
    return min(max(len(header) + 4, 10), 32)
