"""Excel workbook validation, data analysis, and automated report generation."""

import io
import logging
import math
import os
import re
import uuid
import zipfile
from xml.etree import ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

# Ensure .env is loaded through the existing configuration module
import backend.config  # noqa: F401

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_UPLOAD_DIR = BASE_DIR / "uploads"
DEFAULT_OUTPUT_DIR = BASE_DIR / "outputs"
DEFAULT_MAX_UPLOAD_SIZE_MB = 10
BYTES_PER_MB = 1024 * 1024
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB chunks
MAX_UNCOMPRESSED_SIZE_BYTES = 100 * BYTES_PER_MB  # 100 MB ZIP-bomb guard
PREVIEW_ROW_LIMIT = 10
REQUIRED_XLSX_ENTRIES = {"[Content_Types].xml", "xl/workbook.xml"}
CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
FORMULA_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
EXCEL_REPORT_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class ExcelEngineError(Exception):
    """Base exception for Excel engine errors with a safe user-facing message."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ExcelValidationError(ExcelEngineError):
    """Raised when an Excel filename, content, structure, or document ID is invalid."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message, status_code=status_code)


class ExcelFileTooLargeError(ExcelEngineError):
    """Raised when an uploaded Excel file exceeds the configured size limit."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=413)


class ExcelCorruptedError(ExcelEngineError):
    """Raised when an Excel workbook cannot be opened or is corrupted."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class ExcelNotFoundError(ExcelEngineError):
    """Raised when a generated Excel analysis report cannot be found."""

    def __init__(
        self,
        message: str = "Analysis report was not found for the given document ID.",
    ) -> None:
        super().__init__(message, status_code=404)


class ExcelProcessingError(ExcelEngineError):
    """Raised when an unexpected internal error occurs during Excel processing."""

    def __init__(
        self,
        message: str = "An unexpected error occurred while processing the Excel file.",
    ) -> None:
        super().__init__(message, status_code=500)


@dataclass(frozen=True)
class NumericColumnStats:
    """Basic descriptive statistics for a numeric column."""

    count: int
    mean: float | None
    min: int | float | None
    max: int | float | None


@dataclass(frozen=True)
class WorksheetAnalysis:
    """Analysis summary for a single worksheet in an Excel workbook."""

    name: str
    total_rows: int
    total_columns: int
    columns: list[str]
    preview: list[dict[str, Any]]
    missing_values: dict[str, int]
    duplicate_rows: int
    numeric_statistics: dict[str, NumericColumnStats]
    is_empty: bool


@dataclass(frozen=True)
class WorkbookAnalysisResult:
    """Complete analysis result for an uploaded Excel workbook."""

    document_id: str
    original_filename: str
    total_worksheets: int
    worksheets: list[WorksheetAnalysis]


def _resolve_configured_dir(env_name: str, default_dir: Path) -> Path:
    """Resolve a storage directory from environment variables and ensure it exists."""
    raw_value = os.getenv(env_name, "").strip()
    target = Path(raw_value) if raw_value else default_dir
    if not target.is_absolute():
        target = BASE_DIR / target

    resolved = target.resolve()
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create configured directory for %s (%s).", env_name, type(exc).__name__)
        raise ExcelProcessingError("Storage directory is unavailable.") from exc
    return resolved


def get_upload_dir() -> Path:
    """Return the resolved directory used to store uploaded Excel files."""
    return _resolve_configured_dir("UPLOAD_DIR", DEFAULT_UPLOAD_DIR)


