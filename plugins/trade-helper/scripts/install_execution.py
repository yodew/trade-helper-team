"""Staging and registration transaction orchestration through the legacy facade."""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
from pathlib import Path
from typing import Callable, NamedTuple, Protocol, TypedDict

from install_errors import InstallFailure
from install_files import InstallationBusyError, RegistrationRestoreError, registration_transaction
from install_runtime import activate_runtime, activation_guard, retain_candidate_for_recovery, selection_path
from install_status import InstallationResult


class VerificationPayload(TypedDict, total=False):
    checks: dict[str, bool]
    tool_count: int
    resource_count: int


class RegisterClient(Protocol):
    def __call__(self, client: str, dry_run: bool, *, repair_only: bool = False) -> None: ...


class InstallContext(NamedTuple):
    plugin_root: Path
    clients: tuple[str, ...]
    configs: dict[str, tuple[Path, Path]]
    require_python: Callable[[], None]
    detected_clients: Callable[[], list[str]]
    base_result: Callable[[list[str] | None], InstallationResult]
    ensure_uv: Callable[[bool, bool], str]
    run_setup: Callable[[str, bool], None]
    runtime_python: Callable[[], Path]
    install_client: RegisterClient
    verify: Callable[[bool], VerificationPayload]
    verify_client: Callable[[str], None]
    report: Callable[[VerificationPayload, list[str]], None]
    smtp_configured: Callable[[], bool]
    environment: Callable[[], dict[str, str]]


def _execution_fail(code: str, message: str, stage: str) -> None:
    raise InstallFailure(code, message, stage)


def execute_install(host: InstallContext, args: argparse.Namespace) -> InstallationResult:
    host.require_python()
    clients = list(dict.fromkeys(host.clients if args.all else (args.client or host.detected_clients())))
    if not clients:
        historical = [name for name in host.clients if (Path.home() / f".{name}").exists()]
        if historical:
            _execution_fail("CLIENT_EXECUTABLE_MISSING", "检测到历史客户端配置，但未找到可运行的客户端。请安装客户端或用 --client 明确指定配置目标。", "client_detection")
        _execution_fail(
            "NO_SUPPORTED_CLIENTS",
            "没有检测到支持的客户端。请使用 --client codex 等参数明确指定。",
            "client_detection",
        )

    result = host.base_result(clients)
    print(f"系统：{platform.system()} {platform.machine()}")
    print("客户端：" + "、".join(clients))
    print("依赖下载：优先使用清华源，失败后尝试阿里云源和官方源。")
    uv = host.ensure_uv(args.install_missing, args.dry_run)
    host.run_setup(uv, args.dry_run)
    result["runtime"] = {
        "status": "planned" if args.dry_run else "ready",
        "python": str(host.runtime_python()),
    }

    paths: list[Path] = [selection_path()]
    for client in clients:
        if client in host.configs:
            skills, config = host.configs[client]
            paths.extend((skills, config))
        else:
            codex_home = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
            paths.extend((codex_home / "config.toml", codex_home / "plugins" / "cache" / "trade-helper-local" / "trade-helper"))
    try:
        with activation_guard(dry_run=args.dry_run), registration_transaction(tuple(paths) if not args.dry_run else ()):
            for client in clients:
                if getattr(args, "action", "install") == "repair":
                    host.install_client(client, args.dry_run, repair_only=True)
                else:
                    host.install_client(client, args.dry_run)
                result["registration"][client] = {
                    "status": "planned" if args.dry_run else "registered",
                    "restart_required": not args.dry_run,
                }
            verification = host.verify(args.dry_run)
            if not args.dry_run:
                for client in clients:
                    host.verify_client(client)
                activate_runtime()
    except InstallationBusyError as exc:
        raise InstallFailure("INSTALL_ALREADY_RUNNING", str(exc), "registration") from exc
    except RegistrationRestoreError as exc:
        retain_candidate_for_recovery()
        raise InstallFailure("CLIENT_CONFIG_ROLLBACK_FAILED", str(exc), "registration") from exc
    except PermissionError as exc:
        raise InstallFailure("CLIENT_CONFIG_NOT_WRITABLE", "客户端配置目录不可写，已恢复本次修改。", "registration") from exc
    except OSError as exc:
        raise InstallFailure("CLIENT_CONFIG_WRITE_FAILED", "客户端配置写入失败，已恢复本次修改。", "registration") from exc
    if args.dry_run:
        result["status"] = "planned"
        result["verification"] = {"status": "planned", "checks": {}}
        result["next_action"] = "run_install"
        print("\n安装计划检查完成；尚未修改或安装任何内容。")
        return result

    host.report(verification, clients)
    result["verification"] = {
        "status": "passed",
        "checks": verification.get("checks", {}),
        "tool_count": verification.get("tool_count", 0),
        "resource_count": verification.get("resource_count", 0),
    }

    if args.configure_email:
        try:
            subprocess.check_call(
                [uv, "run", "--no-sync", "--no-dev", "--project", str(host.plugin_root), "trade-helper", "configure", "email"],
                env=host.environment(),
            )
        except subprocess.CalledProcessError as exc:
            raise InstallFailure("EMAIL_SETUP_FAILED", "发件邮箱配置未完成。", "email_setup") from exc

    if host.smtp_configured():
        result["status"] = "needs_restart"
        result["next_action"] = "restart_client"
    else:
        result["status"] = "needs_email_setup"
        result["warnings"].append({
            "code": "EMAIL_NOT_CONFIGURED",
            "message": "核心功能已安装；发送邮件前仍需配置邮箱授权码。",
        })
        result["next_action"] = "configure_email"
    print("\n外贸助手安装完成。请重启对应客户端，然后直接查询客户、寻找潜客或生成邮件预览。")
    return result
