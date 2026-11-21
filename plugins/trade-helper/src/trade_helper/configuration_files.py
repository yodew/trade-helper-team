"""Atomic private JSON updates with optimistic checks and credential-safe backups."""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from pydantic import JsonValue, TypeAdapter, ValidationError

from .database_lock import database_lock
from .maintenance_models import MaintenanceError
from .private_files import write_private


@dataclass(frozen=True, slots=True)
class ConfigurationSnapshot:
    values: dict[str, JsonValue] = field(repr=False)
    raw: bytes | None = field(repr=False)


def read_configuration(path: Path) -> ConfigurationSnapshot:
    """Read without creating a file or exposing its content in failure messages."""
    try:
        if path.is_symlink():
            raise MaintenanceError("CONFIGURATION_SYMLINK", "配置文件是符号链接，已保留原文件；请先检查所选配置路径。")
        if not path.exists():
            return ConfigurationSnapshot({}, None)
        if path.stat().st_size > 1024 * 1024:
            raise MaintenanceError("CONFIGURATION_TOO_LARGE", "配置文件超出支持范围，已保留原文件。")
        raw = path.read_bytes()
        values = TypeAdapter(dict[str, JsonValue]).validate_json(raw)
        return ConfigurationSnapshot(values, raw)
    except (OSError, ValidationError):
        raise MaintenanceError("CONFIGURATION_INVALID", "配置文件无法读取或格式无效，未覆盖原文件。") from None


def write_configuration(path: Path, values: dict[str, JsonValue], original: ConfigurationSnapshot) -> None:
    """Commit only the read version; retain the original privately before replacement."""
    with database_lock(path):
        current = read_configuration(path)
        if (current.raw is None) != (original.raw is None) or not secrets.compare_digest(current.raw or b"", original.raw or b""):
            raise MaintenanceError("CONFIGURATION_CONFLICT", "配置已被其他入口修改，请重新加载后再保存。")
        if current.raw is not None:
            history = path.parent / ".settings-history" / f"{path.name}.{uuid4().hex}.bak"
            write_private(history, current.raw)
        content = (json.dumps(values, ensure_ascii=False, indent=2) + "\n").encode()
        write_private(path, content)