def get_output_dir() -> Path:
    """Return the resolved directory used to store generated Excel reports."""
    return _resolve_configured_dir("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)


def get_max_upload_size_bytes() -> int:
    """Return the configured maximum Excel upload size in bytes."""
    raw_value = os.getenv("MAX_UPLOAD_SIZE_MB", "").strip()
    if not raw_value:
        return DEFAULT_MAX_UPLOAD_SIZE_MB * BYTES_PER_MB
    try:
        size_mb = int(raw_value)
    except ValueError:
        size_mb = DEFAULT_MAX_UPLOAD_SIZE_MB
    if size_mb <= 0:
        size_mb = DEFAULT_MAX_UPLOAD_SIZE_MB
    return size_mb * BYTES_PER_MB


def _resolve_safe_path(base_dir: Path, filename: str) -> Path:
    """Resolve a filename inside base_dir and reject any path traversal attempt."""
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / filename).resolve()
    if candidate.parent != base_resolved or not candidate.is_relative_to(base_resolved):
        raise ExcelValidationError("Invalid file path requested.")
    return candidate


def generate_document_id() -> str:
    """Generate a unique canonical UUID4 string for an uploaded workbook."""
    return str(uuid.uuid4())


def validate_document_id(document_id: object) -> str:
    """Validate that document_id is a strict canonical UUID string."""
    if not isinstance(document_id, str):
        raise ExcelValidationError("Invalid document ID format. Expected a valid UUID.")

    cleaned = document_id.strip()
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError:
        raise ExcelValidationError("Invalid document ID format. Expected a valid UUID.") from None

    if str(parsed) != cleaned.lower():
        raise ExcelValidationError("Invalid document ID format. Expected a valid UUID.")

    return str(parsed)


def sanitize_original_filename(filename: str | None) -> str:
    """Return a display-safe basename stripped of directory paths and control characters.

    Strictly for API metadata and report headers; never used as a storage path.
    """
    if not filename or not isinstance(filename, str):
        return "workbook.xlsx"

    cleaned = CONTROL_CHARS_PATTERN.sub("", filename).strip()
    basename = PurePosixPath(PureWindowsPath(cleaned).name).name.strip()
    if not basename or basename in {".", ".."}:
        return "workbook.xlsx"
    return basename


def validate_excel_extension(filename: str | None) -> str:
    """Validate that the uploaded file has a non-empty .xlsx filename."""
    if not filename or not isinstance(filename, str) or not filename.strip():
        raise ExcelValidationError("Uploaded file must have a valid .xlsx filename.")

    safe_name = sanitize_original_filename(filename)
    if not safe_name.lower().endswith(".xlsx"):
        raise ExcelValidationError("Invalid file extension. Only Excel files (.xlsx) are allowed.")

    return safe_name


def validate_excel_content(content: bytes, max_size_bytes: int | None = None) -> None:
    """Validate byte size, ZIP container integrity, and OpenXML workbook structure."""
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise ExcelValidationError("Uploaded Excel file is empty.")

    limit = max_size_bytes if max_size_bytes is not None else get_max_upload_size_bytes()
    if len(content) > limit:
        limit_mb = max(1, round(limit / BYTES_PER_MB))
        raise ExcelFileTooLargeError(
            f"Excel file exceeds the maximum allowed size of {limit_mb} MB."
        )

    raw_bytes = bytes(content)
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r") as archive:
            entries = archive.infolist()
            entry_names = {info.filename for info in entries}

            if not REQUIRED_XLSX_ENTRIES.issubset(entry_names):
                raise ExcelValidationError(
                    "Invalid Excel file content. Uploaded file is not a valid .xlsx workbook."
                )

            total_uncompressed = sum(info.file_size for info in entries)
            if total_uncompressed > MAX_UNCOMPRESSED_SIZE_BYTES:
                raise ExcelFileTooLargeError(
                    "Excel workbook exceeds the safe uncompressed size limit."
                )
    except ExcelEngineError:
        raise
    except zipfile.BadZipFile:
        raise ExcelCorruptedError(
            "Invalid or corrupted Excel file. Unable to read workbook archive."
        ) from None
    except Exception as exc:
        logger.warning("Failed to inspect Excel ZIP container (%s).", type(exc).__name__)
        raise ExcelCorruptedError("The uploaded Excel file is corrupted or unreadable.") from None


def _cleanup_file(path: Path) -> None:
    """Best-effort removal of a file after a processing error."""
    try:
        if path.exists():
            path.unlink()
    except OSError:
        logger.warning("Unable to remove temporary Excel file after processing error.")


