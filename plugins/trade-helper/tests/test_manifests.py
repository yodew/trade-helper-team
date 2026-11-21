from __future__ import annotations

import json
import re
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
        self.assertEqual({"1.0.0"}, {str(manifest["version"]).split("+", 1)[0] for manifest in manifests})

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

    def test_agent_install_entrypoints_exist(self) -> None:
        self.assertTrue((ROOT / "AGENTS.md").is_file())
        self.assertTrue((ROOT.parents[1] / "AGENTS.md").is_file())
        self.assertTrue((ROOT.parents[1] / "INSTALL-AGENT.md").is_file())
        self.assertTrue((ROOT.parents[1] / "CLAUDE.md").is_file())
        self.assertTrue((ROOT.parents[1] / "QWEN.md").is_file())
        self.assertTrue((ROOT.parents[1] / ".github" / "copilot-instructions.md").is_file())
        self.assertTrue((ROOT.parents[1] / ".cursor" / "rules" / "trade-helper-install.mdc").is_file())
        self.assertTrue((ROOT.parents[1] / "install-from-github.sh").is_file())
        self.assertTrue((ROOT.parents[1] / "install-from-github.ps1").is_file())
        self.assertTrue((ROOT / "skills" / "trade-helper-setup" / "SKILL.md").is_file())

    def test_roadmap_names_current_release_and_next_task(self) -> None:
        roadmap = (ROOT / "ROADMAP.zh-CN.md").read_text(encoding="utf-8")
        development = re.search(r"当前开发版本：`([^`]+)`", roadmap)
        pointer = re.search(r"下一执行任务：`([^`]+)`", roadmap)
        self.assertIsNotNone(development)
        self.assertIsNotNone(pointer)
        self.assertIn(f"## {development.group(1)}", roadmap)
        if pointer.group(1) == "无":
            self.assertIn(f"当前稳定版本：`{development.group(1)}`", roadmap)
            self.assertRegex(roadmap, r"(?m)^### \[x\] TH-100-04 ")
        else:
            self.assertRegex(roadmap, rf"(?m)^### \[[ ~!]\] {re.escape(pointer.group(1))} ")

    def test_codex_prompts_offer_first_use_initialization(self) -> None:
        prompts = self.load(".codex-plugin/plugin.json")["interface"]["defaultPrompt"]
        self.assertIn("初始化并检查外贸助手，首次使用前完成安装验收。", prompts)
