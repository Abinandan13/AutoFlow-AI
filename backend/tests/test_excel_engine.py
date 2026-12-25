"""Unit tests for the Excel automation engine."""

import io
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from backend.modules.excel_engine import (
    ExcelCorruptedError,
    ExcelFileTooLargeError,
    ExcelNotFoundError,
    ExcelValidationError,
    analyze_excel_workbook,
    generate_document_id,
    get_excel_report_file,
    process_excel_upload,
    sanitize_original_filename,
    validate_document_id,
    validate_excel_content,
    validate_excel_extension,
)


def _create_xlsx_bytes(sheets: dict[str, list[list[Any]]]) -> bytes:
    """Build an in-memory .xlsx workbook from a mapping of sheet names to rows."""
    workbook = openpyxl.Workbook()
    try:
        first_sheet = True
        for name, rows in sheets.items():
            if first_sheet:
                ws = workbook.active
                ws.title = name
                first_sheet = False
            else:
                ws = workbook.create_sheet(title=name)
            for row in rows:
                ws.append(row)

        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        workbook.close()


# --- Filename & UUID Security Tests ---


def test_validate_excel_extension_accepts_xlsx() -> None:
    assert validate_excel_extension("sales.xlsx") == "sales.xlsx"
    assert validate_excel_extension("REPORT.XLSX") == "REPORT.XLSX"


@pytest.mark.parametrize("bad_name", ["", "   ", "legacy.xls", "macro.xlsm", "data.csv", "doc.pdf", None])
def test_validate_excel_extension_rejects_invalid(bad_name: object) -> None:
    with pytest.raises(ExcelValidationError):
        validate_excel_extension(bad_name)  # type: ignore[arg-type]


def test_sanitize_original_filename_strips_paths_and_control_chars() -> None:
    assert sanitize_original_filename("../../secret/data.xlsx") == "data.xlsx"
    assert sanitize_original_filename(r"..\..\temp\report.xlsx") == "report.xlsx"
    assert sanitize_original_filename("report\x00.xlsx") == "report.xlsx"


def test_validate_document_id_accepts_canonical_uuid() -> None:
    doc_id = generate_document_id()
    assert validate_document_id(doc_id) == doc_id


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "not-a-uuid",
        "../secret",
        "..\\secret",
        "550e8400e29b41d4a716446655440000",  # missing hyphens
        "{550e8400-e29b-41d4-a716-446655440000}",
        "550e8400-e29b-41d4-a716-446655440000.xlsx",
        None,
    ],
)
def test_validate_document_id_rejects_invalid(bad_id: object) -> None:
    with pytest.raises(ExcelValidationError, match="Invalid document ID"):
        validate_document_id(bad_id)


# --- Content Validation Tests ---


def test_validate_excel_content_rejects_empty() -> None:
    with pytest.raises(ExcelValidationError, match="empty"):
        validate_excel_content(b"")


def test_validate_excel_content_rejects_non_zip_bytes() -> None:
    with pytest.raises(ExcelCorruptedError, match="Invalid or corrupted"):
        validate_excel_content(b"Not an Excel workbook at all")


def test_validate_excel_content_rejects_zip_without_workbook_structure() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("hello.txt", "just text")

    with pytest.raises(ExcelValidationError, match="not a valid .xlsx workbook"):
        validate_excel_content(buf.getvalue())


def test_validate_excel_content_rejects_oversize_file() -> None:
    xlsx_bytes = _create_xlsx_bytes({"Sheet1": [["A"], [1]]})
    with pytest.raises(ExcelFileTooLargeError, match="maximum allowed size"):
        validate_excel_content(xlsx_bytes, max_size_bytes=50)


# --- Analysis & Report Generation Tests ---


