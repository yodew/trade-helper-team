"""Workbench preview ownership and read-only delivery recovery."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, ClassVar, TypedDict, final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints

from .database import CustomerDatabase
from .database_schema import DatabaseCompatibilityError
from .email_models import EmailRecipient, SendRequest, SendResponse
from .email_service import create_send_plan, send_plan
from .email_values import EmailPlanError

PathText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]


class ComposeMail(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    customer_ids: tuple[PositiveInt, ...] = Field(min_length=1, max_length=100)
    sample_directory: PathText
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24000)]
    replaces: UUID | None = None


class MailPreview(BaseModel):
    plan_id: UUID
    expires_at: str
    messages: tuple[EmailRecipient, ...]
    files: tuple[str, ...]
    total_bytes: int
    skipped: tuple[PositiveInt, ...]


class MailDeliveryProjection(TypedDict):
    customer_id: int
    status: str


class MailHistoryEntry(TypedDict):
    plan_id: str
    status: str
    created_at: str
    sent: int
    failed: int
    unattempted: int
    uncertain: int
    deliveries: list[MailDeliveryProjection]


@final
class WorkbenchMail:
    def __init__(self, database: CustomerDatabase) -> None:
        self.database = database
        self._lock = Lock()
        self._pending: OrderedDict[UUID, SendRequest] = OrderedDict()

    def preview(self, input_data: ComposeMail) -> MailPreview:
        # Revision and taking a confirmation are serialized, including across browser tabs.
        with self._lock:
            previous = self._pending.get(input_data.replaces) if input_data.replaces is not None else None
            if input_data.replaces is not None and previous is None:
                raise EmailPlanError("The previous preview is no longer available in this session.")
            path = Path(input_data.sample_directory).expanduser()
            if not path.is_absolute():
                raise EmailPlanError("An absolute sample folder is required.")
            value = create_send_plan(
                sample_dir=path,
                subject_template=input_data.subject,
                body_template=input_data.body,
                customer_ids=list(input_data.customer_ids),
                customer_db=self.database.path,
                replace_preview=previous,
                single_attempt=True,
            )
            preview = MailPreview.model_validate({
                **value,
                "files": value["attachment"]["files"],
                "total_bytes": value["attachment"]["total_bytes"],
                "skipped": [item["customer_id"] for item in value["skipped"]],
            })
            if input_data.replaces is not None:
                del self._pending[input_data.replaces]
            self._pending[preview.plan_id] = SendRequest(
                str(preview.plan_id), value["confirmation_token"], customer_db=self.database.path,
            )
            if len(self._pending) > 50:
                self._pending.popitem(last=False)
            return preview

    def confirm(self, plan_id: UUID) -> SendResponse:
        with self._lock:
            request = self._pending.pop(plan_id, None)
        if request is None:
            raise EmailPlanError("This preview cannot be confirmed again. Inspect the delivery history.")
        return send_plan(request.plan_id, request.confirmation_token, customer_db=self.database.path)

    def history(self) -> list[MailHistoryEntry]:
        """Project durable outcomes, including an interrupted SMTP attempt, without sending."""
        try:
            with self.database.connect(read_only=True) as conn:
                plans = conn.execute(
                    "SELECT id,status,created_at,expires_at FROM send_plans "
                    "WHERE status<>'superseded' ORDER BY created_at DESC, rowid DESC LIMIT 30"
                ).fetchall()
                result: list[MailHistoryEntry] = []
                for row in plans:
                    counts = {status: count for status, count in conn.execute(
                        "SELECT status,COUNT(*) FROM email_deliveries WHERE plan_id=? GROUP BY status", (row["id"],),
                    )}
                    status = str(row["status"])
                    if status == "previewed":
                        try:
                            expires = datetime.fromisoformat(row["expires_at"])
                        except ValueError:
                            status = "preview_unavailable"
                        else:
                            if expires < datetime.now(expires.tzinfo):
                                status = "expired"
                    if counts.get("sending") or counts.get("unknown") or status == "sending":
                        status = "needs_review"
                    deliveries: list[MailDeliveryProjection] = [
                        {"customer_id": int(item["customer_id"]), "status": "unknown" if item["status"] == "sending" else str(item["status"])}
                        for item in conn.execute(
                            "SELECT customer_id,status FROM email_deliveries WHERE plan_id=? ORDER BY id LIMIT 100", (row["id"],),
                        )
                    ]
                    result.append({
                        "plan_id": str(row["id"]), "status": status, "created_at": str(row["created_at"]),
                        "sent": counts.get("sent", 0), "failed": counts.get("failed", 0),
                        "unattempted": counts.get("pending", 0),
                        "uncertain": counts.get("sending", 0) + counts.get("unknown", 0),
                        "deliveries": deliveries,
                    })
                return result
        except DatabaseCompatibilityError as exc:
            if exc.code == "DATABASE_MISSING":
                return []
            raise
