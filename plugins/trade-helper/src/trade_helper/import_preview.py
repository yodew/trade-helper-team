"""Read-only customer matching and spreadsheet field mapping."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Final
from uuid import UUID, uuid4

from pydantic import Field

from .email_values import canonical_json
from .database import CustomerDatabase
from .database_schema import DatabaseCompatibilityError
from .import_files import ImportFileError, ImportSheet, SheetRow
from .workbench_customer_models import CustomerField
from .workbench_models import FrozenModel

FIELD_LABELS: Final[dict[CustomerField, str]] = {
    "name": "姓名", "company": "公司", "email": "邮箱", "phone": "电话",
    "whatsapp": "WhatsApp", "country": "国家", "region": "地区", "city": "城市",
    "source": "来源", "stage": "客户阶段", "priority": "优先级", "interested_products": "意向产品",
    "target_price": "目标价格", "quantity": "数量", "packaging_requirements": "包装要求",
    "certification_requirements": "认证要求", "payment_terms": "付款方式", "trade_terms": "贸易条款",
    "destination_port": "目的港", "next_follow_up_at": "下次跟进", "notes": "备注",
}
ALIASES: Final[dict[str, CustomerField]] = {
    "companyname": "company", "公司名称": "company", "企业名称": "company",
    "fullname": "name", "contactname": "name", "联系人": "name", "联系人姓名": "name",
    "emailaddress": "email", "电子邮件": "email", "电子邮箱": "email", "邮件地址": "email",
    "telephone": "phone", "phonenumber": "phone", "手机": "phone", "联系电话": "phone",
    "客户来源": "source", "customerstage": "stage", "意向商品": "interested_products",
    "nextfollowup": "next_follow_up_at", "下次跟进日期": "next_follow_up_at",
}


class ImportMapping(FrozenModel):
    columns: tuple[CustomerField | None, ...] = Field(max_length=128)
    offset: Annotated[int, Field(ge=0, le=10000)] = 0


class DuplicateMatch(FrozenModel):
    customer_id: int
    name: str
    company: str
    reasons: tuple[str, ...]


class ImportRow(FrozenModel):
    number: int
    revision: str = ""
    values: dict[CustomerField, str]
    errors: tuple[str, ...]
    duplicates: tuple[DuplicateMatch, ...]
    same_file_rows: tuple[int, ...]
    archived_tags: int = 0
    archived_events: int = 0


class ImportPreview(FrozenModel):
    id: UUID
    source: str
    headers: tuple[str, ...]
    mapping: tuple[CustomerField | None, ...]
    offset: int
    limit: int
    total: int
    rows: tuple[ImportRow, ...]


def _key(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", value).casefold() if char.isalnum())


def _text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _guessed_mapping(headers: tuple[str, ...]) -> tuple[CustomerField | None, ...]:
    aliases = {_key(name): name for name in FIELD_LABELS}
    aliases.update({_key(label): name for name, label in FIELD_LABELS.items()})
    aliases.update(ALIASES)
    found: set[CustomerField] = set()
    result: list[CustomerField | None] = []
    for header in headers:
        field = aliases.get(_key(header))
        if field is not None and field not in found:
            found.add(field)
            result.append(field)
        else:
            result.append(None)
    return tuple(result)


def customer_identities(values: dict[CustomerField, str]) -> tuple[tuple[str, str], ...]:
    result: list[tuple[str, str]] = []
    email = _text(values.get("email", ""))
    if email:
        result.append(("邮箱", email))
    for field in ("phone", "whatsapp"):
        digits = "".join(char for char in _text(values.get(field, "")) if char.isdecimal())
        if digits:
            result.append(("电话或 WhatsApp", digits))
    company, name = _text(values.get("company", "")), _text(values.get("name", ""))
    if company and name:
        result.append(("公司与姓名", company + "\0" + name))
    elif company:
        result.append(("公司", company))
    elif name:
        result.append(("姓名", name))
    return tuple(dict.fromkeys(result))


@dataclass(frozen=True, slots=True)
class IndexedCustomer:
    id: int
    name: str
    company: str
    revision: str


def _customer_index(database: CustomerDatabase) -> dict[tuple[str, str], list[IndexedCustomer]]:
    try:
        with database.connect(read_only=True) as conn:
            return customer_index(conn)
    except DatabaseCompatibilityError as exc:
        if exc.code != "DATABASE_MISSING":
            raise
        return {}


def customer_index(conn: sqlite3.Connection) -> dict[tuple[str, str], list[IndexedCustomer]]:
    index: defaultdict[tuple[str, str], list[IndexedCustomer]] = defaultdict(list)
    for row in conn.execute("SELECT id,name,company,email,phone,whatsapp,updated_at FROM customers ORDER BY id"):
        customer = IndexedCustomer(int(row["id"]), row["name"] or "", row["company"] or "", row["updated_at"])
        keys = customer_identities({
            "name": customer.name, "company": customer.company, "email": row["email"] or "",
            "phone": row["phone"] or "", "whatsapp": row["whatsapp"] or "",
        })
        for key in keys:
            index[key].append(customer)
        if customer.name and customer.company:
            index["公司", _text(customer.company)].append(customer)
            index["姓名", _text(customer.name)].append(customer)
    return dict(index)


def _map_row(row: SheetRow, mapping: tuple[CustomerField | None, ...]) -> tuple[dict[CustomerField, str], tuple[str, ...]]:
    empty_fields = set(row.history.empty_fields) if row.history else set()
    values = {
        field: cell for field, cell in zip(mapping, row.cells)
        if field is not None and (cell.strip() or (row.history is not None and (cell or field in empty_fields)))
    }
    errors = list(row.issues)
    if len(row.cells) > len(mapping) and any(cell.strip() for cell in row.cells[len(mapping):]):
        errors.append("本行含有超出首行列数的值。")
    if row.history is None and not customer_identities(values):
        errors.append("需要邮箱、电话、WhatsApp、公司或姓名。")
    email = values.get("email")
    if row.history is None and email and not re.fullmatch(r"[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+", email.strip()):
        errors.append("邮箱格式不正确。")
    return values, tuple(errors)


class ImportPreviews:
    """Keep at most two temporary sheets in memory for the local workbench."""

    def __init__(self, database: CustomerDatabase) -> None:
        self.database = database
        self._sheets: dict[UUID, ImportSheet] = {}
        self._lock = Lock()

    def stage(self, sheet: ImportSheet) -> ImportPreview:
        identity = uuid4()
        mapping = ImportMapping(columns=_guessed_mapping(sheet.headers))
        preview = self._inspect(identity, sheet, mapping)
        with self._lock:
            if len(self._sheets) >= 2:
                del self._sheets[next(iter(self._sheets))]
            self._sheets[identity] = sheet
        return preview

    def inspect(self, identity: UUID, mapping: ImportMapping) -> ImportPreview:
        return self._inspect(identity, self.load(identity), mapping)

    def load(self, identity: UUID) -> ImportSheet:
        with self._lock:
            sheet = self._sheets.get(identity)
        if sheet is None:
            raise ImportFileError("预览已失效，请重新选择文件。", "IMPORT_PREVIEW_EXPIRED")
        return sheet

    def _inspect(self, identity: UUID, sheet: ImportSheet, mapping: ImportMapping) -> ImportPreview:
        rows, total = project_rows(sheet, mapping, _customer_index(self.database))
        return ImportPreview(
            id=identity, source=sheet.source, headers=sheet.headers, mapping=mapping.columns,
            offset=mapping.offset, limit=25, total=total, rows=rows,
        )


def project_rows(
    sheet: ImportSheet, mapping: ImportMapping, index: dict[tuple[str, str], list[IndexedCustomer]],
    selected: set[int] | None = None,
) -> tuple[tuple[ImportRow, ...], int]:
    mapped = [value for value in mapping.columns if value is not None]
    if len(mapping.columns) != len(sheet.headers) or len(set(mapped)) != len(mapped):
        raise ImportFileError("每列只能选择一个字段，同一字段不能重复映射。")
    staged = [(row, *_map_row(row, mapping.columns)) for row in sheet.rows]
    identity_rows: defaultdict[tuple[str, str], list[int]] = defaultdict(list)
    for row, values, errors in staged:
        if not errors:
            for key in customer_identities(values):
                identity_rows[key].append(row.number)

    page: list[ImportRow] = []
    visible = staged[mapping.offset:mapping.offset + 25] if selected is None else (item for item in staged if item[0].number in selected)
    for row, values, errors in visible:
        matches: dict[int, tuple[IndexedCustomer, list[str]]] = {}
        duplicate_rows: set[int] = set()
        for key in customer_identities(values):
            duplicate_rows.update(identity_rows[key][:26])
            for customer in index.get(key, ()):
                matches.setdefault(customer.id, (customer, []))[1].append(key[0])
        duplicates = tuple(
            DuplicateMatch(customer_id=customer.id, name=customer.name, company=customer.company, reasons=tuple(dict.fromkeys(reasons)))
            for customer, reasons in list(matches.values())[:50]
        )
        preview = ImportRow(
            number=row.number, values=values, errors=errors, duplicates=duplicates,
            same_file_rows=tuple(sorted(duplicate_rows - {row.number})[:25]),
            archived_tags=len(row.history.tags) if row.history else 0,
            archived_events=len(row.history.events) if row.history else 0,
        )
        digest = hashlib.sha256(canonical_json({
            "row": preview.model_dump(mode="json"),
            "history": row.history.model_dump(mode="json") if row.history else None,
            "matches": [[key, item.revision] for key, (item, _) in sorted(matches.items())],
        }).encode()).hexdigest()
        page.append(preview.model_copy(update={"revision": digest}))
    return tuple(page), len(staged)
