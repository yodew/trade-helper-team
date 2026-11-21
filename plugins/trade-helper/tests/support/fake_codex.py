#!/usr/bin/env python3
"""Stateful fake Codex CLI for isolated installer tests."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from fake_codex_state import read_state, write_state


def state_path() -> Path:
    return Path(os.environ["FAKE_CODEX_STATE"])


def load_state() -> dict[str, Any]:
    path = state_path()
    if not path.exists():
        return {"marketplaces": [], "plugin": {"installed": False, "enabled": False}, "mcp": {}}
    return read_state(path)


def save_state(state: dict[str, Any]) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_state(path, state)


def fail_if_requested(operation: str) -> None:
    if os.getenv("FAKE_CODEX_FAIL") == operation:
        print(f"simulated Codex failure: {operation}", file=sys.stderr)
        raise SystemExit(17)


def plugin_cache_dir() -> Path:
    return Path(os.environ["CODEX_HOME"]) / "plugins/cache/trade-helper-local/trade-helper/0.3.2"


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
        plugin_cache = plugin_cache_dir()
        plugin_cache.mkdir(parents=True, exist_ok=True)
        (plugin_cache / "install-marker.txt").write_text("new installation", encoding="utf-8")
        if os.getenv("FAKE_CODEX_PLUGIN_MCP_SOURCE") == "1":
            (plugin_cache / "scripts").mkdir(exist_ok=True)
            (plugin_cache / "scripts/run_mcp.py").touch()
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
    if args[:2] == ["plugin", "remove"]:
        fail_if_requested("plugin_remove")
        state["plugin"] = {"installed": False, "enabled": False}
        cache = Path(os.environ["CODEX_HOME"]) / "plugins/cache/trade-helper-local/trade-helper"
        if cache.exists():
            shutil.rmtree(cache)
        save_state(state)
        print(json.dumps({"removed": True}))
        return
    if args[:2] == ["mcp", "list"]:
        fail_if_requested("mcp_list")
        fail_if_requested("mcp_get")
        entries = [
            {"name": name, "enabled": entry.get("enabled", True), "transport": {
                "type": "stdio", **{key: value for key, value in entry.items() if key in {"command", "args", "env", "env_vars", "cwd"}},
            }} for name, entry in state["mcp"].items()
        ]
        if os.getenv("FAKE_CODEX_PLUGIN_MCP_SOURCE") == "1" and state["plugin"]["enabled"] and "trade-helper" not in state["mcp"]:
            entries.append({
                "name": "trade-helper", "enabled": True, "transport": {
                    "type": "stdio", "command": "python3", "args": ["./scripts/run_mcp.py"],
                    "env": None, "env_vars": [], "cwd": str(plugin_cache_dir()),
                },
            })
        print(json.dumps(entries))
        return
    if args[:2] == ["mcp", "remove"]:
        state["mcp"].pop(args[2], None)
        save_state(state)
        return
    if args[:2] == ["mcp", "add"]:
        fail_if_requested("mcp_add")
        separator = args.index("--")
        environment = {}
        for index, value in enumerate(args[:separator]):
            if value == "--env":
                key, separator_text, setting = args[index + 1].partition("=")
                environment[key] = setting
        state["mcp"][args[2]] = {"command": args[separator + 1], "args": args[separator + 2:], **({"env": environment} if environment else {})}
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
