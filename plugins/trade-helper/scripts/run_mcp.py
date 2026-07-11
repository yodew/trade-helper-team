#!/usr/bin/env python3
"""Start the MCP server from Trade Helper's shared uv-managed runtime."""

from __future__ import annotations

import os
from pathlib import Path


def runtime_dir() -> Path:
    workspace = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    return Path(os.getenv("TRADE_HELPER_UV_ENVIRONMENT", str(workspace / "runtime"))).expanduser()


def find_server() -> Path:
    runtime = runtime_dir()
    candidates = [
        runtime / "bin" / "trade-helper-mcp",
        runtime / "Scripts" / "trade-helper-mcp.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "Trade Helper runtime is not initialized. Run "
        "python3 scripts/install.py --client CLIENT --install-missing first."
    )


def main() -> None:
    server = find_server()
    os.execv(str(server), [str(server)])


if __name__ == "__main__":
    main()
