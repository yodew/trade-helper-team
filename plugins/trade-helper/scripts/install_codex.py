"""Parse Codex's native MCP JSON without changing or rewriting TOML."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

from install_errors import InstallFailure
from install_runtime import runtime_directory, runtime_python


class CodexRegistration(NamedTuple):
    command: str
    args: tuple[str, ...]
    env: dict[str, str]
    custom_options: bool


class CodexUserSettings(NamedTuple):
    configured: bool
    custom_options: bool


def _codex_home() -> Path:
    return Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()


def _user_settings() -> CodexUserSettings:
    """CLI list/get are projections; inspect the user table without printing values."""
    home = _codex_home()
    try:
        process = subprocess.run(
            [str(runtime_python(runtime_directory())), str(Path(__file__).with_name("probe_codex_config.py")), str(home / "config.toml")],
            capture_output=True, text=True, check=True, timeout=15,
        )
        value = json.loads(process.stdout)
        if not isinstance(value, dict) or not all(isinstance(value.get(key), bool) for key in ("configured", "custom_options")):
            raise ValueError
        return CodexUserSettings(value["configured"], value["custom_options"])
    except (OSError, ValueError, subprocess.SubprocessError):
        raise InstallFailure("CODEX_CONFIG_UNVERIFIED", "无法完整确认 Codex 用户层 MCP 设置，已保留原配置。", "registration") from None


def _owned_plugin_entry(command: str, args: list[str], transport: dict) -> bool:
    cwd = transport.get("cwd")
    if command != "python3" or args != ["./scripts/run_mcp.py"] or not isinstance(cwd, str):
        return False
    cache = _codex_home() / "plugins/cache/trade-helper-local/trade-helper"
    try:
        directory = Path(cwd).resolve()
        return directory.parent == cache.resolve() and (directory / "scripts/run_mcp.py").is_file()
    except OSError:
        return False


def read_codex_registration(command: str) -> CodexRegistration | None:
    try:
        process = subprocess.run([command, "mcp", "list", "--json"], check=True, capture_output=True, text=True, timeout=15)
        values = json.loads(process.stdout)
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise ValueError
        item = next((value for value in values if value.get("name") == "trade-helper"), None)
        if item is None:
            return None
        transport = item.get("transport", item)
        if not isinstance(transport, dict):
            raise ValueError
        executable, args, env = transport.get("command"), transport.get("args", []), transport.get("env") or {}
        if not isinstance(executable, str) or not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            return CodexRegistration("", (), {}, True)
        if not isinstance(env, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in env.items()):
            raise ValueError
        custom = item.get("enabled") is False or any(
            key not in {"name", "transport", "enabled", "auth_status"} and value not in (None, [], {}) for key, value in item.items()
        ) or any(key not in {"type", "command", "args", "env"} and value not in (None, [], {}) for key, value in transport.items())
        user = _user_settings()
        if not user.configured and not env and item.get("enabled") is not False and _owned_plugin_entry(executable, args, transport):
            return None
        return CodexRegistration(executable, tuple(args), env, custom or user.custom_options or not user.configured)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise InstallFailure("CODEX_MCP_NOT_REGISTERED", "无法安全读取 Codex MCP 注册，请检查客户端后重试。", "registration") from None


def _codex_plugin_installed(command: str) -> bool:
    """Return whether Codex has an installed and enabled Trade Helper plugin."""
    try:
        result = subprocess.run([command, "plugin", "list", "--json"], check=False, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        return False
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False
    installed = payload.get("installed", []) if isinstance(payload, dict) else []
    return any(
        isinstance(item, dict)
        and item.get("name") == "trade-helper"
        and item.get("installed") is True
        and item.get("enabled") is True
        for item in installed
    )
