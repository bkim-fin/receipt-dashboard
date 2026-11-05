from zipfile import ZipFile

from receipt_calendar_matcher.xlsx_writer import Formula, SheetSpec, write_workbook


def test_workbook_can_hide_rows_with_filter_values(tmp_path):
    output = tmp_path / "filtered.xlsx"

    write_workbook(
        output,
        [
            SheetSpec(
                name="Card_Compare",
                headers=["Merchant", "Compare Status"],
                rows=[
                    ["Business lunch", "Review"],
                    ["Daiso", "Personal"],
                    ["Uber preauth", "Preauth"],
                ],
                filter_column="Compare Status",
                hidden_filter_values={"Personal", "Preauth"},
            )
        ],
    )

    with ZipFile(output) as archive:
        worksheet = archive.read("xl/worksheets/sheet1.xml").decode()

    assert '<autoFilter ref="A1:B4">' in worksheet
    assert '<filterColumn colId="1"><filters><filter val="Review"/></filters></filterColumn>' in worksheet
    assert '<row r="2">' in worksheet
    assert '<row r="3" hidden="1">' in worksheet
    assert '<row r="4" hidden="1">' in worksheet


def test_workbook_can_write_formulas_and_list_validation(tmp_path):
    output = tmp_path / "formula.xlsx"

    write_workbook(
        output,
        [
            SheetSpec(
                name="Dext Update",
                headers=["Uploaded", "Total"],
                rows=[
                    ["☐", 100],
                    ["Checked Total", Formula('SUMIF(A2:A2,"☑",B2:B2)')],
                ],
                data_validation_lists={"Uploaded": ["☐", "☑"]},
                data_validation_end_row=2,
            )
        ],
    )

    with ZipFile(output) as archive:
        worksheet = archive.read("xl/worksheets/sheet1.xml").decode()

    assert '<f>SUMIF(A2:A2,"☑",B2:B2)</f>' in worksheet
    assert 'sqref="A2:A2"' in worksheet
    assert '<formula1>"☐,☑"</formula1>' in worksheet
