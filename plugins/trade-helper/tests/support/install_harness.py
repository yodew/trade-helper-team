"""Reusable isolated-home installer harness for end-to-end tests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from support.fake_codex_state import read_state, write_state


PLUGIN_ROOT = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = PLUGIN_ROOT.parents[1]
SUPPORT_ROOT = Path(__file__).resolve().parent


class CleanInstallHarness:
    def __init__(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(prefix="trade-helper-clean-install-")
        self.root = Path(self._temporary.name)
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.state_path = self.home / ".codex" / "config.toml"
        self.home.mkdir()
        self.bin.mkdir()
        self._install_fake_executable("codex", SUPPORT_ROOT / "fake_codex.py")
        shutil.copy2(SUPPORT_ROOT / "fake_codex_state.py", self.bin / "fake_codex_state.py")
        self._install_fake_executable("uv", SUPPORT_ROOT / "fake_uv.py")
        self.set_plugin_state(installed=False, enabled=False)

    def cleanup(self) -> None:
        self._temporary.cleanup()

    def _install_fake_executable(self, name: str, source: Path) -> None:
        target = self.bin / name
        shutil.copy2(source, target)
        target.chmod(0o755)

    def environment(self, **extra: str) -> dict[str, str]:
        env = {
            **os.environ,
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "CODEX_HOME": str(self.home / ".codex"),
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "PYTHONNOUSERSITE": "1",
            "TRADE_HELPER_HOME": str(self.home / ".trade-helper"),
            "TRADE_HELPER_CONFIG": str(self.home / ".trade-helper/config/trade-helper.json"),
            "FAKE_CODEX_STATE": str(self.state_path),
            "FAKE_PYTHON": sys.executable,
        }
        env.update(extra)
        return env

    def state(self) -> dict[str, Any]:
        return read_state(self.state_path)

    def write_state(self, state: dict[str, Any]) -> None:
        write_state(self.state_path, state)

    def set_plugin_state(self, installed: bool, enabled: bool) -> None:
        state = {
            "marketplaces": [],
            "plugin": {
                "installed": installed,
                "enabled": enabled,
                "plugin_id": "trade-helper@trade-helper-local",
            },
            "mcp": {},
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.write_state(state)

    def _copy_plugin(self, target: Path) -> Path:
        shutil.copytree(
            PLUGIN_ROOT,
            target,
            ignore=shutil.ignore_patterns(".venv", ".pytest_cache", "__pycache__", "*.pyc", "node_modules"),
        )
        return target

    def source_tree(self) -> Path:
        release = self.root / "release"
        plugin = self._copy_plugin(release / "plugins" / "trade-helper")
        marketplace = release / ".agents" / "plugins"
        marketplace.mkdir(parents=True)
        shutil.copy2(REPOSITORY_ROOT / ".agents" / "plugins" / "marketplace.json", marketplace / "marketplace.json")
        return plugin

    def cache_tree(self) -> Path:
        return self._copy_plugin(self.root / "cache" / "trade-helper" / "0.3.2")

    def run_install(self, plugin: Path, client: str | tuple[str, ...] = "codex", *, action: str = "install", **env: str) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        clients = (client,) if isinstance(client, str) else client
        client_args = [argument for name in clients for argument in ("--client", name)]
        result = subprocess.run(
            [sys.executable, str(plugin / "scripts" / "install.py"), "--action", action, *client_args, "--install-missing", "--json"],
            check=False,
            capture_output=True,
            text=True,
            env=self.environment(**env),
        )
        payload = json.loads(result.stdout)
        return result, payload