def test_analyze_multiple_worksheets_stats_missing_duplicates_and_preview() -> None:
    sales_rows = [["Product", "Units", "Revenue", "Region"]]
    for i in range(12):
        sales_rows.append([f"Item-{i}", i + 1, (i + 1) * 10.0, "North" if i % 2 == 0 else None])
    # Add an exact duplicate row and a missing numeric value
    sales_rows.append(["Item-0", 1, 10.0, "North"])
    sales_rows.append(["Item-Missing", None, 50.0, "South"])

    xlsx_bytes = _create_xlsx_bytes(
        {
            "Sales": sales_rows,
            "EmptySheet": [],
            "HeaderOnly": [["ColA", "ColB"]],
        }
    )
    doc_id = generate_document_id()

    result = analyze_excel_workbook(xlsx_bytes, doc_id, "multi.xlsx")

    assert result.document_id == doc_id
    assert result.original_filename == "multi.xlsx"
    assert result.total_worksheets == 3

    sales = result.worksheets[0]
    assert sales.name == "Sales"
    assert sales.total_rows == 14
    assert sales.total_columns == 4
    assert sales.columns == ["Product", "Units", "Revenue", "Region"]
    assert len(sales.preview) == 10  # First 10 rows only
    assert sales.missing_values == {"Product": 0, "Units": 1, "Revenue": 0, "Region": 6}
    assert sales.duplicate_rows == 1
    assert sales.is_empty is False
    assert sales.numeric_statistics["Units"].count == 13
    assert sales.numeric_statistics["Units"].min == 1
    assert sales.numeric_statistics["Units"].max == 12
    assert sales.numeric_statistics["Revenue"].count == 14

    empty = result.worksheets[1]
    assert empty.name == "EmptySheet"
    assert empty.total_rows == 0
    assert empty.total_columns == 0
    assert empty.is_empty is True

    header_only = result.worksheets[2]
    assert header_only.name == "HeaderOnly"
    assert header_only.total_rows == 0
    assert header_only.total_columns == 2
    assert header_only.columns == ["ColA", "ColB"]
    assert header_only.is_empty is True


def test_process_excel_upload_preserves_original_and_generates_report(tmp_path: Path) -> None:
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    xlsx_bytes = _create_xlsx_bytes(
        {
            "Orders": [
                ["OrderID", "Amount", "Customer"],
                [1, 100.5, "Alice"],
                [2, 200.0, None],
                [1, 100.5, "Alice"],
            ]
        }
    )

    result = process_excel_upload(
        filename="../../my_orders.xlsx",
        content=xlsx_bytes,
        upload_dir=upload_dir,
        output_dir=output_dir,
    )

    assert result.original_filename == "my_orders.xlsx"
    saved_upload = upload_dir / f"{result.document_id}.xlsx"
    assert saved_upload.is_file()
    assert not (upload_dir / "my_orders.xlsx").exists()
    # Original uploaded file bytes must remain untouched
    assert saved_upload.read_bytes() == xlsx_bytes

    report_path = get_excel_report_file(result.document_id, output_dir=output_dir)
    assert report_path.is_file()
    assert report_path.name == f"{result.document_id}_report.xlsx"

    report_wb = openpyxl.load_workbook(report_path, data_only=True)
    try:
        assert report_wb.sheetnames == [
            "Workbook Summary",
            "Worksheet Summaries",
            "Missing Values",
            "Duplicate Rows",
            "Numeric Statistics",
        ]
        summary_values = [row for row in report_wb["Workbook Summary"].iter_rows(values_only=True)]
        assert any(row[0] == "Original Filename" and row[1] == "my_orders.xlsx" for row in summary_values)
        assert any(row[0] == "Total Duplicate Rows" and row[1] == 1 for row in summary_values)
        assert any(row[0] == "Total Missing Values" and row[1] == 1 for row in summary_values)
    finally:
        report_wb.close()


def test_get_excel_report_file_missing_raises_not_found(tmp_path: Path) -> None:
    with pytest.raises(ExcelNotFoundError):
        get_excel_report_file(generate_document_id(), output_dir=tmp_path)


def test_process_excel_upload_cleans_up_corrupted_workbook(tmp_path: Path) -> None:
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    # Craft a ZIP with required marker filenames but corrupted XML content so openpyxl fails
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("[Content_Types].xml", "<broken")
        archive.writestr("xl/workbook.xml", "<broken")

    with pytest.raises(ExcelCorruptedError):
        process_excel_upload(
            filename="corrupt.xlsx",
            content=buf.getvalue(),
            upload_dir=upload_dir,
            output_dir=output_dir,
        )

    assert list(upload_dir.glob("*.xlsx")) == []
    assert list(output_dir.glob("*.xlsx")) == []
