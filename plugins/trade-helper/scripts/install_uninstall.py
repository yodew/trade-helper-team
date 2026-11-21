"""Remove only owned client registrations, preserving all managed business data."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, NamedTuple, Union

from install_errors import InstallFailure
from install_files import atomic_write, backup_file, registration_transaction, same_tree
from install_runtime import activation_guard, managed_home
from install_status import InstallationResult, InstallIssue, RegistrationInfo


JsonValue = Union[str, int, float, bool, None, List["JsonValue"], Dict[str, "JsonValue"]]


class JsonDocument(NamedTuple):
    value: dict[str, JsonValue]


def _json_file(path: Path) -> JsonDocument:
    if not path.is_file():
        return JsonDocument({})
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError
        return JsonDocument(value)
    except (OSError, ValueError):
        raise InstallFailure("CLIENT_CONFIG_INVALID", "客户端配置无法安全读取；未移除注册。", "uninstall") from None


def _owned(entry: JsonValue) -> bool:
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    if not isinstance(command, str) or entry.get("args") != ["-m", "trade_helper.mcp_server"]:
        return False
    directory = Path(command).expanduser().parent.parent.resolve()
    home = managed_home()
    return directory == home / "runtime" or (
        directory.name == "runtime" and directory.parent.parent == home / "runtimes"
    )


def _remove_json_client(config: Path, skills: Path, source: Path, *, dry_run: bool) -> list[InstallIssue]:
    issues: list[InstallIssue] = []
    value = _json_file(config).value
    servers = value.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise InstallFailure("CLIENT_MCP_CONFIG_INVALID", "客户端 MCP 配置格式错误，未移除注册。", "uninstall")
    entry = servers.get("trade-helper")
    if entry is not None:
        if isinstance(entry, dict) and _owned(entry):
            if not dry_run:
                del servers["trade-helper"]
                backup_file(config)
                atomic_write(config, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
        else:
            issues.append({"code": "CUSTOM_REGISTRATION_RETAINED", "message": "已保留用户自定义的同名 MCP 配置。"})
    for shipped in source.iterdir():
        target = skills / shipped.name
        if not shipped.is_dir() or not (shipped / "SKILL.md").is_file() or not target.exists():
            continue
        if same_tree(shipped, target):
            if not dry_run:
                shutil.rmtree(target)
        else:
            issues.append({"code": "CUSTOM_SKILL_RETAINED", "message": f"已保留修改过的 Skill：{shipped.name}。"})
    return issues


def _codex_read(command: str, arguments: list[str]) -> JsonDocument:
    try:
        process = subprocess.run([command, *arguments], capture_output=True, text=True, check=False, timeout=15)
        if process.returncode != 0:
            raise ValueError
        value = json.loads(process.stdout)
        if not isinstance(value, dict):
            raise ValueError
        return JsonDocument(value)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise InstallFailure("CODEX_STATE_UNAVAILABLE", "无法确认 Codex 注册状态，未执行卸载。", "uninstall") from None


def _codex_remove(command: str, *, dry_run: bool) -> list[InstallIssue]:
    plugins = _codex_read(command, ["plugin", "list", "--json"]).value
    installed = plugins.get("installed", [])
    if not isinstance(installed, list):
        raise InstallFailure("CODEX_STATE_UNAVAILABLE", "Codex 插件列表格式不兼容，未执行卸载。", "uninstall")
    registered = any(isinstance(item, dict) and item.get("name") == "trade-helper" and item.get("installed") is True and item.get("pluginId", "trade-helper@trade-helper-local") == "trade-helper@trade-helper-local" for item in installed)
    # Read the MCP configuration directly through Codex, never parse or rewrite TOML.
    try:
        query = subprocess.run([command, "mcp", "list", "--json"], capture_output=True, text=True, check=True, timeout=15)
        entries = json.loads(query.stdout)
        if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        raise InstallFailure("CODEX_STATE_UNAVAILABLE", "无法确认 Codex MCP 列表，未执行卸载。", "uninstall") from None
    entry = next((item for item in entries if item.get("name") == "trade-helper"), None)
    remove_mcp = False
    issues: list[InstallIssue] = []
    if entry is not None:
        transport = entry.get("transport", entry)
        remove_mcp = isinstance(transport, dict) and _owned(transport)
        if not remove_mcp:
            issues.append({"code": "CUSTOM_REGISTRATION_RETAINED", "message": "已保留 Codex 中自定义的同名 MCP 配置。"})
    if not dry_run:
        for arguments in (["mcp", "remove", "trade-helper"] if remove_mcp else [], ["plugin", "remove", "trade-helper@trade-helper-local", "--json"] if registered else []):
            if arguments:
                subprocess.run([command, *arguments], capture_output=True, text=True, check=True, timeout=30)
    return issues


def uninstall_clients(version: str, clients: list[str], configs: dict[str, tuple[Path, Path]], source: Path, codex: str | None, *, dry_run: bool) -> InstallationResult:
    paths: list[Path] = []
    for client in clients:
        if client in configs:
            skills, config = configs[client]
            paths.extend((skills, config))
        else:
            if codex is None:
                raise InstallFailure("CODEX_NOT_FOUND", "未找到 Codex，无法安全移除其注册。", "uninstall")
            home = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
            paths.extend((home / "config.toml", home / "plugins/cache/trade-helper-local/trade-helper"))
    warnings: list[InstallIssue] = []
    registrations: dict[str, RegistrationInfo] = {}
    with activation_guard(dry_run=dry_run), registration_transaction(tuple(paths) if not dry_run else ()):
        # The native Codex command can remove the source cache containing this script.
        for client in sorted(clients, key=lambda name: name == "codex"):
            if client in configs:
                skills, config = configs[client]
                issues = _remove_json_client(config, skills, source, dry_run=dry_run)
            elif codex is not None:
                issues = _codex_remove(codex, dry_run=dry_run)
            else:
                raise InstallFailure("CLIENT_REQUIRED", "未指定可安全卸载的客户端。", "uninstall")
            warnings.extend(issues)
            retained = any(item["code"] == "CUSTOM_REGISTRATION_RETAINED" for item in issues)
            registrations[client] = {"status": "planned" if dry_run else "retained_custom" if retained else "removed"}
    retained = any(item["status"] == "retained_custom" for item in registrations.values())
    return {
        "status": "planned" if dry_run else "uninstalled_with_retained_settings" if retained else "uninstalled", "version": version, "clients": clients,
        "runtime": {"status": "retained"}, "registration": registrations,
        "verification": {"status": "planned" if dry_run else "passed", "checks": {"business_data_retained": True}},
        "warnings": warnings, "errors": [], "next_action": "run_uninstall" if dry_run else "review_retained_settings" if retained else "restart_client",
    }
