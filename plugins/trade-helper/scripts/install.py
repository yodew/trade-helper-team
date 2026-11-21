#!/usr/bin/env python3
"""Trade Helper one-command installer with mainland-China mirror support."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_json_clients import _load_json as _load_json, install_client_skills, install_json_mcp
from install_errors import InstallFailure
from install_cli import build_parser as build_install_parser, run_cli, run_json
from install_status import InstallationResult, installation_status
from install_uninstall import uninstall_clients
from install_codex import _codex_plugin_installed as _codex_plugin_installed, read_codex_registration
from install_execution import InstallContext, execute_install
from install_environment import PIP_INDEXES as PIP_INDEXES, UV_PYTHON_MIRROR as UV_PYTHON_MIRROR, ensure_uv as ensure_uv, mirror_environment as mirror_environment, require_python as require_python, runtime_python_path as runtime_python_path
from install_environment import run_setup as provision_runtime
from install_reporting import _codex_desktop_installed as _codex_desktop_installed, _smtp_configured as _smtp_configured
from install_reporting import _print_verification_report as print_verification_report, ui_capability_messages as capability_messages
from install_runtime import RuntimeSelectionError, staged_runtime

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ("codex", "claude", "qwen", "kimi", "cursor")
CLIENT_CONFIGS = {
    "claude": (Path.home() / ".claude" / "skills", Path.home() / ".claude.json"),
    "qwen": (Path.home() / ".qwen" / "skills", Path.home() / ".qwen" / "settings.json"),
    "kimi": (Path.home() / ".kimi" / "skills", Path.home() / ".kimi" / "mcp.json"),
    "cursor": (Path.home() / ".cursor" / "skills", Path.home() / ".cursor" / "mcp.json"),
}



def _fail(code: str, message: str, stage: str = "install") -> None:
    raise InstallFailure(code, message, stage)


def plugin_version() -> str:
    try:
        manifest = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        return str(manifest["version"]).split("+", 1)[0]
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return "unknown"


def _base_result(clients: list[str] | None = None) -> InstallationResult:
    return {
        "status": "failed",
        "version": plugin_version(),
        "clients": clients or [],
        "runtime": {"status": "not_checked"},
        "registration": {},
        "verification": {"status": "not_run", "checks": {}},
        "warnings": [],
        "errors": [],
        "next_action": "retry",
    }


def _failure_result(exc: BaseException, clients: list[str] | None = None) -> InstallationResult:
    result = _base_result(clients)
    if isinstance(exc, InstallFailure):
        code, message, stage = exc.code, exc.message, exc.stage
    elif isinstance(exc, subprocess.CalledProcessError):
        code, message, stage = "INSTALL_COMMAND_FAILED", "安装子进程执行失败。", "subprocess"
    else:
        code, message, stage = "INSTALL_UNEXPECTED_ERROR", "安装发生未预期错误，请查看标准错误日志。", "install"
    result["errors"] = [{"code": code, "message": message, "stage": stage}]
    return result


def run_setup(uv: str, dry_run: bool) -> None:
    provision_runtime(uv, dry_run, PLUGIN_ROOT)


def _install_skills(skills_root: Path, dry_run: bool, *, missing_only: bool = False) -> None:
    install_client_skills(skills_root, dry_run, PLUGIN_ROOT, missing_only=missing_only)


def _install_mcp(config_path: Path, dry_run: bool) -> None:
    install_json_mcp(config_path, dry_run, runtime_python_path())


def detected_clients() -> list[str]:
    paths = {
        "codex": Path.home() / ".codex",
        "claude": Path.home() / ".claude",
        "qwen": Path.home() / ".qwen",
        "kimi": Path.home() / ".kimi",
        "cursor": Path.home() / ".cursor",
    }
    return [name for name in paths if (_find_codex() if name == "codex" else shutil.which(name))]


def _find_codex() -> str | None:
    candidates = [
        shutil.which("codex"),
        str(Path("/Applications/ChatGPT.app/Contents/Resources/codex")),
        str(Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")),
        str(Path("/Applications/Codex.app/Contents/Resources/codex")),
        str(Path.home() / ".local" / "bin" / "codex"),
    ]
    return next((item for item in candidates if item and Path(item).is_file() and os.access(item, os.X_OK)), None)


def _install_codex_mcp(command: str, dry_run: bool) -> None:
    runtime_python = runtime_python_path()
    current = read_codex_registration(command)
    expected_args = ("-m", "trade_helper.mcp_server")
    if current is not None and current.command == str(runtime_python) and current.args == expected_args:
        return
    if current is not None and current.custom_options:
        _fail("CODEX_CUSTOM_CONFIG_REQUIRES_REVIEW", "Codex MCP 包含当前原生命令无法保留的扩展设置，已保留原配置，未切换运行环境。", "registration")
    add = [command, "mcp", "add", "trade-helper"]
    if current is not None:
        for key, value in current.env.items():
            add.extend(["--env", key + "=" + value])
    add.extend(["--", str(runtime_python), *expected_args])
    if dry_run:
        print("[计划] 注册 Codex MCP，保留既有环境配置；不显示环境变量值。")
        return
    subprocess.run([command, "mcp", "remove", "trade-helper"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.check_call(add, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install_client(client: str, dry_run: bool, *, repair_only: bool = False) -> None:
    if client in CLIENT_CONFIGS:
        skills, mcp = CLIENT_CONFIGS[client]
        _install_skills(skills, dry_run, missing_only=repair_only)
        _install_mcp(mcp, dry_run)
        print(f"[{'计划' if dry_run else '完成'}] {'将配置' if dry_run else '已配置'} {client}")
        return
    # Codex uses its native plugin and marketplace model; invoke the CLI when available.
    command = _find_codex()
    if not command:
        _fail("CODEX_NOT_FOUND", "未找到 Codex 客户端，无法完成 Codex 插件注册。", "registration")
    marketplace_root = PLUGIN_ROOT.parents[1]
    marketplace_file = marketplace_root / ".agents" / "plugins" / "marketplace.json"
    if marketplace_file.is_file():
        commands = (
            [command, "plugin", "marketplace", "add", str(marketplace_root)],
            [command, "plugin", "add", "trade-helper@trade-helper-local"],
        )
        if dry_run:
            for args in commands:
                print("[计划] " + " ".join(args))
        else:
            # Adding an already configured local marketplace may fail; installation can still proceed.
            subprocess.run(commands[0], check=False)
            subprocess.check_call(commands[1])
    elif _codex_plugin_installed(command):
        print("[正常] Codex 已安装 Trade Helper 插件，将继续初始化本地运行环境。")
    else:
        _fail(
            "CODEX_PLUGIN_SOURCE_UNAVAILABLE",
            "当前目录不包含插件 marketplace，Codex 中也未安装或启用 Trade Helper。"
            "请从完整发布包运行安装器。",
            "registration",
        )
    _install_codex_mcp(command, dry_run=dry_run)
    print(f"[{'计划' if dry_run else '完成'}] {'将配置' if dry_run else '已配置'} Codex")


def _verify_client_registration(client: str) -> None:
    if client == "codex":
        command = _find_codex()
        if not command:
            _fail("CODEX_NOT_FOUND", "Codex 注册验收失败：未找到 Codex 客户端。", "registration")
        if not _codex_plugin_installed(command):
            _fail("CODEX_PLUGIN_NOT_READY", "Codex 注册验收失败：Trade Helper 插件未安装或未启用。", "registration")
        entry = read_codex_registration(command)
        if entry is None:
            _fail("CODEX_MCP_NOT_REGISTERED", "Codex 注册验收失败：客户端未找到 trade-helper MCP。", "registration")
        if entry.command != str(runtime_python_path()) or entry.args != ("-m", "trade_helper.mcp_server"):
            _fail("CLIENT_MCP_RUNTIME_MISMATCH", "Codex MCP 未使用已验收的本地运行环境。", "registration")
        return
    skills = CLIENT_CONFIGS[client][0]
    for source in (PLUGIN_ROOT / "skills").iterdir():
        if source.is_dir() and (source / "SKILL.md").is_file():
            for item in source.rglob("*"):
                if item.is_file() and "__pycache__" not in item.parts and not (skills / source.name / item.relative_to(source)).is_file():
                    _fail("CLIENT_SKILL_MISSING", f"{client} 缺少必需 Skill 文件，请修复安装。", "registration")
    config_path = CLIENT_CONFIGS[client][1]
    config = _load_json(config_path)
    servers = config.get("mcpServers")
    entry = servers.get("trade-helper") if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        _fail("CLIENT_MCP_NOT_REGISTERED", f"{client} 注册验收失败：配置中缺少 trade-helper MCP。", "registration")
    if entry.get("command") != str(runtime_python_path()) or entry.get("args") != ["-m", "trade_helper.mcp_server"]:
        _fail("CLIENT_MCP_RUNTIME_MISMATCH", f"{client} 注册验收失败：trade-helper MCP 未使用已验收的本地运行环境。", "registration")


def _run_full_verification(dry_run: bool) -> dict[str, Any]:
    command = [str(runtime_python_path()), str(PLUGIN_ROOT / "scripts" / "verify_install.py"), "--json"]
    if dry_run:
        print("[计划] " + " ".join(command))
        return {}
    if not runtime_python_path().is_file():
        _fail("RUNTIME_NOT_FOUND", "安装验收失败：未找到外贸助手本地运行环境。", "verification")
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, env=mirror_environment(), timeout=45)
    except subprocess.TimeoutExpired:
        raise InstallFailure("INSTALL_VERIFICATION_TIMEOUT", "安装验收超时，未切换原运行环境。", "verification") from None
    except OSError as exc:
        raise InstallFailure("INSTALL_VERIFICATION_START_FAILED", f"安装验收无法启动：{exc}", "verification") from exc
    try:
        output_lines = [line for line in result.stdout.splitlines() if line.strip()]
        payload = json.loads(output_lines[-1])
    except (IndexError, json.JSONDecodeError):
        raise InstallFailure("INSTALL_VERIFICATION_INVALID_OUTPUT", "安装验收未返回有效结果，请重新运行安装器。", "verification") from None
    if result.returncode != 0 or not payload.get("ok"):
        details = "\n".join(f"- {item}" for item in payload.get("errors") or ["未知验收错误"])
        _fail("INSTALL_VERIFICATION_FAILED", "外贸助手安装验收失败：\n" + details, "verification")
    return payload


def ui_capability_messages(client: str) -> list[tuple[str, str]]:
    return capability_messages(client, _codex_desktop_installed())


def _print_verification_report(payload: dict[str, Any], clients: list[str]) -> None:
    print_verification_report(payload, clients, ui_capability_messages)


def _execute_install_inner(args: argparse.Namespace) -> InstallationResult:
    host = InstallContext(
        PLUGIN_ROOT, CLIENTS, CLIENT_CONFIGS, require_python, detected_clients, _base_result,
        ensure_uv, run_setup, runtime_python_path, install_client, _run_full_verification,
        _verify_client_registration, _print_verification_report, _smtp_configured, mirror_environment,
    )
    return execute_install(host, args)


def _execute_install(args: argparse.Namespace) -> InstallationResult:
    try:
        action = getattr(args, "action", "install")
        clients = list(dict.fromkeys(CLIENTS if args.all else (args.client or detected_clients())))
        if action == "uninstall":
            if not clients:
                raise InstallFailure("CLIENT_REQUIRED", "卸载时请明确指定客户端。", "arguments")
            result = uninstall_clients(plugin_version(), clients, CLIENT_CONFIGS, PLUGIN_ROOT / "skills", _find_codex(), dry_run=args.dry_run)
            print("已保留客户、附件、邮箱配置、备份和运行环境；卸载状态：" + result["status"])
            return result
        if action in {"status", "repair"}:
            status = installation_status(plugin_version(), runtime_python_path(), clients, _verify_client_registration)
            if action == "status" or (status["status"] == "ready" and not args.dry_run):
                if action == "repair":
                    status["status"] = "unchanged"
                print("外贸助手状态：" + status["status"])
                return status
        with staged_runtime(PLUGIN_ROOT, plugin_version(), dry_run=args.dry_run, force=action == "update"):
            return _execute_install_inner(args)
    except RuntimeSelectionError as exc:
        raise InstallFailure(exc.code, str(exc), "runtime") from exc


def _run_json(args: argparse.Namespace) -> int:
    return run_json(args, _execute_install, _failure_result)


def build_parser() -> argparse.ArgumentParser:
    return build_install_parser(CLIENTS)


def main(argv: list[str] | None = None) -> None:
    run_cli(argv, CLIENTS, _execute_install, _failure_result)


if __name__ == "__main__":
    main()
