from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from support.install_harness import CleanInstallHarness


class CleanInstallEndToEndTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.harness = CleanInstallHarness()
        self.addCleanup(self.harness.cleanup)

    def assert_success(self, result: subprocess.CompletedProcess[str], payload: dict[str, object]) -> None:
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn(payload["status"], {"needs_restart", "needs_email_setup"})
        self.assertEqual("passed", payload["verification"]["status"])
        self.assertEqual(14, payload["verification"]["tool_count"])
        self.assertEqual(3, payload["verification"]["resource_count"])
        self.assertEqual(1, len(result.stdout.strip().splitlines()))

    def test_source_release_tree_installs_uninstalled_codex(self) -> None:
        plugin = self.harness.source_tree()
        result, payload = self.harness.run_install(plugin)
        self.assert_success(result, payload)
        state = self.harness.state()
        self.assertTrue(state["plugin"]["installed"])
        self.assertTrue(state["plugin"]["enabled"])
        self.assertEqual(1, len(state["marketplaces"]))
        self.assertIn("trade-helper", state["mcp"])

    def test_source_release_tree_reinstalls_already_installed_codex(self) -> None:
        self.harness.set_plugin_state(installed=True, enabled=True)
        plugin = self.harness.source_tree()
        result, payload = self.harness.run_install(plugin)
        self.assert_success(result, payload)
        self.assertTrue(self.harness.state()["plugin"]["enabled"])

    def test_installed_codex_cache_initializes_without_marketplace(self) -> None:
        self.harness.set_plugin_state(installed=True, enabled=True)
        plugin = self.harness.cache_tree()
        result, payload = self.harness.run_install(plugin)
        self.assert_success(result, payload)
        self.assertEqual([], self.harness.state()["marketplaces"])
        self.assertIn("trade-helper", self.harness.state()["mcp"])

    def test_uninstalled_codex_cache_reports_registration_stage(self) -> None:
        plugin = self.harness.cache_tree()
        result, payload = self.harness.run_install(plugin)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("CODEX_PLUGIN_SOURCE_UNAVAILABLE", payload["errors"][0]["code"])
        self.assertEqual("registration", payload["errors"][0]["stage"])

    def test_disabled_codex_cache_reports_registration_stage(self) -> None:
        self.harness.set_plugin_state(installed=True, enabled=False)
        plugin = self.harness.cache_tree()
        result, payload = self.harness.run_install(plugin)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("CODEX_PLUGIN_SOURCE_UNAVAILABLE", payload["errors"][0]["code"])
        self.assertEqual("registration", payload["errors"][0]["stage"])

    def test_injected_codex_failure_reports_stage_and_machine_code(self) -> None:
        plugin = self.harness.source_tree()
        result, payload = self.harness.run_install(plugin, FAKE_CODEX_FAIL="mcp_get")
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("CODEX_MCP_NOT_REGISTERED", payload["errors"][0]["code"])
        self.assertEqual("registration", payload["errors"][0]["stage"])

    def test_repeated_install_is_idempotent_and_backups_are_bounded(self) -> None:
        plugin = self.harness.source_tree()
        first, first_payload = self.harness.run_install(plugin, client="qwen")
        second, second_payload = self.harness.run_install(plugin, client="qwen")
        self.assert_success(first, first_payload)
        self.assert_success(second, second_payload)

        settings = json.loads((self.harness.home / ".qwen" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(["trade-helper"], list(settings["mcpServers"]))
        installed_skills = self.harness.home / ".qwen" / "skills"
        skill_names = {path.name for path in installed_skills.iterdir() if path.is_dir() and not path.name.endswith(".trade-helper-backup")}
        backup_names = {path.name for path in installed_skills.iterdir() if path.name.endswith(".trade-helper-backup")}
        self.assertEqual({name + ".trade-helper-backup" for name in skill_names}, backup_names)
        config_backups = list(self.harness.home.glob(".qwen/settings.json.trade-helper-backup-*"))
        self.assertLessEqual(len(config_backups), 2)

    def test_runtime_skills_and_mcp_survive_source_removal(self) -> None:
        plugin = self.harness.source_tree()
        result, payload = self.harness.run_install(plugin, client="qwen")
        self.assert_success(result, payload)
        settings_path = self.harness.home / ".qwen" / "settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        entry = settings["mcpServers"]["trade-helper"]
        shutil.rmtree(plugin.parents[1])

        skill = self.harness.home / ".qwen" / "skills" / "trade-helper-setup" / "SKILL.md"
        self.assertTrue(skill.is_file())
        self.assertFalse(skill.parent.is_symlink())
        imported = subprocess.run(
            [entry["command"], "-c", "import trade_helper; print(trade_helper.__file__)"],
            check=False,
            capture_output=True,
            text=True,
            env=self.harness.environment(),
        )
        self.assertEqual(0, imported.returncode, imported.stderr)
        self.assertIn("runtime/site-packages/trade_helper", imported.stdout)
        asyncio.run(self._assert_mcp_tools(entry))

    async def _assert_mcp_tools(self, entry: dict[str, object]) -> None:
        parameters = StdioServerParameters(
            command=str(entry["command"]),
            args=[str(item) for item in entry["args"]],
            env=self.harness.environment(),
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
        self.assertEqual(14, len(tools.tools))


if __name__ == "__main__":
    unittest.main()