def save_uploaded_excel(
    content: bytes,
    document_id: str,
    upload_dir: Path | None = None,
) -> Path:
    """Persist the original uploaded Excel file under a safe UUID-based filename."""
    clean_id = validate_document_id(document_id)
    target_dir = upload_dir.resolve() if upload_dir is not None else get_upload_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = _resolve_safe_path(target_dir, f"{clean_id}.xlsx")

    try:
        target_path.write_bytes(content)
    except OSError as exc:
        logger.error("Failed to store uploaded Excel file (%s).", type(exc).__name__)
        raise ExcelProcessingError("Failed to store the uploaded Excel file.") from exc

    return target_path


def _normalize_headers(raw_headers: tuple[Any, ...]) -> list[str]:
    """Convert raw Excel header values into unique, non-empty string column names."""
    seen: dict[str, int] = {}
    headers: list[str] = []

    for index, value in enumerate(raw_headers, start=1):
        if value is None or (isinstance(value, str) and not value.strip()):
            base_name = f"Column_{index}"
        else:
            base_name = str(value).strip()

        count = seen.get(base_name, 0) + 1
        seen[base_name] = count
        headers.append(base_name if count == 1 else f"{base_name}_{count}")

    return headers


def _to_json_safe(value: Any) -> Any:
    """Convert pandas, numpy, and date/time values into JSON-serializable Python values."""
    if value is None:
        return None

    if isinstance(value, (pd.Timestamp, datetime, date, time)):
        return value.isoformat()

    if isinstance(value, bool):
        return value

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value

    if isinstance(value, int):
        return value

    if hasattr(value, "item"):
        try:
            scalar = value.item()
            return _to_json_safe(scalar)
        except Exception:
            pass

    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    return str(value)


def _safe_excel_text(value: Any) -> str:
    """Neutralize potential formula injection prefixes for untrusted text written to Excel."""
    text = str(value) if value is not None else ""
    if text.startswith(FORMULA_INJECTION_PREFIXES):
        return f"'{text}"
    return text


def _build_dataframe_from_worksheet(worksheet: Any) -> pd.DataFrame:
    """Load an openpyxl worksheet into a clean pandas DataFrame."""
    all_rows = [row for row in worksheet.iter_rows(values_only=True)]

    # Trim completely empty trailing rows
    while all_rows and all(cell is None or (isinstance(cell, str) and not cell.strip()) for cell in all_rows[-1]):
        all_rows.pop()

    # Trim completely empty leading rows
    while all_rows and all(cell is None or (isinstance(cell, str) and not cell.strip()) for cell in all_rows[0]):
        all_rows.pop(0)

    if not all_rows:
        return pd.DataFrame()

    raw_headers = all_rows[0]
    data_rows = all_rows[1:]
    max_cols = max((len(row) for row in all_rows), default=0)

    if max_cols == 0:
        return pd.DataFrame()

    padded_headers = raw_headers + (None,) * (max_cols - len(raw_headers))
    columns = _normalize_headers(padded_headers)

    if not data_rows:
        return pd.DataFrame(columns=columns)

    normalized_rows = [
        list(row) + [None] * (max_cols - len(row))
        for row in data_rows
    ]
    return pd.DataFrame(normalized_rows, columns=columns)


def _compute_numeric_statistics(df: pd.DataFrame) -> dict[str, NumericColumnStats]:
    """Compute count, mean, min, and max for every numeric (non-boolean) column."""
    stats: dict[str, NumericColumnStats] = {}
    if df.empty:
        return stats

    for column in df.columns:
        series = df[column]
        if pd.api.types.is_bool_dtype(series) or not pd.api.types.is_numeric_dtype(series):
            continue

        valid = series.dropna()
        count = int(valid.count())
        if count == 0:
            stats[str(column)] = NumericColumnStats(count=0, mean=None, min=None, max=None)
            continue

        mean_val = _to_json_safe(valid.mean())
        min_val = _to_json_safe(valid.min())
        max_val = _to_json_safe(valid.max())
        stats[str(column)] = NumericColumnStats(
            count=count,
            mean=round(float(mean_val), 4) if isinstance(mean_val, (int, float)) else None,
            min=round(float(min_val), 4) if isinstance(min_val, float) else min_val,
            max=round(float(max_val), 4) if isinstance(max_val, float) else max_val,
        )

    return stats


