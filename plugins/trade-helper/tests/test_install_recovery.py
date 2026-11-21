"""Registration failures must preserve previous client state and recovery evidence."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from support.install_harness import CleanInstallHarness

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install_files


@pytest.fixture(autouse=True)
def isolated_registration_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "managed"))


def test_registration_lock_rejects_a_competing_installer(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    with install_files.registration_transaction((config,)):
        with pytest.raises(install_files.InstallationBusyError):
            with install_files.registration_transaction((config,)):
                config.write_bytes(b"unexpected write")

    assert not config.exists()


def test_atomic_replacement_failure_preserves_original_bytes(tmp_path: Path) -> None:
    config = tmp_path / "配置 空格" / "settings.json"
    config.parent.mkdir()
    original = b'{ "custom": "retain formatting" }\n'
    config.write_bytes(original)

    with patch.object(install_files.os, "replace", side_effect=PermissionError("read only")):
        with pytest.raises(PermissionError):
            install_files.atomic_write(config, b'{"replacement": true}')

    assert config.read_bytes() == original
    assert list(config.parent.iterdir()) == [config]


def test_same_run_backups_have_distinct_private_paths(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_bytes(b'{"keep":true}')

    first = install_files.backup_file(config)
    second = install_files.backup_file(config)

    assert first is not None and second is not None
    assert first != second
    assert first.read_bytes() == second.read_bytes() == b'{"keep":true}'
    if os.name == "posix":
        assert stat.S_IMODE(first.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory permission contract")
def test_read_only_directory_rejects_write_without_changing_configuration(tmp_path: Path) -> None:
    directory = tmp_path / "只读"
    directory.mkdir()
    config = directory / "settings.json"
    config.write_bytes(b"original")
    directory.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            install_files.atomic_write(config, b"replacement")
        assert config.read_bytes() == b"original"
    finally:
        directory.chmod(0o700)


def test_registration_rollback_retains_snapshot_if_restoration_fails(tmp_path: Path) -> None:
    config = tmp_path / "settings.json"
    config.write_bytes(b"original")

    with pytest.raises(install_files.RegistrationRestoreError) as raised:
        with patch.object(install_files.os, "replace", side_effect=PermissionError("locked")):
            with install_files.registration_transaction((config,)):
                config.write_bytes(b"changed")
                raise RuntimeError("installation failed")

    recovery = raised.value.recovery_path
    try:
        assert (recovery / "0").read_bytes() == b"original"
        assert str(config) in (recovery / "recovery.txt").read_text(encoding="utf-8")
        if os.name == "posix":
            assert stat.S_IMODE(recovery.stat().st_mode) == 0o700
    finally:
        shutil.rmtree(recovery)


def test_second_client_failure_restores_first_client_config_and_skills() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        qwen = harness.home / ".qwen"
        skill = qwen / "skills" / "customer-info-manager" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(b"prior user-customized skill")
        original = b'{ "custom": true, "mcpServers": {"other": {"command":"existing"}} }\n'
        (qwen / "settings.json").write_bytes(original)
        kimi = harness.home / ".kimi"
        kimi.mkdir()
        (kimi / "mcp.json").write_bytes(b"invalid JSON retained")

        result, payload = harness.run_install(plugin, client=("qwen", "kimi"))

        assert result.returncode != 0
        assert payload["errors"][0]["code"] == "CLIENT_CONFIG_INVALID"
        assert (qwen / "settings.json").read_bytes() == original
        assert skill.read_bytes() == b"prior user-customized skill"
        assert sorted(path.name for path in (qwen / "skills").iterdir()) == ["customer-info-manager"]
        assert (kimi / "mcp.json").read_bytes() == b"invalid JSON retained"
        assert not (kimi / "skills").exists()
    finally:
        harness.cleanup()


@pytest.mark.parametrize("installed,enabled", [(False, False), (True, False), (True, True)])
def test_codex_verification_failure_restores_plugin_marketplace_and_mcp_state(installed: bool, enabled: bool) -> None:
    harness = CleanInstallHarness()
    try:
        harness.set_plugin_state(installed=installed, enabled=enabled)
        original = harness.state_path.read_bytes()
        plugin_cache = harness.home / ".codex" / "plugins" / "cache" / "trade-helper-local" / "trade-helper"
        marker = plugin_cache / "0.3.2" / "install-marker.txt"
        if installed:
            marker.parent.mkdir(parents=True)
            marker.write_bytes(b"previous installation")
        plugin = harness.source_tree()

        result, payload = harness.run_install(plugin, FAKE_CODEX_FAIL="mcp_get")

        assert result.returncode != 0
        assert payload["errors"][0]["code"] == "CODEX_MCP_NOT_REGISTERED"
        assert harness.state_path.read_bytes() == original
        if installed:
            assert marker.read_bytes() == b"previous installation"
        else:
            assert not plugin_cache.exists()
    finally:
        harness.cleanup()


def test_unicode_and_space_release_path_installs_and_verifies_mcp() -> None:
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        destination = harness.root / "发布 包 中文"
        plugin.parents[1].rename(destination)
        plugin = destination / "plugins" / "trade-helper"

        result, payload = harness.run_install(plugin, client="qwen")

        assert result.returncode == 0, result.stderr
        assert payload["verification"]["status"] == "passed"
        assert payload["verification"]["checks"]["mcp_start"] is True
    finally:
        harness.cleanup()


def test_stale_client_directory_is_distinguished_from_missing_client(tmp_path: Path) -> None:
    (tmp_path / ".qwen").mkdir()
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    launcher = (
        f"import sys; sys.path.insert(0, {str(scripts)!r}); import install; "
        "install._find_codex = lambda: None; install.main(['--json'])"
    )

    result = subprocess.run(
        [sys.executable, "-c", launcher],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(tmp_path), "PATH": "", "CODEX_HOME": str(tmp_path / ".codex")},
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["errors"][0]["code"] == "CLIENT_EXECUTABLE_MISSING"
    assert payload["errors"][0]["stage"] == "client_detection"


@pytest.mark.parametrize("runtime_entry", ["bin/python3", "Scripts/python.exe"])
def test_registration_preserves_native_runtime_layout_and_unicode_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runtime_entry: str,
) -> None:
    import install as installer

    workspace = tmp_path / "客户 资料"
    executable = workspace / "runtime" / runtime_entry
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"runtime placeholder")
    monkeypatch.setenv("TRADE_HELPER_HOME", str(workspace))
    config = tmp_path / "客户端 设置.json"

    installer._install_mcp(config, dry_run=False)

    registration = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["trade-helper"]
    assert registration["command"] == str(executable)
    assert registration["args"] == ["-m", "trade_helper.mcp_server"]


@pytest.mark.parametrize("structured", [False, True])
def test_invalid_arguments_return_exit_two_for_both_output_modes(structured: bool) -> None:
    script = Path(__file__).resolve().parents[1] / "scripts" / "install.py"
    arguments = ["--client", "unknown", *(["--json"] if structured else [])]

    result = subprocess.run([sys.executable, str(script), *arguments], capture_output=True, text=True, check=False)

    assert result.returncode == 2


@pytest.mark.skipif(os.name != "posix", reason="POSIX shell entrypoint contract")
def test_shell_entrypoint_preserves_installer_failure_code(tmp_path: Path) -> None:
    plugin = tmp_path / "插件 发布"
    scripts = plugin / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "install.py").write_text("raise SystemExit(7)\n", encoding="utf-8")
    (scripts / "bootstrap-run.sh").write_text('#!/bin/sh\nexec "$FAKE_PYTHON" "$(dirname "$0")/install.py" "$@"\n', encoding="utf-8")
    entrypoint = plugin / "install.command"
    shutil.copy2(Path(__file__).resolve().parents[1] / "install.command", entrypoint)

    result = subprocess.run(["/bin/sh", str(entrypoint)], input="\n", capture_output=True, text=True, check=False, env={**os.environ, "FAKE_PYTHON": sys.executable})

    assert result.returncode == 7
