"""Bounded CSV/XLSX parsing and spreadsheet-safe customer exports."""

import csv
from contextlib import closing
from io import BytesIO, StringIO
from pathlib import PurePath
from typing import Final, Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

MAX_FILE_BYTES: Final = 2 * 1024 * 1024
MAX_ROWS: Final = 500
MAX_COLUMNS: Final = 40
SheetFormat = Literal["csv", "xlsx"]


def read_sheet(payload: bytes, filename: str) -> list[list[str]]:
    """Read the first sheet with explicit file, row and column bounds."""
    try:
        suffix = PurePath(filename).suffix.lower()
        if suffix == ".csv":
            with StringIO(payload.decode("utf-8-sig"), newline="") as stream:
                records = csv.reader(stream, strict=True)
                result = []
                for row in records:
                    if len(result) > MAX_ROWS or len(row) > MAX_COLUMNS:
                        raise HTTPException(
                            422, "Table is larger than 500 rows or 40 columns"
                        )
                    result.append(row)
                return result
        if suffix == ".xlsx":
            with ZipFile(BytesIO(payload)) as archive:
                if (
                    len(archive.infolist()) > 120
                    or sum(entry.file_size for entry in archive.infolist())
                    > 16 * 1024 * 1024
                ):
                    raise HTTPException(422, "Spreadsheet is too large when unpacked")
            with closing(
                load_workbook(BytesIO(payload), read_only=True, data_only=False)
            ) as workbook:
                sheet = workbook.worksheets[0]
                sheet.reset_dimensions()
                result = []
                for row in sheet.iter_rows():
                    if len(result) > MAX_ROWS or len(row) > MAX_COLUMNS:
                        raise HTTPException(
                            422, "Table is larger than 500 rows or 40 columns"
                        )
                    result.append(
                        ["" if cell.value is None else str(cell.value) for cell in row]
                    )
                return result
    except (
        BadZipFile,
        DefusedXmlException,
        InvalidFileException,
        ParseError,
        KeyError,
        IndexError,
        ValueError,
        csv.Error,
    ):
        raise HTTPException(422, "Unable to read spreadsheet") from None
    raise HTTPException(415, "Use a UTF-8 CSV or XLSX file")


def safe_cell(value: str) -> str:
    """Keep exported spreadsheet cells from being interpreted as formulas."""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(
        ("\r", "\n", "\t")
    ):
        return "'" + value
    return value


def encode_sheet(rows: list[list[str]], file_format: SheetFormat) -> bytes:
    """Encode contents for the requested export format."""
    if file_format == "csv":
        with StringIO(newline="") as target:
            writer = csv.writer(target)
            writer.writerows([safe_cell(value) for value in row] for row in rows)
            return target.getvalue().encode("utf-8-sig")
    with closing(Workbook(write_only=True)) as workbook, BytesIO() as target:
        sheet = workbook.create_sheet("Customers")
        for row in rows:
            sheet.append([safe_cell(value) for value in row])
        workbook.save(target)
        return target.getvalue()
