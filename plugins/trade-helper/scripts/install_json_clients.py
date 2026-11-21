"""JSON-client registration preserving unknown settings and data-path environments."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from install_errors import InstallFailure
from install_files import atomic_write, backup_file, install_skills


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise InstallFailure("CLIENT_CONFIG_INVALID", f"配置文件不是有效 JSON：{path}", "registration") from exc
    if not isinstance(value, dict):
        raise InstallFailure("CLIENT_CONFIG_INVALID", f"配置文件格式错误，应为 JSON 对象：{path}", "registration")
    return value


def _backup(path: Path) -> None:
    backup = backup_file(path)
    if backup:
        print(f"[备份] {backup}")


def install_client_skills(skills_root: Path, dry_run: bool, plugin_root: Path, *, missing_only: bool = False) -> None:
    if dry_run:
        print(f"[计划] 安装 Skills 到 {skills_root}")
        return
    install_skills(plugin_root / "skills", skills_root, missing_only=missing_only)


def install_json_mcp(config_path: Path, dry_run: bool, python: Path) -> None:
    if dry_run:
        print(f"[计划] 写入 MCP 配置 {config_path}")
        return
    config = _load_json(config_path)
    original = json.dumps(config, ensure_ascii=False, sort_keys=True)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise InstallFailure("CLIENT_MCP_CONFIG_INVALID", f"mcpServers 配置格式错误：{config_path}", "registration")
    previous = servers.get("trade-helper")
    if previous is not None and not isinstance(previous, dict):
        raise InstallFailure("CLIENT_MCP_CONFIG_INVALID", "既有 trade-helper 注册格式无法安全保留，未修改配置。", "registration")
    if isinstance(previous, dict) and any(previous.get(key) for key in ("url", "httpUrl")):
        raise InstallFailure("CLIENT_MCP_TRANSPORT_CONFLICT", "同名 MCP 已使用远程传输，已保留原配置，未替换为本地运行环境。", "registration")
    servers["trade-helper"] = {
        **(previous if isinstance(previous, dict) else {}),
        "command": str(python),
        "args": ["-m", "trade_helper.mcp_server"],
    }
    if original == json.dumps(config, ensure_ascii=False, sort_keys=True):
        return
    config_path.parent.mkdir(parents=True, exist_ok=True)
    _backup(config_path)
    atomic_write(config_path, (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
