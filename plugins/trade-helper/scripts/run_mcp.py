#!/usr/bin/env python3
"""Start the MCP server from Trade Helper's shared uv-managed runtime."""

from __future__ import annotations

import os
from pathlib import Path


def runtime_dir() -> Path:
    workspace = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    return Path(os.getenv("TRADE_HELPER_UV_ENVIRONMENT", str(workspace / "runtime"))).expanduser()


def find_python() -> Path:
    runtime = runtime_dir()
    candidates = [
        runtime / "bin" / "python3",
        runtime / "bin" / "python",
        runtime / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "外贸助手运行环境尚未初始化。请在插件目录运行 "
        "python3 scripts/install.py --install-missing，或在对话中输入“初始化外贸助手”。"
    )


def main() -> None:
    python = find_python()
    plugin_root = Path(__file__).resolve().parents[1]
    source_dir = plugin_root / "src"
    existing = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(source_dir) + (os.pathsep + existing if existing else "")
    os.execv(str(python), [str(python), "-m", "trade_helper.mcp_server"])


if __name__ == "__main__":
    main()
