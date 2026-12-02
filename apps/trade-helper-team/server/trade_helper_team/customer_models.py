"""Validated customer records shared by API and import workflows."""

import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator

Stage = Literal["new", "contacted", "negotiating", "won", "closed"]
ManualFollowUpType = Literal["manual", "phone", "instant_message", "meeting"]
FollowUpType = ManualFollowUpType | Literal["email_sent", "email_reply_sent"]
Company = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Market = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]

def normalize_tag(value: str) -> str:
    """Apply the same Unicode normalization to labels and search terms."""
    return unicodedata.normalize("NFKC", value).strip()


def normalize_tag_input(value: object) -> object:
    """Leave invalid types for Pydantic's string validator."""
    return normalize_tag(value) if isinstance(value, str) else value


CustomerTag = Annotated[
    str,
    StringConstraints(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f\x7f;]+$"),
    BeforeValidator(normalize_tag_input),
]

class Contact(BaseModel):
    """Company contact information."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
    ]
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            max_length=254,
            pattern=r"^(|[^\s@]+@[^\s@]+\.[^\s@]+)$",
        ),
    ] = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""


class CustomerFields(BaseModel):
    """Editable company information."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company: Company
    market: Market
    stage: Stage = "new"
    notes: Annotated[str, StringConstraints(max_length=8000)] = ""
    next_follow_up: AwareDatetime | None = None
    contacts: Annotated[tuple[Contact, ...], Field(max_length=30)] = ()
    tags: Annotated[tuple[CustomerTag, ...], Field(max_length=20)] = ()

    @field_validator("tags")
    @classmethod
    def unique_tags(cls, tags: tuple[str, ...]) -> tuple[str, ...]:
        """Preserve the first display label for each normalized key."""
        unique: dict[str, str] = {}
        for tag in tags:
            unique.setdefault(tag.casefold(), tag)
        return tuple(unique.values())


class CustomerUpdate(CustomerFields):
    """A replacement based on the currently displayed customer version."""

    version: Annotated[int, Field(ge=1)]


class FollowUpSummary(BaseModel):
    """The text and timestamp of one follow-up."""

    model_config = ConfigDict(frozen=True)

    body: str
    created_at: datetime
    event_type: FollowUpType


class Customer(CustomerFields):
    """A customer record with identity and current ownership."""

    id: UUID
    owner_id: UUID | None
    owner_name: str | None
    version: int
    latest_follow_up: FollowUpSummary | None = None


class FollowUpInput(BaseModel):
    """A follow-up note and optional change to the next reminder."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    body: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
    ]
    event_type: ManualFollowUpType = "manual"
    next_follow_up: AwareDatetime | None = None


class FollowUp(FollowUpSummary):
    """A recorded follow-up."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    actor_id: UUID


class FollowUpActivity(FollowUpSummary):
    """A follow-up shown alongside its customer in the activity list."""

    id: UUID
    customer_id: UUID
    company: str


class Handoff(BaseModel):
    """Transfer selected customers to one enabled employee."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_ids: Annotated[frozenset[UUID], Field(min_length=1, max_length=100)]
    owner_id: UUID


class HandoffRecord(BaseModel):
    """An administrator-visible ownership change."""

    model_config = ConfigDict(frozen=True)

    id: int
    previous_owner: str | None
    owner: str
    actor: str
    created_at: datetime
