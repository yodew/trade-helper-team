"""Exercise lifecycle commands against owned and customized client state."""

from __future__ import annotations

import json

from support.install_harness import CleanInstallHarness


def test_status_before_install_has_no_managed_side_effects() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()

        process, result = harness.run_install(plugin, client="qwen", action="status")

        assert process.returncode == 0, process.stderr
        assert result["status"] == "not_installed"
        assert not (harness.home / ".trade-helper").exists()
        assert not (harness.home / ".qwen").exists()
    finally:
        harness.cleanup()


def test_status_and_healthy_repair_preserve_configuration_and_runtime() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin, client="qwen")
        assert installed.returncode == 0, installed.stderr
        paths = [harness.home / ".qwen/settings.json", harness.home / ".trade-helper/runtime-state.json", harness.home / ".trade-helper/config/trade-helper.json"]
        before = [path.read_bytes() for path in paths]

        process, status = harness.run_install(plugin, client="qwen", action="status")
        repaired, result = harness.run_install(plugin, client="qwen", action="repair")

        assert process.returncode == repaired.returncode == 0
        assert status["status"] == "ready"
        assert result["status"] == "unchanged"
        assert [path.read_bytes() for path in paths] == before
        assert len(list((harness.home / ".trade-helper/runtimes").iterdir())) == 1
    finally:
        harness.cleanup()


def test_uninstall_preserves_business_data_and_custom_skills() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin, client="qwen")
        assert installed.returncode == 0, installed.stderr
        home = harness.home / ".trade-helper"
        preserved = [home / "data/customers.sqlite", home / "config/trade-helper.json", home / "runtime-state.json"]
        for name in ("outbox/sample.jpg", "config/smtp.json", "backups/previous.sqlite"):
            path = home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"private sentinel retained")
            preserved.append(path)
        before = [path.read_bytes() for path in preserved]
        skill = harness.home / ".qwen/skills/customer-info-manager/SKILL.md"
        skill.write_bytes(b"user customized skill")
        config = harness.home / ".qwen/settings.json"
        value = json.loads(config.read_bytes())
        value["mcpServers"]["other"] = {"command": "other-server"}
        config.write_text(json.dumps(value))

        process, result = harness.run_install(plugin, client="qwen", action="uninstall")
        repeated, repeated_result = harness.run_install(plugin, client="qwen", action="uninstall")

        assert process.returncode == repeated.returncode == 0
        assert result["status"] == repeated_result["status"] == "uninstalled"
        assert [path.read_bytes() for path in preserved] == before
        assert skill.read_bytes() == b"user customized skill"
        assert set(json.loads(config.read_bytes())["mcpServers"]) == {"other"}
        assert any(item["code"] == "CUSTOM_SKILL_RETAINED" for item in result["warnings"])
    finally:
        harness.cleanup()


def test_codex_uninstall_failure_restores_mcp_and_plugin_state() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin)
        assert installed.returncode == 0, installed.stderr
        before = harness.state_path.read_bytes()

        process, result = harness.run_install(plugin, action="uninstall", FAKE_CODEX_FAIL="plugin_remove")

        assert process.returncode == 1
        assert result["status"] == "failed"
        assert harness.state_path.read_bytes() == before
    finally:
        harness.cleanup()


def test_codex_uninstall_removes_own_plugin_and_mcp_without_other_entries() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin)
        assert installed.returncode == 0, installed.stderr
        state = harness.state()
        state["mcp"]["other"] = {"command": "retained"}
        harness.write_state(state)

        process, result = harness.run_install(plugin, action="uninstall")
        repeated, again = harness.run_install(plugin, action="uninstall")

        assert process.returncode == repeated.returncode == 0
        assert result["status"] == again["status"] == "uninstalled"
        state = harness.state()
        assert state["plugin"]["installed"] is False
        assert state["mcp"] == {"other": {"command": "retained"}}
        assert (harness.home / ".trade-helper/data/customers.sqlite").is_file()
    finally:
        harness.cleanup()


