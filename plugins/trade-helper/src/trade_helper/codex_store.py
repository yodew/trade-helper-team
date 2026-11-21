"""Private mapping from this workbench's assistant to its own Codex thread."""
from __future__ import annotations

from typing import ClassVar, Literal, final
from uuid import uuid4

from pydantic import ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

from .codex_launch import AssistantPaths
from .codex_models import CodexError, WireModel
from .configuration_files import read_configuration, write_configuration
from .maintenance_models import MaintenanceError


class SessionBinding(WireModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="allow", hide_input_in_errors=True)
    version: Literal[1] = 1
    local_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    thread_id: str = Field(min_length=1, max_length=200, repr=False)


@final
class SessionStore:
    def __init__(self, paths: AssistantPaths) -> None:
        self.path = paths.root / "session.json"

    def load(self) -> SessionBinding | None:
        try:
            snapshot = read_configuration(self.path)
            return SessionBinding.model_validate(snapshot.values) if snapshot.raw is not None else None
        except (ValidationError, MaintenanceError):
            raise CodexError("CODEX_SESSION_INVALID", "助手会话映射无法读取或版本不兼容，已保留原文件。") from None

    def bind(self, thread_id: str) -> None:
        try:
            snapshot = read_configuration(self.path)
            if snapshot.raw is not None:
                current = SessionBinding.model_validate(snapshot.values)
                if current.thread_id != thread_id:
                    raise CodexError("CODEX_SESSION_CONFLICT", "助手会话映射已变化，未覆盖已有对话，请重新连接。")
                return
            binding = SessionBinding(local_id=uuid4().hex, thread_id=thread_id)
            values = TypeAdapter(dict[str, JsonValue]).validate_python(binding.model_dump(mode="json"))
            write_configuration(self.path, values, snapshot)
        except (ValidationError, MaintenanceError, OSError):
            raise CodexError("CODEX_SESSION_INVALID", "助手会话映射无法保存，已保留原文件。") from None
