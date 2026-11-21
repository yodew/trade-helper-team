"""Store fake CLI state alongside genuine TOML-shaped MCP tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:
    import tomli as tomllib


def read_state(path: Path) -> dict[str, Any]:
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    state = json.loads(document["trade_helper_fake_state"])
    state["mcp"] = document.get("mcp_servers", {})
    return state


def write_state(path: Path, state: dict[str, Any]) -> None:
    lines = ["trade_helper_fake_state = " + json.dumps(json.dumps(state, ensure_ascii=False), ensure_ascii=False)]

    def table(keys: list[str], value: dict[str, Any]) -> None:
        lines.append("[" + ".".join(json.dumps(key) for key in keys) + "]")
        for key, item in value.items():
            if item is not None and not isinstance(item, dict):
                lines.append(json.dumps(key) + " = " + json.dumps(item, ensure_ascii=False))
        for key, item in value.items():
            if isinstance(item, dict):
                table([*keys, key], item)

    for name, entry in state["mcp"].items():
        table(["mcp_servers", name], entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
