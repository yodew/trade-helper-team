"""Create an owner-only diagnostic archive from a fixed set of status fields."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from . import __version__
from .healthcheck import healthcheck_result
from .workbench_manager import status
from .workbench_models import WorkbenchError


def _summary() -> dict[str, object]:
    health = healthcheck_result()
    try:
        workbench = {"status": status().status.value}
    except WorkbenchError as exc:
        workbench = {"status": "unverified", "code": exc.code}
    return {
        "format_version": 1,
        "trade_helper": __version__,
        "platform": platform.system(),
        "platform_version": platform.mac_ver()[0],
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "health": {
            "status": health["status"],
            "checks": health["verification"]["checks"],
            "warning_codes": sorted({entry["code"] for entry in health["warnings"]}),
            "error_codes": sorted({entry["code"] for entry in health["errors"]}),
        },
        "workbench": workbench,
    }


def create_diagnostics(path: Path) -> None:
    content = json.dumps(_summary(), ensure_ascii=False, indent=2).encode()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    completed = False
    try:
        with os.fdopen(descriptor, "wb") as output:
            with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("diagnostics.json", content)
            output.flush()
            os.fsync(output.fileno())
        completed = True
    finally:
        if not completed:
            path.unlink(missing_ok=True)


def run_diagnostics(args: argparse.Namespace) -> None:
    try:
        create_diagnostics(args.output.expanduser())
    except (OSError, ValueError):
        error = {"code": "DIAGNOSTICS_WRITE_FAILED", "message": "无法创建诊断包，请选择可写目录和未使用的文件名。"}
        if args.json:
            print(json.dumps({"status": "failed", "errors": [error]}, ensure_ascii=False))
        else:
            print(error["message"])
        raise SystemExit(1) from None
    if args.json:
        print(json.dumps({"status": "created", "archive": "diagnostics", "errors": []}))
    else:
        print("已创建诊断包。")