def _analyze_worksheet(name: str, worksheet: Any) -> WorksheetAnalysis:
    """Analyze a single worksheet and return structured metrics and preview rows."""
    df = _build_dataframe_from_worksheet(worksheet)

    if df.shape[1] == 0:
        return WorksheetAnalysis(
            name=name,
            total_rows=0,
            total_columns=0,
            columns=[],
            preview=[],
            missing_values={},
            duplicate_rows=0,
            numeric_statistics={},
            is_empty=True,
        )

    columns = [str(col) for col in df.columns]
    total_rows = int(df.shape[0])
    total_columns = int(df.shape[1])
    missing_values = {col: int(df[col].isna().sum()) for col in columns}
    duplicate_rows = int(df.duplicated().sum()) if total_rows > 0 else 0
    numeric_stats = _compute_numeric_statistics(df)

    preview_rows: list[dict[str, Any]] = []
    if total_rows > 0:
        for record in df.head(PREVIEW_ROW_LIMIT).to_dict(orient="records"):
            preview_rows.append({str(key): _to_json_safe(val) for key, val in record.items()})

    return WorksheetAnalysis(
        name=name,
        total_rows=total_rows,
        total_columns=total_columns,
        columns=columns,
        preview=preview_rows,
        missing_values=missing_values,
        duplicate_rows=duplicate_rows,
        numeric_statistics=numeric_stats,
        is_empty=(total_rows == 0),
    )


def analyze_excel_workbook(
    excel_bytes: bytes,
    document_id: str,
    original_filename: str,
) -> WorkbookAnalysisResult:
    """Open an .xlsx workbook and analyze every worksheet safely."""
    clean_id = validate_document_id(document_id)
    safe_filename = sanitize_original_filename(original_filename)

    workbook = None
    try:
        workbook = openpyxl.load_workbook(
            filename=io.BytesIO(excel_bytes),
            read_only=True,
            data_only=True,
        )
        if not workbook.sheetnames:
            raise ExcelCorruptedError("The Excel workbook contains no worksheets.")

        worksheets = [
            _analyze_worksheet(sheet_name, workbook[sheet_name])
            for sheet_name in workbook.sheetnames
        ]
    except ExcelEngineError:
        raise
    except (
        InvalidFileException,
        zipfile.BadZipFile,
        ET.ParseError,
        KeyError,
        ValueError,
        OSError,
    ) as exc:
        logger.warning("Failed to parse Excel workbook (%s).", type(exc).__name__)
        raise ExcelCorruptedError("The uploaded Excel file is corrupted or unreadable.") from None
    except Exception as exc:
        logger.error("Unexpected Excel analysis error (%s).", type(exc).__name__)
        raise ExcelProcessingError() from exc
    finally:
        if workbook is not None:
            workbook.close()

    return WorkbookAnalysisResult(
        document_id=clean_id,
        original_filename=safe_filename,
        total_worksheets=len(worksheets),
        worksheets=worksheets,
    )


def _style_header_row(worksheet: Any, row_index: int, column_count: int) -> None:
    """Apply clean header styling and freeze panes on a generated report sheet."""
    header_fill = PatternFill(fill_type="solid", start_color="1F4E78", end_color="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")

    for col_index in range(1, column_count + 1):
        cell = worksheet.cell(row=row_index, column=col_index)
        cell.fill = header_fill
        cell.font = header_font

    worksheet.freeze_panes = worksheet.cell(row=row_index + 1, column=1)


