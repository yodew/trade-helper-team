"""Stage researched candidates separately and confirm inserts under the customer write lock."""

from __future__ import annotations

import hashlib
import sqlite3
import unicodedata
from datetime import date, datetime, timezone
from typing import TypedDict, final
from uuid import uuid4

from pydantic import ValidationError

from .customer_operations import CustomerEvent, append_event, insert_customer
from .customer_time import business_date, next_customer_timestamp
from .database import CustomerDatabase
from .database_schema import DatabaseCompatibilityError
from .database_values import normalize
from .lead_research import score_lead_batch
from .lead_workflow_models import LeadBatch, LeadConfirmation, LeadDuplicate, LeadError, LeadPreview, LeadSelection, RankedLead, ResearchBatchInput
from .private_files import write_private


def _identity(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _numbers(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", value) if char.isdecimal())


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


class BatchSummary(TypedDict):
    id: str
    product: str
    staged_at: str
    count: int


@final
class LeadWorkflow:
    def __init__(self, database: CustomerDatabase) -> None:
        self.database = database
        self.directory = database.path.with_name(database.path.name + ".leads")

    def today(self) -> date:
        return business_date(datetime.now(timezone.utc), self.database.timezone_name)

    def stage(self, payload: ResearchBatchInput) -> LeadBatch:
        if self.directory.is_symlink():
            raise LeadError("LEAD_STORE_INVALID", "候选目录不可用，请检查数据路径。")
        today = self.today()
        reference = payload.research_request.as_of_date or today
        if reference > today:
            raise LeadError("LEAD_DATE_INVALID", "研究基准日不能晚于今天。")
        request, ranked, deduplicated = score_lead_batch(
            payload.research_request.model_dump(mode="json") | {"as_of_date": reference.isoformat()},
            [item.model_dump(mode="json") for item in payload.candidates],
        )
        batch = LeadBatch.model_validate({
            "id": uuid4().hex,
            "request": request,
            "staged_at": today,
            "candidates": ranked,
            "deduplicated": deduplicated,
        })
        write_private(self.directory / (batch.id + ".json"), batch.model_dump_json().encode())
        return batch

    def load(self, batch_id: str) -> LeadBatch:
        path = self.directory / (batch_id + ".json")
        if self.directory.is_symlink() or path.is_symlink():
            raise LeadError("LEAD_STORE_INVALID", "候选目录或文件不可用，请检查数据路径。")
        try:
            with path.open("rb") as stream:
                content = stream.read(2 * 1024 * 1024 + 1)
            if len(content) > 2 * 1024 * 1024:
                raise LeadError("LEAD_STORE_INVALID", "候选文件超出支持范围。")
            batch = LeadBatch.model_validate_json(content)
            if batch.id != batch_id:
                raise LeadError("LEAD_STORE_INVALID", "候选批次与存储记录不一致。")
            return batch
        except FileNotFoundError:
            raise LeadError("LEAD_NOT_FOUND", "候选批次不存在，请刷新。") from None
        except ValidationError:
            raise LeadError("LEAD_STORE_INVALID", "候选文件无法读取或版本不兼容，原文件已保留。") from None

    def batches(self) -> list[BatchSummary]:
        if self.directory.is_symlink():
            raise LeadError("LEAD_STORE_INVALID", "候选目录不可用，请检查数据路径。")
        paths = sorted(self.directory.glob("*.json"), key=lambda item: item.lstat().st_mtime_ns, reverse=True)
        return [
            {"id": batch.id, "product": batch.request.product, "staged_at": batch.staged_at.isoformat(), "count": len(batch.candidates)}
            for path in paths[:50] if len(path.stem) == 32 and all(char in "0123456789abcdef" for char in path.stem)
            for batch in [self.load(path.stem)]
        ]

    def preview(self, selection: LeadSelection) -> LeadPreview:
        batch, lead = self._selected(selection)
        try:
            with self.database.connect(read_only=True) as conn:
                return self._preview(batch, lead, conn)
        except DatabaseCompatibilityError as exc:
            if exc.code != "DATABASE_MISSING":
                raise
            return self._preview(batch, lead, None)

    def confirm(self, confirmation: LeadConfirmation) -> int:
        batch, lead = self._selected(confirmation)
        before = self.preview(confirmation)
        if before.imported_customer_id is not None or before.duplicates:
            raise LeadError("LEAD_DUPLICATE", "发现已有客户，未新增。请重新查看预览。")
        if before.revision != confirmation.revision:
            raise LeadError("LEAD_PREVIEW_CHANGED", "候选预览已变化，请重新核对。")
        self.database.initialize()
        with self.database.connect() as conn:
            _ = conn.execute("BEGIN IMMEDIATE")
            preview = self._preview(batch, lead, conn)
            if preview.imported_customer_id is not None or preview.duplicates:
                raise LeadError("LEAD_DUPLICATE", "发现已有客户，未新增。请重新查看预览。")
            if preview.revision != confirmation.revision:
                raise LeadError("LEAD_PREVIEW_CHANGED", "候选预览已变化，请重新核对。")
            fields = {key: normalize(value) for key, value in preview.fields.items()}
            customer_id = insert_customer(conn, fields, next_customer_timestamp())
            receipt = f"{batch.id}/{lead.candidate_id}"
            _ = append_event(conn, CustomerEvent(customer_id, "lead_import", receipt, timezone_name=self.database.timezone_name))
            conn.commit()
            return customer_id

    def _selected(self, selection: LeadSelection) -> tuple[LeadBatch, RankedLead]:
        batch = self.load(selection.batch_id)
        for lead in batch.candidates:
            if lead.candidate_id == selection.candidate_id:
                return batch, lead
        raise LeadError("LEAD_NOT_FOUND", "候选不存在，请刷新批次。")

    def _preview(self, batch: LeadBatch, lead: RankedLead, conn: sqlite3.Connection | None) -> LeadPreview:
        fields, warnings = _customer_fields(batch, lead, self.today())
        duplicates: tuple[LeadDuplicate, ...] = ()
        imported = None
        if conn is not None:
            duplicates = _find_duplicates(conn, lead)
            row = conn.execute(
                "SELECT customer_id FROM customer_events WHERE event_type='lead_import' AND content=? ORDER BY id LIMIT 1",
                (f"{batch.id}/{lead.candidate_id}",),
            ).fetchone()
            if row is not None:
                imported = int(row["customer_id"])
        preview = LeadPreview(
            selection=LeadSelection(batch_id=batch.id, candidate_id=lead.candidate_id),
            revision="",
            fields=fields,
            duplicates=duplicates,
            warnings=warnings,
            imported_customer_id=imported,
        )
        digest = hashlib.sha256((preview.model_dump_json() + lead.model_dump_json()).encode()).hexdigest()
        return preview.model_copy(update={"revision": digest})


def _find_duplicates(conn: sqlite3.Connection, lead: RankedLead) -> tuple[LeadDuplicate, ...]:
    emails = {_identity(item.value) for item in lead.contacts if item.type == "email"}
    phones = {_numbers(item.value) for item in lead.contacts if item.type in {"phone", "whatsapp"}} - {""}
    company = _identity(lead.company)
    results: list[LeadDuplicate] = []
    for row in conn.execute("SELECT id, company, email, phone, whatsapp FROM customers ORDER BY id"):
        reasons: list[str] = []
        if _identity(row["company"] or "") == company:
            reasons.append("公司名称")
        if _identity(row["email"] or "") in emails:
            reasons.append("邮箱")
        if phones.intersection(_numbers(row[field] or "") for field in ("phone", "whatsapp")):
            reasons.append("电话或 WhatsApp")
        if reasons:
            results.append(LeadDuplicate(id=row["id"], company=row["company"] or "", reasons=tuple(reasons)))
    return tuple(results)


def _customer_fields(batch: LeadBatch, lead: RankedLead, today: date) -> tuple[dict[str, str], tuple[str, ...]]:
    warnings: list[str] = []
    if lead.confidence in {"review", "insufficient"}:
        warnings.append("候选置信度较低，请核对公司身份和证据。")
    latest = _date(lead.most_recent_demand_date)
    window = round(batch.request.timeframe_months * 365.25 / 12)
    if latest is None:
        warnings.append("缺少带日期的公司需求证据。")
    elif not 0 <= (today - latest).days <= window:
        warnings.append("公司需求证据已超出当前时间范围。")
    reference = batch.request.as_of_date or batch.staged_at
    if (today - reference).days > 90:
        warnings.append("研究基准距今已超过90天，请重新验证。")

    fields = {
        "company": lead.company,
        "country": lead.country,
        "source": "potential-customer-research",
        "stage": "potential customer",
        "interested_products": batch.request.product,
    }
    sources = list(dict.fromkeys(item.url for item in lead.evidence))
    omitted = False
    for contact in sorted(lead.contacts, key=lambda item: item.verification_status != "verified_official_domain"):
        if contact.type not in {"email", "phone", "whatsapp"}:
            continue
        verified = _date(contact.last_verified_date)
        if (
            verified is None or not 0 <= (today - verified).days <= 90
            or contact.guessed or contact.pattern_inferred
            or contact.verification_status not in {"verified_official_domain", "verified_public_source"}
        ):
            omitted = True
            continue
        _ = fields.setdefault(contact.type, contact.value)
        sources.append(contact.source_url)
    if omitted:
        warnings.append("部分联系方式缺少有效验证日期、已过期或待核实，仅保留在候选中。")
    fields["notes"] = "；".join((
        f"潜客研究日期 {reference.isoformat()}",
        f"评分 {lead.score}/100",
        "来源 " + " ".join(list(dict.fromkeys(sources))[:5]) if sources else "无可用来源",
    ))
    return fields, tuple(warnings)
