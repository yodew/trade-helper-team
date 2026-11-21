"""Private service identity and public lifecycle results are distinct contracts."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class WorkbenchError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class DatabaseSelection(FrozenModel):
    customer_db: Path
    business_timezone: str


class LaunchPlan(FrozenModel):
    instance_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    secret: SecretStr = Field(min_length=43, max_length=43)
    requested_port: int = Field(default=0, ge=0, le=65535)
    customer_db: Path
    timezone_name: str = "Asia/Shanghai"


class ServiceRecord(FrozenModel):
    protocol: int = Field(default=1, ge=1, le=1)
    instance_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    secret: SecretStr = Field(min_length=43, max_length=43)
    port: int = Field(ge=1, le=65535)
    pid: int = Field(gt=0)
    started_at: datetime
    customer_db: Path

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class IdentityProof(FrozenModel):
    instance_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    pid: int = Field(gt=0)
    signature: str = Field(pattern=r"^[a-f0-9]{64}$")
    server_nonce: str = Field(min_length=43, max_length=43)


class BootstrapGrant(FrozenModel):
    nonce: SecretStr = Field(min_length=43, max_length=43)


class ControlAction(str, Enum):
    OPEN = "open"
    STOP = "stop"


class ServiceState(str, Enum):
    STOPPED = "stopped"
    RUNNING = "running"
    UNVERIFIED = "unverified"


class WorkbenchStatus(FrozenModel):
    status: ServiceState
    url: str = ""
    pid: int | None = None
    instance_id: str = ""
    opened: bool = False
    launch_document: str = ""