def test_codex_repair_corrects_a_broken_runtime_registration() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin)
        assert installed.returncode == 0, installed.stderr
        value = harness.state()
        value["mcp"]["trade-helper"]["command"] = "/missing/runtime/python"
        value["mcp"]["trade-helper"]["env"] = {"TRADE_HELPER_CONFIG": "/custom/customer/config.json"}
        harness.write_state(value)

        inspected, status = harness.run_install(plugin, action="status")
        repaired, result = harness.run_install(plugin, action="repair")

        assert inspected.returncode == 1
        assert status["status"] == "needs_repair"
        assert repaired.returncode == 0, repaired.stderr
        assert result["verification"]["status"] == "passed"
        entry = harness.state()["mcp"]["trade-helper"]
        assert entry["command"] == payload["runtime"]["python"]
        assert entry["env"] == {"TRADE_HELPER_CONFIG": "/custom/customer/config.json"}
    finally:
        harness.cleanup()


def test_repair_restores_missing_skill_and_preserves_healthy_client_extensions() -> None:
    import shutil

    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin, client="qwen")
        assert installed.returncode == 0, installed.stderr
        missing = harness.home / ".qwen/skills/customer-info-manager"
        shutil.rmtree(missing)
        customized = harness.home / ".qwen/skills/sample-image-email/SKILL.md"
        customized.write_bytes(b"customized instructions retained")
        settings = harness.home / ".qwen/settings.json"
        value = json.loads(settings.read_bytes())
        value["mcpServers"]["trade-helper"]["env"] = {"TRADE_HELPER_CONFIG": "/existing/custom/config.json"}
        value["mcpServers"]["trade-helper"]["custom_extension"] = {"retained": True}
        settings.write_text(json.dumps(value))
        expected = value["mcpServers"]["trade-helper"]

        inspected, status = harness.run_install(plugin, client="qwen", action="status")
        repaired, result = harness.run_install(plugin, client=("qwen", "kimi"), action="repair")

        assert inspected.returncode == 1
        assert any(issue["code"] == "CLIENT_SKILL_MISSING" for issue in status["errors"])
        assert repaired.returncode == 0, repaired.stderr
        assert result["verification"]["status"] == "passed"
        assert (missing / "SKILL.md").is_file()
        assert customized.read_bytes() == b"customized instructions retained"
        assert json.loads(settings.read_bytes())["mcpServers"]["trade-helper"] == expected
    finally:
        harness.cleanup()


def test_uninstall_reports_retained_custom_registration_without_overwriting_it() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        config = harness.home / ".qwen/settings.json"
        config.parent.mkdir()
        original = b'{"mcpServers":{"trade-helper":{"command":"custom-server","args":["--custom"]}}}'
        config.write_bytes(original)

        process, result = harness.run_install(plugin, client="qwen", action="uninstall")

        assert process.returncode == 0, process.stderr
        assert result["status"] == "uninstalled_with_retained_settings"
        assert result["registration"]["qwen"]["status"] == "retained_custom"
        assert config.read_bytes() == original
    finally:
        harness.cleanup()


def test_codex_update_refuses_to_discard_options_hidden_by_native_list() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin)
        assert installed.returncode == 0, installed.stderr
        state = harness.state()
        state["mcp"]["trade-helper"]["enabled_tools"] = ["customer_search"]
        state["mcp"]["trade-helper"]["required"] = True
        harness.write_state(state)
        before = harness.state_path.read_bytes()
        selection = harness.home / ".trade-helper/runtime-state.json"
        original_selection = selection.read_bytes()

        process, result = harness.run_install(plugin, action="update")

        assert process.returncode == 1
        assert result["errors"][0]["code"] == "CODEX_CUSTOM_CONFIG_REQUIRES_REVIEW"
        assert harness.state_path.read_bytes() == before
        assert selection.read_bytes() == original_selection
    finally:
        harness.cleanup()
