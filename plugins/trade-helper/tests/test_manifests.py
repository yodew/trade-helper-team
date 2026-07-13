from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ClientManifestTestCase(unittest.TestCase):
    def load(self, relative: str) -> dict[str, object]:
        return json.loads((ROOT / relative).read_text(encoding="utf-8"))

    def test_all_native_manifests_share_identity_and_version(self) -> None:
        manifests = [
            self.load(".codex-plugin/plugin.json"),
            self.load(".claude-plugin/plugin.json"),
            self.load("qwen-extension.json"),
            self.load("kimi.plugin.json"),
        ]
        self.assertEqual({"trade-helper"}, {manifest["name"] for manifest in manifests})
        self.assertEqual({"0.3.1"}, {str(manifest["version"]).split("+", 1)[0] for manifest in manifests})

    def test_mcp_launchers_use_portable_python_bootstrap(self) -> None:
        shared = self.load(".mcp.json")["mcpServers"]["trade-helper"]
        qwen = self.load("qwen-extension.json")["mcpServers"]["trade-helper"]
        kimi = self.load("kimi.plugin.json")["mcpServers"]["trade-helper"]
        for server in (shared, qwen, kimi):
            self.assertEqual("python3", server["command"])
            self.assertIn("run_mcp.py", server["args"][0])

    def test_nontechnical_install_entrypoints_exist(self) -> None:
        self.assertTrue((ROOT / "install.command").is_file())
        self.assertTrue((ROOT / "install.ps1").is_file())
