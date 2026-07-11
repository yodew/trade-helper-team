#!/usr/bin/env python3
"""Initialize Trade Helper and install client-specific adapters."""

from __future__ import annotations

import argparse
import json
import os
import site
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ("codex", "claude", "qwen", "kimi", "cursor")


def require_python() -> None:
    if sys.version_info < (3, 8):
        raise SystemExit("Python 3.8+ is required for the bootstrap installer. uv will manage Python 3.10+ for Trade Helper.")


def ensure_uv(install_missing: bool, dry_run: bool) -> str:
    candidates = [shutil.which("uv")]
    user_base = Path(site.getuserbase())
    candidates.extend([str(user_base / "bin" / "uv"), str(user_base / "Scripts" / "uv.exe")])
    uv = next((candidate for candidate in candidates if candidate and Path(candidate).is_file()), None)
    if uv:
        return uv
    if dry_run:
        print("uv is missing; a real installation would require --install-missing.")
        return "uv"
    if not install_missing:
        raise SystemExit("uv is missing. Re-run with --install-missing after approving dependency installation.")
    command = [sys.executable, "-m", "pip", "install"]
    if sys.prefix == sys.base_prefix:
        command.append("--user")
    command.append("uv")
    subprocess.check_call(command)
    uv = next((candidate for candidate in candidates[1:] if Path(candidate).is_file()), None) or shutil.which("uv")
    if not uv:
        raise SystemExit("uv was installed but is not available on PATH. Restart the shell and run again.")
    return uv


def run_setup(uv: str, dry_run: bool) -> None:
    workspace = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    runtime = Path(os.getenv("TRADE_HELPER_UV_ENVIRONMENT", str(workspace / "runtime"))).expanduser()
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(runtime)}
    sync = [uv, "sync", "--no-dev", "--project", str(PLUGIN_ROOT)]
    setup = [uv, "run", "--no-dev", "--project", str(PLUGIN_ROOT), "trade-helper", "setup"]
    for command in (sync, setup):
        if dry_run:
            print("Would run: " + " ".join(command))
        else:
            subprocess.check_call(command, env=env)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise SystemExit(f"Expected a JSON object: {path}")
    return value


def install_cursor(dry_run: bool) -> None:
    home = Path.home()
    skills_root = home / ".cursor" / "skills"
    mcp_path = home / ".cursor" / "mcp.json"
    if dry_run:
        print(f"Would link Skills into: {skills_root}")
        print(f"Would update Cursor MCP config: {mcp_path}")
        return
    skills_root.mkdir(parents=True, exist_ok=True)
    for source in (PLUGIN_ROOT / "skills").iterdir():
        if not source.is_dir() or not (source / "SKILL.md").exists():
            continue
        target = skills_root / source.name
        if target.exists() or target.is_symlink():
            if target.is_symlink() and target.resolve() == source.resolve():
                continue
            raise SystemExit(f"Cursor Skill already exists and was not changed: {target}")
        try:
            target.symlink_to(source, target_is_directory=True)
        except OSError:
            shutil.copytree(source, target)
    config = _load_json(mcp_path)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise SystemExit(f"mcpServers must be a JSON object: {mcp_path}")
    servers["trade-helper"] = {
        "command": sys.executable,
        "args": [str(PLUGIN_ROOT / "scripts" / "run_mcp.py")],
        "cwd": str(PLUGIN_ROOT),
    }
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    if mcp_path.exists():
        backup = mcp_path.with_suffix(".json.trade-helper-backup")
        shutil.copy2(mcp_path, backup)
        print(f"Cursor MCP backup: {backup}")
    mcp_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def print_native_install(client: str) -> None:
    commands = {
        "codex": "codex plugin add trade-helper@trade-helper-local",
        "claude": f"claude --plugin-dir {PLUGIN_ROOT}",
        "qwen": f"qwen extensions install {PLUGIN_ROOT}",
        "kimi": f"/plugins install {PLUGIN_ROOT}",
    }
    if client in commands:
        print(f"{client} installation command: {commands[client]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Install Trade Helper for supported Agent clients.")
    parser.add_argument("--client", choices=CLIENTS, action="append", required=True)
    parser.add_argument("--install-missing", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    require_python()
    uv = ensure_uv(args.install_missing, args.dry_run)
    run_setup(uv, args.dry_run)
    for client in dict.fromkeys(args.client):
        if client == "cursor":
            install_cursor(args.dry_run)
        else:
            print_native_install(client)
    print("Trade Helper client preparation completed.")


if __name__ == "__main__":
    main()
