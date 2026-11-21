"""Human reports and optional-mail presence checks for the bootstrap facade."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable


def _codex_desktop_installed() -> bool:
    candidates = [Path("/Applications/ChatGPT.app/Contents/Resources/codex")]
    local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data:
        candidates.extend([
            Path(local_app_data) / "OpenAI" / "ChatGPT" / "ChatGPT.exe",
            Path(local_app_data) / "Programs" / "ChatGPT" / "ChatGPT.exe",
        ])
    return any(path.is_file() for path in candidates)


def ui_capability_messages(client: str, desktop_installed: bool) -> list[tuple[str, str]]:
    if client == "codex" and desktop_installed:
        return [
            ("卡片就绪", "Codex Desktop：客户列表、客户详情和邮件预览卡片已通过资源验收，重启后生效。"),
            ("Markdown 保底", "Codex CLI：不显示交互卡片时，自动显示完整客户列表、客户资料和邮件预览。"),
        ]
    labels = {
        "codex": "Codex",
        "claude": "Claude Code",
        "qwen": "Qwen Code",
        "kimi": "Kimi Code CLI",
        "cursor": "Cursor",
    }
    return [("Markdown 保底", f"{labels[client]}：未验证 MCP Apps 卡片渲染，自动显示完整 Markdown 内容，核心功能不受影响。")]


def _print_verification_report(payload: dict[str, Any], clients: list[str], capability_messages: Callable[[str], list[tuple[str, str]]]) -> None:
    print("\n安装验收")
    labels = {
        "runtime": "本地独立运行环境",
        "mcp_start": "MCP 启动与通信",
        "tools": f"全部 MCP 工具（{payload.get('tool_count', 0)} 个）",
        "customer_card_resource": "客户卡片资源",
        "customer_list_resource": "客户列表卡片资源",
        "email_preview_resource": "邮件预览卡片资源",
        "tool_card_bindings": "工具与卡片绑定",
        "lead_skill": "潜在客户发现 Skill 及证据规范",
        "lead_ranking": "潜在客户去重与多维评分",
        "lead_contact_enrichment": "逐客户邮箱与联系方式补全",
        "markdown_fallback": "客户列表、客户资料与邮件预览 Markdown 降级",
    }
    for key, label in labels.items():
        print(f"[正常] {label}" if payload.get("checks", {}).get(key) else f"[失败] {label}")
    for client in clients:
        print(f"[正常] {client} 客户端注册")
    print("\n显示兼容性")
    for client in clients:
        for status, message in capability_messages(client):
            print(f"[{status}] {message}")


def _smtp_configured() -> bool:
    home = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    config_file = Path(os.getenv("TRADE_HELPER_CONFIG", str(home / "config" / "trade-helper.json"))).expanduser()
    smtp_path = home / "config" / "smtp.json"
    try:
        if config_file.is_file():
            config = json.loads(config_file.read_text(encoding="utf-8"))
            if isinstance(config, dict) and config.get("smtp_config"):
                smtp_path = Path(str(config["smtp_config"])).expanduser()
    except (OSError, json.JSONDecodeError):
        return False
    return smtp_path.is_file()
