"""Public settings contracts never return authentication secrets or confirmation hashes."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, SecretStr

from .workbench_models import FrozenModel

Theme = Literal["light", "dark"]
BackupId = Annotated[str, Field(pattern=r"^customers-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}\.sqlite$")]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Preferences(FrozenModel):
    theme: Theme
    revision: Revision


class PreferenceChange(FrozenModel):
    theme: Theme
    expected_revision: Revision


class SettingsStatus(FrozenModel):
    version: str
    service_url: str
    customer_db: str
    backups_dir: str
    business_timezone: str
    database_status: Literal["ready", "missing", "needs_attention"]
    database_message: str


class SenderView(FrozenModel):
    configured: bool
    revision: Revision
    host: str = ""
    port: int = 587
    username: str = ""
    from_email: str = ""
    from_name: str = ""
    reply_to: str = ""
    sender_company: str = ""
    transport: Literal["starttls", "ssl", "plain"] = "starttls"
    has_password: bool = False
    environment_available: bool = False


class SenderChange(FrozenModel):
    expected_revision: Revision
    host: str = Field(min_length=1, max_length=500, pattern=r"^[^\s]+$")
    port: int = Field(ge=1, le=65535)
    username: str = Field(default="", max_length=500)
    password: SecretStr = Field(default=SecretStr(""), max_length=1000)
    from_email: str = Field(min_length=1, max_length=500)
    from_name: str = Field(default="", max_length=500)
    reply_to: str = Field(default="", max_length=500)
    sender_company: str = Field(default="", max_length=500)
    transport: Literal["starttls", "ssl", "plain"]


class BackupItem(FrozenModel):
    id: BackupId
    created_at: str
    byte_count: int


class BackupPage(FrozenModel):
    items: tuple[BackupItem, ...]


class CountItem(FrozenModel):
    table: str
    rows: int


class RestoreSelection(FrozenModel):
    backup_id: BackupId


class RestoreProposal(FrozenModel):
    backup_id: BackupId
    preview_id: str
    current_counts: tuple[CountItem, ...]
    backup_counts: tuple[CountItem, ...]


class RestoreConfirmation(RestoreSelection):
    preview_id: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirmed: Literal[True]


class RestoreCompleted(FrozenModel):
    restored_backup_id: BackupId
    safety_backup_id: BackupId
