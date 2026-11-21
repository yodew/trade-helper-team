"""Staged updates preserve the working environment until full verification passes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from support.install_harness import CleanInstallHarness


def test_failed_update_retains_active_runtime_and_registration() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, payload = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        original_state = state_path.read_bytes()
        original_runtime = Path(json.loads(original_state)["runtime"])
        installed_code = original_runtime / "site-packages/trade_helper/__init__.py"
        original_code = installed_code.read_bytes()
        config_path = harness.home / ".qwen/settings.json"
        original_config = config_path.read_bytes()
        source = plugin / "src/trade_helper/__init__.py"
        source.write_bytes(source.read_bytes() + b"\n# changed candidate payload\n")
        # An invalid second client fails after the first registration has changed.
        kimi = harness.home / ".kimi/mcp.json"
        kimi.parent.mkdir()
        kimi.write_bytes(b"preserved invalid configuration")

        update, failure = harness.run_install(plugin, client=("qwen", "kimi"))

        assert update.returncode == 1
        assert failure["errors"][0]["code"] == "CLIENT_CONFIG_INVALID"
        assert state_path.read_bytes() == original_state
        assert config_path.read_bytes() == original_config
        assert installed_code.read_bytes() == original_code
        assert [path.resolve() for path in (harness.home / ".trade-helper/runtimes").iterdir()] == [original_runtime.parent]
    finally:
        harness.cleanup()


@pytest.mark.parametrize("changed_file", ["__init__.py", "workbench_static/index.html"])
def test_successful_update_keeps_previous_generation_and_reuses_healthy_runtime(changed_file: str) -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, payload = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        first_state = json.loads(state_path.read_bytes())
        source = plugin / "src/trade_helper" / changed_file
        source.write_bytes(source.read_bytes() + b"\n<!-- second generation -->\n" if changed_file.endswith(".html") else source.read_bytes() + b"\n# second generation\n")

        update, result = harness.run_install(plugin, client="qwen")

        assert update.returncode == 0, update.stderr
        current = json.loads(state_path.read_bytes())
        assert current["runtime"] != first_state["runtime"]
        assert (Path(current["runtime"]) / "site-packages/trade_helper" / changed_file).read_bytes() == source.read_bytes()
        assert current["previous_runtime"] == first_state["runtime"]
        assert Path(first_state["runtime"]).is_dir()
        entry = json.loads((harness.home / ".qwen/settings.json").read_bytes())["mcpServers"]["trade-helper"]
        assert Path(entry["command"]).parent.parent == Path(current["runtime"])
        before = state_path.read_bytes()
        repeat, repeated = harness.run_install(plugin, client="qwen")
        assert repeat.returncode == 0, repeat.stderr
        assert state_path.read_bytes() == before
        assert len(list((harness.home / ".trade-helper/runtimes").iterdir())) == 2
    finally:
        harness.cleanup()


def test_active_delivery_refuses_runtime_switch() -> None:
    from trade_helper.database_lock import delivery_maintenance_lock

    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, payload = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        before = state_path.read_bytes()
        settings = harness.home / ".qwen/settings.json"
        previous_settings = settings.read_bytes()
        source = plugin / "src/trade_helper/__init__.py"
        source.write_bytes(source.read_bytes() + b"\n# candidate while delivery is active\n")
        database = harness.home / ".trade-helper/data/customers.sqlite"

        with delivery_maintenance_lock(database):
            result, failure = harness.run_install(plugin, client="qwen")

        assert result.returncode == 1
        assert failure["errors"][0]["code"] == "DELIVERY_OR_MAINTENANCE_ACTIVE"
        assert state_path.read_bytes() == before
        assert settings.read_bytes() == previous_settings
    finally:
        harness.cleanup()


def test_incompatible_database_refuses_candidate_without_replacing_runtime() -> None:
    import sqlite3

    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, payload = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        before = state_path.read_bytes()
        database = harness.home / ".trade-helper/data/customers.sqlite"
        with sqlite3.connect(database) as connection:
            connection.execute("PRAGMA user_version=999")
        database_before = database.read_bytes()
        source = plugin / "src/trade_helper/__init__.py"
        source.write_bytes(source.read_bytes() + b"\n# incompatible candidate\n")

        result, failure = harness.run_install(plugin, client="qwen")

        assert result.returncode == 1
        assert failure["errors"][0]["code"] == "RUNTIME_SETUP_FAILED"
        assert state_path.read_bytes() == before
        assert database.read_bytes() == database_before
    finally:
        harness.cleanup()


def test_activation_write_failure_restores_selected_runtime_and_client() -> None:
    import subprocess
    import sys

    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, payload = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        config = harness.home / ".qwen/settings.json"
        before = (state_path.read_bytes(), config.read_bytes())
        launcher = f'''
import sys
sys.path.insert(0, {str(plugin / "scripts")!r})
import install
import install_runtime

def reject_selection(path, content):
    raise PermissionError("simulated activation failure")

install_runtime.atomic_write = reject_selection
install.main(["--action", "update", "--client", "qwen", "--install-missing", "--json"])
'''

        result = subprocess.run([sys.executable, "-c", launcher], env=harness.environment(), capture_output=True, text=True, check=False, timeout=30)

        assert result.returncode == 1
        assert json.loads(result.stdout)["errors"][0]["code"] == "CLIENT_CONFIG_NOT_WRITABLE"
        assert (state_path.read_bytes(), config.read_bytes()) == before
        assert len(list((harness.home / ".trade-helper/runtimes").iterdir())) == 1
    finally:
        harness.cleanup()


def test_repair_replaces_runtime_with_missing_workbench_asset_and_preserves_database() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        first, _ = harness.run_install(plugin, client="qwen")
        assert first.returncode == 0, first.stderr
        state_path = harness.home / ".trade-helper/runtime-state.json"
        previous = Path(json.loads(state_path.read_bytes())["runtime"])
        asset = next((previous / "site-packages/trade_helper/workbench_static/assets").glob("*.js"))
        database = harness.home / ".trade-helper/data/customers.sqlite"
        before = database.read_bytes()
        asset.unlink()

        repaired, result = harness.run_install(plugin, client="qwen", action="repair")

        assert repaired.returncode == 0, repaired.stderr
        current = Path(json.loads(state_path.read_bytes())["runtime"])
        assert current != previous
        installed = current / "site-packages/trade_helper/workbench_static/assets" / asset.name
        assert installed.read_bytes() == (plugin / "src/trade_helper/workbench_static/assets" / asset.name).read_bytes()
        assert database.read_bytes() == before
        assert result["verification"]["status"] == "passed"
    finally:
        harness.cleanup()
