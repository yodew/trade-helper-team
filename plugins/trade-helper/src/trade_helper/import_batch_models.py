"""Typed single-use import submission and its reversible receipt."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic_core import PydanticCustomError
from pydantic import Field, StrictBool, StringConstraints, model_validator

from .import_preview import ImportMapping
from .workbench_customer_models import CustomerField
from .workbench_models import FrozenModel


class ImportChoice(FrozenModel):
    number: int = Field(ge=2, le=10001)
    action: Literal["new", "merge", "skip"]
    revision: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    target_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_merge_target(self) -> ImportChoice:
        if (self.action == "merge") != (self.target_id is not None):
            raise PydanticCustomError("import_target", "合并需要明确选择现有客户。")
        return self


class ImportSubmission(ImportMapping):
    confirmed: StrictBool
    decisions: tuple[ImportChoice, ...] = Field(min_length=1, max_length=10000)


class ImportChange(FrozenModel):
    number: int
    customer_id: int
    action: Literal["new", "merge"]
    revision: str
    previous: dict[CustomerField, str | None]
    fingerprint: str
    tags: dict[int, str] = Field(default_factory=dict)
    events: dict[int, str] = Field(default_factory=dict)


class ImportReceipt(FrozenModel):
    id: UUID
    created_at: str
    undone_at: str | None = None
    inserted: int
    merged: int
    skipped: int


class ImportUndo(FrozenModel):
    confirmed: StrictBool
