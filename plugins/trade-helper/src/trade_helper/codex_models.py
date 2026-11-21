"""Typed wire boundaries and credential-free assistant views."""
from __future__ import annotations

from enum import Enum
from typing import ClassVar, Literal, final

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr


@final
class CodexError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code: str = code
        super().__init__(message)


class WireModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore", strict=True, hide_input_in_errors=True)


class RpcFault(WireModel):
    code: int
    message: SecretStr = Field(repr=False)


class WireMessage(WireModel):
    id: int | str | None = Field(default=None)
    method: str | None = None
    params: JsonValue = Field(default=None, repr=False)
    result: JsonValue = Field(default=None, repr=False)
    error: RpcFault | None = None


class InitializeResult(WireModel):
    userAgent: str = Field(min_length=1, max_length=2000, repr=False)


class AccountResult(WireModel):
    requiresOpenaiAuth: bool
    account: JsonValue = Field(default=None, repr=False)


class Profile(WireModel):
    id: str


class ThreadState(WireModel):
    type: Literal["idle", "active", "notLoaded", "systemError"]


class RemoteThread(WireModel):
    id: str = Field(min_length=1, max_length=200, repr=False)
    status: ThreadState


class ThreadResult(WireModel):
    thread: RemoteThread
    activePermissionProfile: Profile


class RemoteTurn(WireModel):
    id: str = Field(min_length=1, max_length=200, repr=False)
    status: Literal["inProgress", "completed", "interrupted", "failed"]


class TurnResult(WireModel):
    turn: RemoteTurn


class Delta(WireModel):
    threadId: str = Field(repr=False)
    turnId: str = Field(repr=False)
    itemId: str = Field(repr=False)
    delta: str = Field(max_length=262144)


class Completed(WireModel):
    threadId: str = Field(repr=False)
    turn: RemoteTurn


class ApprovalRequest(WireModel):
    threadId: str = Field(repr=False)
    turnId: str = Field(repr=False)
    itemId: str = Field(repr=False)


class AssistantState(str, Enum):
    DISCONNECTED = "disconnected"
    UNAVAILABLE = "unavailable"
    NEEDS_LOGIN = "needs_login"
    READY = "ready"
    RUNNING = "running"
    APPROVAL = "approval"
    CANCELLING = "cancelling"
    INCOMPATIBLE = "incompatible"
    ERROR = "error"


class ChatMessage(WireModel):
    id: str
    role: Literal["user", "assistant", "notice"]
    text: str


class ApprovalView(WireModel):
    id: str
    kind: Literal["command", "file", "permissions"]


class AssistantView(WireModel):
    state: AssistantState
    installed: bool
    cli_version: str = ""
    message: str = ""
    revision: int = 0
    login_directory: str = ""
    messages: tuple[ChatMessage, ...] = ()
    approvals: tuple[ApprovalView, ...] = ()


class PromptInput(WireModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    text: str = Field(min_length=1, max_length=8000, pattern=r"\S")


class ApprovalDecision(WireModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    decision: Literal["reject", "cancel"]


class AgentItem(WireModel):
    id: str = Field(repr=False)
    type: str
    text: str = Field(default="", max_length=262144)


class ItemCompleted(WireModel):
    threadId: str = Field(repr=False)
    turnId: str = Field(repr=False)
    item: AgentItem
