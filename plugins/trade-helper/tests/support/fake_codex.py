#!/usr/bin/env python3
"""Stateful fake Codex CLI for isolated installer tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def state_path() -> Path:
    return Path(os.environ["FAKE_CODEX_STATE"])


def load_state() -> dict[str, Any]:
    path = state_path()
    if not path.exists():
        return {"marketplaces": [], "plugin": {"installed": False, "enabled": False}, "mcp": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def fail_if_requested(operation: str) -> None:
    if os.getenv("FAKE_CODEX_FAIL") == operation:
        print(f"simulated Codex failure: {operation}", file=sys.stderr)
        raise SystemExit(17)


def main() -> None:
    args = sys.argv[1:]
    state = load_state()
    if args[:3] == ["plugin", "marketplace", "add"]:
        fail_if_requested("marketplace_add")
        marketplace = str(Path(args[3]).resolve())
        if marketplace not in state["marketplaces"]:
            state["marketplaces"].append(marketplace)
        save_state(state)
        return
    if args[:2] == ["plugin", "add"]:
        fail_if_requested("plugin_add")
        state["plugin"] = {"installed": True, "enabled": True, "plugin_id": args[2]}
        save_state(state)
        return
    if args[:2] == ["plugin", "list"]:
        fail_if_requested("plugin_list")
        plugin = state["plugin"]
        installed = []
        if plugin.get("installed"):
            installed.append({
                "pluginId": plugin.get("plugin_id", "trade-helper@trade-helper-local"),
                "name": "trade-helper",
                "installed": True,
                "enabled": bool(plugin.get("enabled")),
            })
        print(json.dumps({"installed": installed}, ensure_ascii=False))
        return
    if args[:2] == ["mcp", "remove"]:
        state["mcp"].pop(args[2], None)
        save_state(state)
        return
    if args[:2] == ["mcp", "add"]:
        fail_if_requested("mcp_add")
        separator = args.index("--")
        state["mcp"][args[2]] = {"command": args[separator + 1], "args": args[separator + 2:]}
        save_state(state)
        return
    if args[:2] == ["mcp", "get"]:
        fail_if_requested("mcp_get")
        entry = state["mcp"].get(args[2])
        if not entry:
            raise SystemExit(1)
        print(json.dumps(entry, ensure_ascii=False))
        return
    print("unsupported fake Codex command: " + " ".join(args), file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()
