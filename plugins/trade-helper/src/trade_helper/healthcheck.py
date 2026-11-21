"""Read-only environment inspection using the stable installer result protocol."""

from __future__ import annotations

import os
import re
import shutil
import site
import sys
from pathlib import Path
from typing import TypedDict

from . import __version__
from .config import config_path, load_config
from .customer_time import business_zone
from .runtime_activity import activity_root
from .database_schema import DatabaseCompatibilityError, inspect_database


class HealthIssue(TypedDict):
    code: str
    message: str
    stage: str


class RuntimeStatus(TypedDict):
    status: str
    python_version: str
    uv_available: bool


class VerificationStatus(TypedDict):
    status: str
    checks: dict[str, bool]
    paths: dict[str, str]


class HealthcheckResult(TypedDict):
    status: str
    version: str
    clients: list[str]
    runtime: RuntimeStatus
    registration: dict[str, str]
    verification: VerificationStatus
    warnings: list[HealthIssue]
    errors: list[HealthIssue]
    next_action: str


def _workbench_files_ready() -> bool:
    """Check the shipped Vite entry and its local assets without creating files."""
    static = Path(__file__).with_name("workbench_static").resolve()
    try:
        markup = (static / "index.html").read_text(encoding="utf-8")
        references = re.findall(r'(?:src|href)="(/assets/[^"]+)"', markup)
        files = tuple(static / reference.lstrip("/") for reference in references)
        return (
            any(path.suffix == ".js" for path in files)
            and any(path.suffix == ".css" for path in files)
            and all(path.resolve().is_relative_to(static) and path.is_file() and path.stat().st_size > 0 for path in files)
        )
    except (OSError, UnicodeError):
        return False


def healthcheck_result() -> HealthcheckResult:
    """Inspect existing configuration and storage without creating or repairing them."""
    result: HealthcheckResult = {
        "status": "failed", "version": __version__, "clients": [],
        "runtime": {"status": "not_checked", "python_version": sys.version.split()[0], "uv_available": False},
        "registration": {},
        "verification": {"status": "not_run", "checks": {}, "paths": {}},
        "warnings": [], "errors": [], "next_action": "repair",
    }
    try:
        config = load_config()
        business_zone(str(config["business_timezone"]))
    except (OSError, ValueError):
        result["errors"].append({"code": "WORKSPACE_CONFIG_INVALID", "message": "无法读取外贸助手配置，请检查配置文件或使用备份恢复。", "stage": "workspace"})
        return result

    database_path = Path(str(config["customer_db"])).expanduser().resolve()
    if not config_path().is_file() and not database_path.is_file():
        result["errors"].append({"code": "WORKSPACE_NOT_INITIALIZED", "message": "外贸助手尚未初始化，请运行初始化；本次检查没有创建文件。", "stage": "workspace"})
        result["next_action"] = "setup"
        return result

    checks = result["verification"]["checks"]
    paths = result["verification"]["paths"]
    checks["workbench_assets"] = _workbench_files_ready()
    if not checks["workbench_assets"]:
        result["errors"].append({"code": "WORKBENCH_BUILD_MISSING", "message": "工作台界面文件缺失或不完整，请运行修复。", "stage": "runtime"})
    checks["python"] = sys.version_info >= (3, 10)
    if not checks["python"]:
        result["errors"].append({"code": "PYTHON_UNSUPPORTED", "message": "运行环境需要 Python 3.10 或更高版本。", "stage": "runtime"})
    home = Path.home()
    uv_paths = [
        *sorted((activity_root() / "tools/uv").glob("*/uv")),
        *sorted((activity_root() / "tools/uv").glob("*/uv.exe")),
        Path(site.getuserbase()) / "bin" / "uv",
        Path(site.getuserbase()) / "Scripts" / "uv.exe",
        home / ".local" / "bin" / "uv",
        *sorted((home / "Library" / "Python").glob("*/bin/uv"), reverse=True),
        *sorted((home / "AppData" / "Roaming" / "Python").glob("Python*/Scripts/uv.exe"), reverse=True),
    ]
    uv_available = bool(shutil.which("uv")) or any(path.is_file() for path in uv_paths)
    result["runtime"].update(status="ready" if checks["python"] else "failed", uv_available=uv_available)
    if not uv_available:
        result["warnings"].append({"code": "UV_NOT_FOUND", "message": "未找到 uv；已安装运行环境仍可使用。", "stage": "runtime"})
    for key in ("workspace_dir", "outbox_dir", "logs_dir", "backups_dir"):
        path = Path(str(config[key])).expanduser()
        paths[key] = str(path)
        checks[key] = path.is_dir() and os.access(path, os.W_OK | os.X_OK)
        if not checks[key]:
            result["errors"].append({"code": "WORKSPACE_PATH_UNAVAILABLE", "message": f"{key} 目录缺失或不可写，请运行修复。", "stage": "workspace"})
    paths["customer_db"] = str(database_path)
    try:
        inspect_database(database_path)
    except DatabaseCompatibilityError as exc:
        checks["database"] = False
        result["errors"].append({"code": exc.code, "message": str(exc), "stage": "database"})
    else:
        checks["database"] = True
    smtp_path = Path(str(config["smtp_config"])).expanduser()
    paths["smtp_config"] = str(smtp_path)
    checks["email_configured"] = smtp_path.is_file()
    result["verification"]["status"] = "failed" if result["errors"] else "passed"
    if result["errors"]:
        return result
    if checks["email_configured"]:
        result["status"] = "installed"
        result["next_action"] = "none"
    else:
        result["status"] = "needs_email_setup"
        result["next_action"] = "configure_email"
        result["warnings"].append({"code": "EMAIL_NOT_CONFIGURED", "message": "核心功能可用；发送邮件前需要配置邮箱授权码。", "stage": "email"})
    return result
