"""Report only whether native MCP re-registration would lose custom settings."""

from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:
    import tomli as tomllib


def main() -> None:
    try:
        path = Path(sys.argv[1])
        document = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        servers = document.get("mcp_servers", {})
        if not isinstance(servers, dict):
            raise ValueError
        entry = servers.get("trade-helper")
        if entry is None:
            print(json.dumps({"configured": False, "custom_options": False}))
            return
        if not isinstance(entry, dict):
            raise ValueError
        custom = any(key not in {"command", "args", "env"} and not (key == "enabled" and value is True) for key, value in entry.items())
        print(json.dumps({"configured": True, "custom_options": custom}))
    except (OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"status": "unverifiable"}))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
