"""Private local-service records, independent of business database migrations."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .config import workspace_dir
from .private_files import write_private
from .workbench_models import LaunchPlan, ServiceRecord, WorkbenchError


Model = TypeVar("Model", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class WorkbenchPaths:
    root: Path

    @classmethod
    def current(cls) -> WorkbenchPaths:
        return cls(workspace_dir() / "run/workbench")

    @property
    def record(self) -> Path:
        return self.root / "server.json"

    @property
    def service_lock(self) -> Path:
        return self.root / "service"

    @property
    def manager_lock(self) -> Path:
        return self.root / "lifecycle"


def read_private_model(path: Path, model: type[Model]) -> Model:
    try:
        info = path.stat()
        if path.is_symlink() or info.st_size > 16 * 1024:
            raise WorkbenchError("WORKBENCH_STATE_INVALID", "工作台状态文件无法安全读取，已保留原文件。")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise WorkbenchError("WORKBENCH_STATE_PERMISSIONS", "工作台状态文件权限不符合私有要求，已保留原文件。")
        return model.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        raise WorkbenchError("WORKBENCH_STATE_INVALID", "工作台状态文件无法识别，已保留原文件。") from None


def write_private_model(path: Path, model: LaunchPlan | ServiceRecord) -> None:
    values = model.model_dump(mode="json", exclude={"secret"})
    values["secret"] = model.secret.get_secret_value()
    write_private(path, json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode())