def _auto_fit_columns(worksheet: Any) -> None:
    """Adjust column widths to keep generated report sheets readable."""
    for col_cells in worksheet.columns:
        max_length = 12
        col_letter = get_column_letter(col_cells[0].column)
        for cell in col_cells:
            if cell.value is not None:
                max_length = max(max_length, len(str(cell.value)) + 2)
        worksheet.column_dimensions[col_letter].width = min(max_length, 48)


def generate_excel_report(
    analysis: WorkbookAnalysisResult,
    output_dir: Path | None = None,
) -> Path:
    """Generate a formatted multi-sheet .xlsx analysis report from workbook results."""
    clean_id = validate_document_id(analysis.document_id)
    target_dir = output_dir.resolve() if output_dir is not None else get_output_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    report_path = _resolve_safe_path(target_dir, f"{clean_id}_report.xlsx")

    workbook = openpyxl.Workbook()

    try:
        # 1. Workbook Summary
        summary_ws = workbook.active
        summary_ws.title = "Workbook Summary"

        total_rows = sum(ws.total_rows for ws in analysis.worksheets)
        total_missing = sum(sum(ws.missing_values.values()) for ws in analysis.worksheets)
        total_duplicates = sum(ws.duplicate_rows for ws in analysis.worksheets)

        summary_ws.append(["Metric", "Value"])
        _style_header_row(summary_ws, 1, 2)
        summary_ws.append(["Document ID", analysis.document_id])
        summary_ws.append(["Original Filename", _safe_excel_text(analysis.original_filename)])
        summary_ws.append(["Total Worksheets", analysis.total_worksheets])
        summary_ws.append(["Total Data Rows", total_rows])
        summary_ws.append(["Total Missing Values", total_missing])
        summary_ws.append(["Total Duplicate Rows", total_duplicates])
        summary_ws.append([])

        overview_header_row = summary_ws.max_row + 1
        summary_ws.append(
            ["Worksheet", "Rows", "Columns", "Missing Values", "Duplicate Rows", "Numeric Columns", "Empty"]
        )
        _style_header_row(summary_ws, overview_header_row, 7)
        for ws_info in analysis.worksheets:
            summary_ws.append(
                [
                    _safe_excel_text(ws_info.name),
                    ws_info.total_rows,
                    ws_info.total_columns,
                    sum(ws_info.missing_values.values()),
                    ws_info.duplicate_rows,
                    len(ws_info.numeric_statistics),
                    "Yes" if ws_info.is_empty else "No",
                ]
            )
        _auto_fit_columns(summary_ws)

        # 2. Worksheet Summaries
        ws_summary = workbook.create_sheet(title="Worksheet Summaries")
        ws_summary.append(
            ["Worksheet", "Total Rows", "Total Columns", "Column Names", "Duplicate Rows", "Status"]
        )
        _style_header_row(ws_summary, 1, 6)
        for ws_info in analysis.worksheets:
            col_list = ", ".join(ws_info.columns) if ws_info.columns else "None"
            status_text = "Empty" if ws_info.is_empty else "Analyzed"
            ws_summary.append(
                [
                    _safe_excel_text(ws_info.name),
                    ws_info.total_rows,
                    ws_info.total_columns,
                    _safe_excel_text(col_list),
                    ws_info.duplicate_rows,
                    status_text,
                ]
            )
        _auto_fit_columns(ws_summary)

        # 3. Missing Values
        missing_ws = workbook.create_sheet(title="Missing Values")
        missing_ws.append(["Worksheet", "Column Name", "Missing Count", "Total Rows", "Missing %"])
        _style_header_row(missing_ws, 1, 5)
        missing_rows_written = 0
        for ws_info in analysis.worksheets:
            for col_name, missing_count in ws_info.missing_values.items():
                missing_pct = round((missing_count / ws_info.total_rows) * 100, 2) if ws_info.total_rows > 0 else 0.0
                missing_ws.append(
                    [
                        _safe_excel_text(ws_info.name),
                        _safe_excel_text(col_name),
                        missing_count,
                        ws_info.total_rows,
                        missing_pct,
                    ]
                )
                missing_rows_written += 1
        if missing_rows_written == 0:
            missing_ws.append(["No columns found", "", 0, 0, 0.0])
        _auto_fit_columns(missing_ws)

        # 4. Duplicate Rows
        dup_ws = workbook.create_sheet(title="Duplicate Rows")
        dup_ws.append(["Worksheet", "Total Rows", "Duplicate Row Count", "Unique Row Count", "Duplicate %"])
        _style_header_row(dup_ws, 1, 5)
        for ws_info in analysis.worksheets:
            unique_rows = max(0, ws_info.total_rows - ws_info.duplicate_rows)
            dup_pct = round((ws_info.duplicate_rows / ws_info.total_rows) * 100, 2) if ws_info.total_rows > 0 else 0.0
            dup_ws.append(
                [
                    _safe_excel_text(ws_info.name),
                    ws_info.total_rows,
                    ws_info.duplicate_rows,
                    unique_rows,
                    dup_pct,
                ]
            )
        _auto_fit_columns(dup_ws)

        # 5. Numeric Statistics
        stats_ws = workbook.create_sheet(title="Numeric Statistics")
        stats_ws.append(["Worksheet", "Column Name", "Count", "Mean", "Minimum", "Maximum"])
        _style_header_row(stats_ws, 1, 6)
        stats_rows_written = 0
        for ws_info in analysis.worksheets:
            for col_name, col_stats in ws_info.numeric_statistics.items():
                stats_ws.append(
                    [
                        _safe_excel_text(ws_info.name),
                        _safe_excel_text(col_name),
                        col_stats.count,
                        col_stats.mean,
                        col_stats.min,
                        col_stats.max,
                    ]
                )
                stats_rows_written += 1
        if stats_rows_written == 0:
            stats_ws.append(["No numeric columns found", "", 0, None, None, None])
        _auto_fit_columns(stats_ws)

        workbook.save(report_path)
    except OSError as exc:
        _cleanup_file(report_path)
        logger.error("Failed to save generated Excel report (%s).", type(exc).__name__)
        raise ExcelProcessingError("Failed to generate the Excel analysis report.") from exc
    except Exception as exc:
        _cleanup_file(report_path)
        logger.error("Unexpected error while generating Excel report (%s).", type(exc).__name__)
        raise ExcelProcessingError("Failed to generate the Excel analysis report.") from exc
    finally:
        workbook.close()

    return report_path


