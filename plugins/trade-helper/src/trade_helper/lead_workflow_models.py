"""Validated records used by candidate staging and promotion."""

from __future__ import annotations

from datetime import date
from typing import Annotated, ClassVar, Literal, final
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from pydantic_core import PydanticCustomError

from .database_values import CustomerError


@final
class LeadError(CustomerError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class LeadModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


def public_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        if parts.scheme in {"https", "http"} and parts.hostname and parts.username is None:
            return value
    except ValueError as exc:
        raise PydanticCustomError("lead_source_url", "Expected an HTTP(S) source URL without credentials.") from exc
    raise PydanticCustomError("lead_source_url", "Expected an HTTP(S) source URL without credentials.")


SourceUrl = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048), AfterValidator(public_url)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)]
RequiredText = Annotated[ShortText, StringConstraints(min_length=1)]
DateText = Annotated[str, StringConstraints(pattern=r"^(\d{4}-\d{2}-\d{2})?$", max_length=10)]
BatchId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
CandidateId = Annotated[str, StringConstraints(pattern=r"^lead-[a-f0-9]{10}$")]


class ResearchRequest(LeadModel):
    product: RequiredText
    target_country: ShortText = ""
    timeframe_months: int = Field(default=12, ge=1, le=60)
    max_results: int = Field(default=10, ge=1, le=25)
    as_of_date: date | None = None


class Evidence(LeadModel):
    url: SourceUrl
    title: ShortText = ""
    source_type: ShortText = "other"
    summary: str = Field(default="", max_length=1000)
    event_date: DateText = ""
    product_relevance: ShortText = "unrelated"


class Contact(LeadModel):
    type: Literal["email", "phone", "whatsapp", "contact_page", "company_social"]
    value: RequiredText
    source_url: SourceUrl
    public_business_contact: bool = False
    verification_status: ShortText = ""
    last_verified_date: DateText = ""
    business_role: ShortText = ""
    guessed: bool = False
    pattern_inferred: bool = False


class ContactResearch(LeadModel):
    attempted: bool = False
    searched_at: DateText = ""
    email_status: Literal["verified", "not_found", "conflict", "not_attempted"] = "not_attempted"
    channels_checked: tuple[ShortText, ...] = Field(default=(), max_length=20)
    pages_checked: tuple[SourceUrl, ...] = Field(default=(), max_length=20)
    notes: str = Field(default="", max_length=1000)


class CandidateInput(LeadModel):
    company: RequiredText
    country: ShortText = ""
    website: Literal[""] | SourceUrl = ""
    business_roles: tuple[ShortText, ...] = Field(default=(), max_length=10)
    contacts: tuple[Contact, ...] = Field(default=(), max_length=50)
    evidence: tuple[Evidence, ...] = Field(default=(), max_length=50)
    contact_research: ContactResearch = Field(default_factory=ContactResearch)
    risk_flags: tuple[ShortText, ...] = Field(default=(), max_length=30)


class ResearchBatchInput(LeadModel):
    research_request: ResearchRequest
    candidates: tuple[CandidateInput, ...] = Field(min_length=1, max_length=50)


class RankedLead(CandidateInput):
    candidate_id: CandidateId
    score: int = Field(ge=0, le=100)
    confidence: Literal["high", "medium", "review", "insufficient"]
    most_recent_demand_date: DateText
    gaps: tuple[str, ...]
    email_status: Literal["verified", "not_found", "conflict", "not_attempted"]


class LeadBatch(LeadModel):
    version: Literal[1] = 1
    id: BatchId
    request: ResearchRequest
    staged_at: date
    candidates: tuple[RankedLead, ...]
    deduplicated: int


class LeadBatchSelection(LeadModel):
    batch_id: BatchId


class LeadSelection(LeadBatchSelection):
    candidate_id: CandidateId


class LeadConfirmation(LeadSelection):
    revision: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    reviewed: Literal[True]


class LeadDuplicate(LeadModel):
    id: int
    company: str
    reasons: tuple[str, ...]


class LeadPreview(LeadModel):
    selection: LeadSelection
    revision: str
    fields: dict[str, str]
    duplicates: tuple[LeadDuplicate, ...]
    warnings: tuple[str, ...]
    imported_customer_id: int | None = None
