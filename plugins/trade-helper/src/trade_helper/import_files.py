"""Bounded readers for imported customer spreadsheets."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time
from io import BytesIO, StringIO
from typing import Final, Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from .import_archive import ARCHIVE_ERROR, ARCHIVE_PREFIX, CustomerArchive

ImportFormat = Literal["csv", "xlsx"]
MAX_UPLOAD: Final = 8 * 1024 * 1024
MAX_ROWS: Final = 10000
MAX_COLUMNS: Final = 128
MAX_CELL: Final = 20000
MAX_SHEET_BYTES: Final = 64 * 1024 * 1024


class ImportFileError(ValueError):
    def __init__(self, message: str, code: str = "IMPORT_FILE_INVALID") -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class SheetRow:
    number: int
    cells: tuple[str, ...]
    issues: tuple[str, ...] = ()
    history: CustomerArchive | None = None


@dataclass(frozen=True, slots=True)
class ImportSheet:
    headers: tuple[str, ...]
    rows: tuple[SheetRow, ...]
    source: str


def _decode_csv(content: bytes) -> tuple[str, str]:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return content.decode("utf-16"), "UTF-16"
        except UnicodeDecodeError:
            raise ImportFileError("CSV 的 UTF-16 编码无效。") from None
    for encoding, label in (("utf-8-sig", "UTF-8"), ("gb18030", "GB18030")):
        try:
            return content.decode(encoding), label
        except UnicodeDecodeError:
            continue
    raise ImportFileError("无法识别 CSV 编码，请保存为 UTF-8、GB18030 或带 BOM 的 UTF-16。")


def _checked_row(number: int, cells: tuple[str, ...], issues: tuple[str, ...] = ()) -> SheetRow:
    if number > MAX_ROWS + 1 or len(cells) > MAX_COLUMNS:
        raise ImportFileError("表格最多支持 10,000 行数据、128 列。", "IMPORT_LIMIT")
    if any("\x00" in value or len(value) > MAX_CELL for value in cells):
        raise ImportFileError("单元格包含无效字符或超过 20,000 字。", "IMPORT_LIMIT")
    return SheetRow(number, cells, issues)


def _read_csv(content: bytes) -> ImportSheet:
    text, label = _decode_csv(content)
    try:
        try:
            dialect = csv.Sniffer().sniff(text[:16384], delimiters=",;\t")
        except csv.Error:
            dialect = csv.get_dialect("excel")
        with StringIO(text, newline="") as stream:
            reader = csv.reader(stream, dialect, strict=True)
            rows = tuple(_checked_row(index, tuple(row)) for index, row in enumerate(reader, 1))
    except csv.Error:
        raise ImportFileError("CSV 格式不完整，请检查引号、分隔符和单元格长度。") from None
    return _make_sheet(rows, label)


def _xlsx_cell(value: str | int | float | bool | datetime | date | time | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def _read_xlsx(content: bytes) -> ImportSheet:
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 1024 or sum(item.file_size for item in entries) > MAX_SHEET_BYTES:
                raise ImportFileError("XLSX 解包后超过大小限制。", "IMPORT_LIMIT")
            if any(item.flag_bits & 1 for item in entries):
                raise ImportFileError("请先解密 XLSX 文件。")
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
        try:
            if not workbook.worksheets:
                raise ImportFileError("XLSX 文件没有工作表。")
            sheet = workbook.worksheets[0]
            sheet.reset_dimensions()
            rows = []
            for index, row in enumerate(sheet.iter_rows(), 1):
                issues = ("本行含公式或 Excel 错误值，请改为普通值后再预览。",) if any(cell.data_type in {"f", "e"} for cell in row) else ()
                cells = tuple("" if cell.data_type in {"f", "e"} else _xlsx_cell(cell.value) for cell in row)
                rows.append(_checked_row(index, cells, issues))
            return _make_sheet(tuple(rows), sheet.title, allow_history=True)
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, DefusedXmlException, ParseError, KeyError, TypeError, OSError, ValueError) as exc:
        if isinstance(exc, ImportFileError):
            raise
        raise ImportFileError("无法读取 XLSX，请检查文件是否完整且未加密。") from None


def _make_sheet(rows: tuple[SheetRow, ...], source: str, *, allow_history: bool = False) -> ImportSheet:
    if not rows or not any(cell.strip() for cell in rows[0].cells) or rows[0].issues:
        raise ImportFileError("首行需要有效列名。")
    visible_rows = tuple(row for row in rows[1:] if row.issues or any(cell.strip() for cell in row.cells))
    headers = tuple(cell.strip() for cell in rows[0].cells)
    if allow_history:
        for position, header in enumerate(headers):
            if header.startswith(ARCHIVE_PREFIX):
                expected = tuple(f"{ARCHIVE_PREFIX}{index}" for index in range(1, len(headers) - position + 1))
                if position == 0 or headers[position:] != expected:
                    raise ImportFileError(ARCHIVE_ERROR)
                return ImportSheet(headers[:position], tuple(_history_row(row, position, len(headers)) for row in visible_rows), source)
    return ImportSheet(headers, visible_rows, source)


def _history_row(row: SheetRow, start: int, end: int) -> SheetRow:
    cells = row.cells[:start]
    try:
        if any(row.cells[end:]):
            return SheetRow(row.number, cells, (*row.issues, ARCHIVE_ERROR))
        history = CustomerArchive.model_validate_json("".join(row.cells[start:end]))
        return SheetRow(row.number, cells, row.issues, history)
    except ValidationError:
        return SheetRow(row.number, cells, (*row.issues, ARCHIVE_ERROR))


def read_import_file(content: bytes, file_format: ImportFormat) -> ImportSheet:
    if len(content) > MAX_UPLOAD:
        raise ImportFileError("导入文件不能超过 8 MB。", "IMPORT_LIMIT")
    if file_format == "csv":
        return _read_csv(content)
    return _read_xlsx(content)
