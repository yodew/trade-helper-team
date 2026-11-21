"""Immutable runtime generations and an atomic active-runtime selection.

The bootstrap remains standard-library-only so it can run before dependencies exist.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Final, Iterator, NamedTuple
from uuid import uuid4

from install_files import InstallationBusyError, atomic_write, exclusive_file_lock


class RuntimeSelectionError(RuntimeError):
    code = "RUNTIME_SELECTION_INVALID"


class RuntimeBusyError(RuntimeSelectionError):
    code = "DELIVERY_OR_MAINTENANCE_ACTIVE"


class RuntimeStage(NamedTuple):
    directory: Path
    fingerprint: str
    version: str
    reused: bool
    retain: bool = False


RUNTIME_SUFFIXES: Final = frozenset({".py", ".html", ".js", ".css", ".svg", ".png", ".woff2", ".json"})


_STAGE: ContextVar[RuntimeStage | None] = ContextVar("trade_helper_runtime_stage", default=None)


def managed_home() -> Path:
    return Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser().resolve()


def selection_path() -> Path:
    return managed_home() / "runtime-state.json"


def selected_runtime() -> Path:
    """Resolve a managed selection without creating paths or trusting external targets."""
    path = selection_path()
    if not path.exists():
        return managed_home() / "runtime"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if value["format_version"] != 1 or not isinstance(value["runtime"], str):
            raise RuntimeSelectionError("运行环境选择文件格式不兼容，请保留原文件并修复安装。")
        target = Path(value["runtime"])
        expected = managed_home() / "runtimes"
        if not target.is_absolute() or target.name != "runtime" or not re.fullmatch(r"[0-9a-f]{32}", target.parent.name):
            raise RuntimeSelectionError("运行环境选择路径无效，未修改原文件。")
        if target.parent.parent != expected or target.resolve().parent.parent != expected.resolve():
            raise RuntimeSelectionError("运行环境选择路径越出受管目录，未修改原文件。")
        return target
    except (OSError, ValueError, KeyError, TypeError):
        raise RuntimeSelectionError("无法读取运行环境选择文件，请保留原文件并修复安装。") from None


def runtime_directory() -> Path:
    stage = _STAGE.get()
    return stage.directory if stage else selected_runtime()


def runtime_python(directory: Path) -> Path:
    return next((path for path in (directory / "bin/python3", directory / "bin/python", directory / "Scripts/python.exe") if path.is_file()), directory / "bin/python3")


def reusing_runtime() -> bool:
    stage = _STAGE.get()
    return stage is not None and stage.reused


def _fingerprint(plugin: Path) -> str:
    digest = hashlib.sha256()
    sources = sorted(path for path in (plugin / "src").rglob("*") if path.is_file() and path.suffix in RUNTIME_SUFFIXES and "__pycache__" not in path.parts)
    paths = [plugin / "pyproject.toml", plugin / "uv.lock", *sources]
    for path in paths:
        if path.is_symlink():
            raise RuntimeSelectionError("运行代码包含符号链接，未切换运行环境。")
        digest.update(path.relative_to(plugin).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _healthy(directory: Path) -> bool:
    python = runtime_python(directory)
    if not python.is_file():
        return False
    try:
        result = subprocess.run([str(python), "-m", "trade_helper.cli", "healthcheck", "--json"], capture_output=True, check=False, timeout=15)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@contextmanager
def staged_runtime(plugin: Path, version: str, *, dry_run: bool, force: bool = False) -> Iterator[None]:
    """Build in its permanent generation path; activation never renames a virtualenv."""
    if dry_run:
        yield
        return
    active = selected_runtime()
    fingerprint = _fingerprint(plugin)
    reused = False
    if selection_path().is_file() and not force:
        try:
            metadata = json.loads(selection_path().read_text(encoding="utf-8"))
            reused = metadata.get("fingerprint") == fingerprint and _healthy(active)
        except (OSError, ValueError):
            raise RuntimeSelectionError("运行环境选择文件已变化，请重试。") from None
    directory = active if reused else managed_home() / "runtimes" / uuid4().hex / "runtime"
    token = _STAGE.set(RuntimeStage(directory, fingerprint, version, reused))
    try:
        yield
    finally:
        current = _STAGE.get()
        _STAGE.reset(token)
        if current is not None and not current.retain and not reused and directory.exists() and selected_runtime() != directory:
            shutil.rmtree(directory.parent)


def retain_candidate_for_recovery() -> None:
    """Keep a candidate referenced by registrations whose rollback failed."""
    stage = _STAGE.get()
    if stage is not None:
        _STAGE.set(stage._replace(retain=True))


def activate_runtime() -> None:
    """Called inside the registration rollback transaction after all checks pass."""
    stage = _STAGE.get()
    if stage is None or stage.reused:
        return
    if not runtime_python(stage.directory).is_file():
        raise RuntimeSelectionError("候选运行环境缺少 Python，未切换原环境。")
    previous = selected_runtime()
    value = {
        "format_version": 1, "runtime": str(stage.directory), "fingerprint": stage.fingerprint,
        "version": stage.version, "previous_runtime": str(previous),
    }
    atomic_write(selection_path(), (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


@contextmanager
def activation_guard(*, dry_run: bool) -> Iterator[None]:
    """Use the database delivery/maintenance protocol before changing registrations."""
    if dry_run:
        yield
        return
    home = managed_home()
    config_path = Path(os.getenv("TRADE_HELPER_CONFIG", str(home / "config/trade-helper.json"))).expanduser()
    try:
        config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
        database = Path(str(config.get("customer_db", home / "data/customers.sqlite"))).expanduser().resolve()
    except (OSError, ValueError, AttributeError):
        raise RuntimeSelectionError("无法读取数据库位置，未切换运行环境。") from None
    # This filename is also owned by trade_helper.database_lock.delivery_maintenance_lock.
    gate = database.with_name(f".{database.name}.delivery-maintenance.trade-helper.lock")
    try:
        with exclusive_file_lock(home / ".runtime-activity.trade-helper.lock"), exclusive_file_lock(gate):
            yield
    except InstallationBusyError:
        raise RuntimeBusyError("邮件投递或数据维护正在进行，未切换运行环境，请完成后重试。") from None
