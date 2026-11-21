"""Export a consistent, formula-free customer workbook with reimportable history."""

from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.worksheet._write_only import WriteOnlyWorksheet

from .database import CustomerDatabase
from .import_archive import ARCHIVE_PREFIX, ArchiveEvent, ArchiveTag, CustomerArchive
from .import_files import MAX_CELL, MAX_COLUMNS, MAX_ROWS, MAX_SHEET_BYTES, MAX_UPLOAD, ImportFileError
from .import_preview import FIELD_LABELS


def _text_cell(sheet: WriteOnlyWorksheet, value: str | None) -> Cell | None:
    if value is None:
        return None
    cell = WriteOnlyCell(sheet, value=value)
    cell.data_type = "s"
    return cell


def export_customers(database: CustomerDatabase) -> bytes:
    records: list[tuple[str | None, ...]] = []
    archive_columns = 1
    characters = 0
    with database.connect(read_only=True) as conn:
        if conn.execute("SELECT count(*) FROM customers").fetchone()[0] > MAX_ROWS:
            raise ImportFileError("客户数超过工作簿可回读的 10,000 行限制。", "IMPORT_LIMIT")
        tags = iter(conn.execute("SELECT * FROM customer_tags ORDER BY customer_id,id"))
        events = iter(conn.execute("SELECT * FROM customer_events ORDER BY customer_id,id"))
        tag, event = next(tags, None), next(events, None)
        for customer in conn.execute("SELECT * FROM customers ORDER BY id"):
            customer_tags = []
            customer_events = []
            while tag is not None and tag["customer_id"] < customer["id"]:
                tag = next(tags, None)
            while event is not None and event["customer_id"] < customer["id"]:
                event = next(events, None)
            while tag is not None and tag["customer_id"] == customer["id"]:
                customer_tags.append(ArchiveTag(tag=tag["tag"], created_at=tag["created_at"]))
                tag = next(tags, None)
            while event is not None and event["customer_id"] == customer["id"]:
                customer_events.append(ArchiveEvent(
                    event_type=event["event_type"], content=event["content"],
                    event_at=event["event_at"], created_at=event["created_at"],
                ))
                event = next(events, None)
            history = CustomerArchive(
                created_at=customer["created_at"], updated_at=customer["updated_at"],
                tags=tuple(customer_tags), events=tuple(customer_events),
                empty_fields=tuple(field for field in FIELD_LABELS if customer[field] == ""),
            ).model_dump_json(ensure_ascii=True)
            values = tuple(customer[field] for field in FIELD_LABELS)
            if any(value is not None and (
                not isinstance(value, str) or len(value) > MAX_CELL or ILLEGAL_CHARACTERS_RE.search(value)
                or any(character in value for character in ("\ufffe", "\uffff"))
            ) for value in values):
                raise ImportFileError(f"客户 {customer['id']} 有无法无损写入工作簿的字段。", "EXPORT_FIELD_INVALID")
            parts = tuple(history[index:index + MAX_CELL] for index in range(0, len(history), MAX_CELL))
            archive_columns = max(archive_columns, len(parts))
            characters += sum(len(value or "") for value in values) + len(history)
            if archive_columns + len(FIELD_LABELS) > MAX_COLUMNS or characters > MAX_SHEET_BYTES:
                raise ImportFileError("客户和历史资料超过可回读工作簿的大小限制。", "IMPORT_LIMIT")
            records.append((*values, *parts))

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("客户与跟进记录")
    headers = (*FIELD_LABELS.values(), *(f"{ARCHIVE_PREFIX}{index}" for index in range(1, archive_columns + 1)))
    sheet.append([_text_cell(sheet, value) for value in headers])
    for row in records:
        sheet.append([_text_cell(sheet, value) for value in row])
    with BytesIO() as output:
        workbook.save(output)
        if output.tell() > MAX_UPLOAD:
            raise ImportFileError("导出的工作簿超过可回读的 8 MB 限制。", "IMPORT_LIMIT")
        with ZipFile(output) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_SHEET_BYTES:
                raise ImportFileError("导出的工作簿解包后超过可回读的大小限制。", "IMPORT_LIMIT")
        return output.getvalue()
