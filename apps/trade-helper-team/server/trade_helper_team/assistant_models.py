"""Typed assistant inputs, statuses and outputs."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    WithJsonSchema,
)

Kind = Literal["mail", "leads", "connection_check"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ProgressKind = Literal[
    "preparing", "attachments_ready", "connecting", "started", "search_started", "search_completed",
    "page_started", "page_completed", "processing", "writing", "validating",
]
Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)
]


class LeadTask(BaseModel):
    """Search criteria chosen by the administrator."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    product: Short
    market: Short
    customer_type: Short
    freshness_months: Annotated[int, Field(ge=1, le=36)] = 12
    limit: Annotated[int, Field(ge=1, le=20)] = 10


class DraftTask(BaseModel):
    """A private draft and limited user instructions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    draft_id: UUID
    purpose: Literal["sample", "outreach", "follow_up", "reply", "rewrite"]
    instructions: Annotated[str, StringConstraints(max_length=4000)] = ""


class DraftSuggestion(BaseModel):
    """The assistant returns text only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: Annotated[
        str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\r\n]+$")
    ]
    body: Annotated[str, StringConstraints(min_length=1, max_length=50000)]
    attachment_note: Annotated[str, StringConstraints(max_length=1000)]


class Evidence(BaseModel):
    """A source the administrator can verify."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: Annotated[
        HttpUrl,
        WithJsonSchema({"type": "string", "description": "An HTTP(S) source URL."}),
    ]
    explanation: Annotated[str, StringConstraints(min_length=1, max_length=1200)]
    checked_at: Annotated[
        date,
        WithJsonSchema(
            {"type": "string", "description": "Date checked in YYYY-MM-DD format."}
        ),
    ]


class CandidateDetails(BaseModel):
    """One AI-proposed company with evidence and verification status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    market: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    relevance: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    contact: Annotated[str, StringConstraints(max_length=150)]
    email: Annotated[str, StringConstraints(max_length=254)]
    verified: bool
    evidence: Annotated[tuple[Evidence, ...], Field(min_length=1, max_length=10)]


class LeadResult(BaseModel):
    """Assistant search result with a bounded number of candidates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    candidates: Annotated[tuple[CandidateDetails, ...], Field(max_length=20)]


class Job(BaseModel):
    """Owned job status."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    kind: Kind
    status: JobStatus
    reason: str | None
    created_at: datetime
    actual_model: str | None = None
    requested_effort: str | None = None
    can_retry: bool = False
    attachment_note: str | None = None


class ProgressEvent(BaseModel):
    """One user-visible event recorded during a task."""

    model_config = ConfigDict(frozen=True)

    kind: ProgressKind
    at: datetime
    detail: str | None = None


class DraftPreview(BaseModel):
    subject: str = Field(default="", max_length=255)
    body: str = Field(default="", max_length=50000)


class JobProgress(Job):
    """A single replaceable snapshot. Only the owner can read it."""

    server_at: datetime
    worker_at: datetime | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    ai_at: datetime | None = None
    searches: int = 0
    sites: int = 0
    output_chars: int = 0
    omitted: int = 0
    events: tuple[ProgressEvent, ...] = ()
    preview: DraftPreview | None = None


class LeadJob(Job):
    """A research request alongside its execution status."""

    criteria: LeadTask | None


class LeadJobPage(BaseModel):
    """A page of research requests in descending submission order."""

    items: tuple[LeadJob, ...]
    has_more: bool


class Candidate(BaseModel):
    """A candidate after validation and deduplication."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    details: CandidateDetails
    status: Literal["unreviewed", "recorded", "exists", "failed"]
    customer_id: UUID | None
    similar_companies: tuple[str, ...] = ()


class CandidatePage(BaseModel):
    """A page of candidates from one completed task."""

    items: tuple[Candidate, ...]
    has_more: bool


class ConnectionCheck(BaseModel):
    """Minimal structured answer from a real Codex generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ok"]
