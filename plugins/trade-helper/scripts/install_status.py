"""Read-only lifecycle status over the existing installation result protocol."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable, TypedDict

from install_errors import InstallFailure


class InstallIssue(TypedDict, total=False):
    code: str
    message: str
    stage: str


class RuntimeInfo(TypedDict, total=False):
    status: str
    python: str
    version: str


class RegistrationInfo(TypedDict, total=False):
    status: str
    restart_required: bool


class VerificationInfo(TypedDict, total=False):
    status: str
    checks: dict[str, bool]
    tool_count: int
    resource_count: int


class InstallationResult(TypedDict):
    status: str
    version: str
    clients: list[str]
    runtime: RuntimeInfo
    registration: dict[str, RegistrationInfo]
    verification: VerificationInfo
    warnings: list[InstallIssue]
    errors: list[InstallIssue]
    next_action: str


def installation_status(version: str, python: Path, clients: list[str], verify_client: Callable[[str], None]) -> InstallationResult:
    """No creation, setup, synchronization, registration, or email configuration."""
    result: InstallationResult = {
        "status": "not_installed", "version": version, "clients": clients,
        "runtime": {"status": "missing", "python": str(python)}, "registration": {},
        "verification": {"status": "not_run", "checks": {}},
        "warnings": [], "errors": [], "next_action": "run_install",
    }
    if not python.is_file():
        return result
    result["status"] = "needs_repair"
    result["runtime"]["status"] = "failed"
    try:
        process = subprocess.run([str(python), "-m", "trade_helper.cli", "healthcheck", "--json"], capture_output=True, text=True, check=False, timeout=15)
        payload = json.loads(process.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("version"), str):
            raise ValueError
        result["runtime"]["version"] = payload["version"]
        if process.returncode == 0 and payload.get("verification", {}).get("status") == "passed":
            result["runtime"]["status"] = "ready"
        else:
            result["errors"].append({"code": "RUNTIME_HEALTHCHECK_FAILED", "message": "运行环境或数据兼容检查未通过，未执行修复。", "stage": "runtime"})
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        result["errors"].append({"code": "RUNTIME_HEALTHCHECK_UNAVAILABLE", "message": "无法完成运行环境检查，未修改原安装。", "stage": "runtime"})
    for client in clients:
        try:
            verify_client(client)
            result["registration"][client] = {"status": "registered", "restart_required": False}
        except InstallFailure as exc:
            result["registration"][client] = {"status": "needs_repair"}
            result["errors"].append({"code": exc.code, "message": exc.message, "stage": "registration"})
    result["verification"] = {"status": "failed" if result["errors"] else "passed", "checks": {"runtime": result["runtime"]["status"] == "ready", "registration": all(item["status"] == "registered" for item in result["registration"].values())}}
    result["status"] = "needs_repair" if result["errors"] else "ready"
    result["next_action"] = "repair" if result["errors"] else "use_plugin"
    return result