def process_excel_upload(
    filename: str | None,
    content: bytes,
    upload_dir: Path | None = None,
    output_dir: Path | None = None,
    max_size_bytes: int | None = None,
) -> WorkbookAnalysisResult:
    """Validate, store safely, analyze every worksheet, and generate a downloadable report."""
    safe_original_name = validate_excel_extension(filename)
    validate_excel_content(content, max_size_bytes=max_size_bytes)

    document_id = generate_document_id()
    saved_upload_path = save_uploaded_excel(content, document_id, upload_dir=upload_dir)
    report_path: Path | None = None

    try:
        analysis = analyze_excel_workbook(
            excel_bytes=content,
            document_id=document_id,
            original_filename=safe_original_name,
        )
        report_path = generate_excel_report(analysis, output_dir=output_dir)
    except ExcelEngineError:
        _cleanup_file(saved_upload_path)
        if report_path is not None:
            _cleanup_file(report_path)
        raise
    except Exception as exc:
        _cleanup_file(saved_upload_path)
        if report_path is not None:
            _cleanup_file(report_path)
        logger.error("Unexpected error during Excel upload processing (%s).", type(exc).__name__)
        raise ExcelProcessingError() from exc

    return analysis


def get_excel_report_file(
    document_id: str,
    output_dir: Path | None = None,
) -> Path:
    """Validate a UUID document ID and return the safe path to its generated .xlsx report."""
    clean_id = validate_document_id(document_id)
    target_dir = output_dir.resolve() if output_dir is not None else get_output_dir()
    report_path = _resolve_safe_path(target_dir, f"{clean_id}_report.xlsx")

    if not report_path.exists() or not report_path.is_file():
        raise ExcelNotFoundError()

    return report_path
