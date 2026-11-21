"""Native shell bootstrap verifies downloads before running a managed interpreter."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import pytest

from support.install_harness import CleanInstallHarness, SUPPORT_ROOT


@dataclass(frozen=True, slots=True)
class BootstrapFixture:
    harness: CleanInstallHarness
    plugin: Path
    archive: Path
    managed: Path
    blocked_log: Path

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(self.plugin / "scripts/bootstrap-run.sh"), *arguments],
            env=self.harness.environment(
                TRADE_HELPER_HOME=str(self.managed), TRADE_HELPER_CONFIG=str(self.managed / "config/trade-helper.json"),
                TRADE_HELPER_BOOTSTRAP_ARCHIVE=str(self.archive),
            ), capture_output=True, text=True, check=False, timeout=30,
        )


@pytest.fixture
def bootstrap() -> Iterator[BootstrapFixture]:
    if os.name == "nt":
        pytest.skip("POSIX shell contract; PowerShell requires separate native validation")
    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        destination = harness.root / "发布 中文 空格"
        plugin.parents[1].rename(destination)
        plugin = destination / "plugins/trade-helper"
        manifest = plugin / "scripts/bootstrap-assets.tsv"
        rows = list(csv.DictReader(io.StringIO(manifest.read_text()), delimiter="\t"))
        current = platform.system() + "-" + platform.machine()
        row = next(item for item in rows if item["platform"] == current)
        archive = harness.root / "pinned-uv.tar.gz"
        fake = (SUPPORT_ROOT / "fake_uv.py").read_text().replace("#!/usr/bin/env python3", "#!" + sys.executable).encode()
        with tarfile.open(archive, "w:gz") as bundle:
            item = tarfile.TarInfo(row["archive"].removesuffix(".tar.gz") + "/uv")
            item.size, item.mode = len(fake), 0o700
            bundle.addfile(item, io.BytesIO(fake))
        row["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=["platform", "archive", "sha256"], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        manifest.write_text(output.getvalue())
        blocked = harness.root / "global-python-was-called"
        for name in ("python", "python3"):
            shim = harness.bin / name
            shim.write_text(f"#!/bin/sh\ntouch '{blocked}'\nexit 92\n")
            shim.chmod(0o700)
        yield BootstrapFixture(harness, plugin, archive, harness.home / "受管 目录", blocked)
    finally:
        harness.cleanup()


def test_pythonless_entry_reaches_real_mcp_verification_without_global_python_lookup(bootstrap: BootstrapFixture) -> None:
    process = bootstrap.run("--client", "qwen", "--install-missing", "--json")

    assert process.returncode == 0, process.stderr
    payload = json.loads(process.stdout)
    assert payload["verification"]["status"] == "passed"
    assert payload["verification"]["checks"]["mcp_start"] is True
    assert not bootstrap.blocked_log.exists()
    assert (bootstrap.managed / "tools/uv/0.13.1/uv").is_file()
    assert (bootstrap.managed / "runtime-state.json").is_file()
    assert not (bootstrap.harness.home / ".local").exists()


def test_corrupt_download_is_never_executed_or_registered(bootstrap: BootstrapFixture) -> None:
    bootstrap.archive.write_bytes(b"tampered archive")

    process = bootstrap.run("--client", "qwen", "--install-missing", "--json")

    assert process.returncode == 1
    assert json.loads(process.stdout)["errors"][0]["code"] == "BOOTSTRAP_CHECKSUM_MISMATCH"
    assert not (bootstrap.managed / "tools/uv/0.13.1/uv").exists()
    assert not (bootstrap.managed / "runtime-state.json").exists()
    assert not (bootstrap.harness.home / ".qwen").exists()
    assert not bootstrap.blocked_log.exists()


@pytest.mark.parametrize("arguments,status", [(("--action", "status", "--json"), "not_installed"), (("--dry-run", "--json"), "planned")])
def test_readonly_bootstrap_does_not_create_managed_paths(bootstrap: BootstrapFixture, arguments: tuple[str, ...], status: str) -> None:
    process = bootstrap.run(*arguments)

    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["status"] == status
    assert not bootstrap.managed.exists()
    assert not bootstrap.blocked_log.exists()


@pytest.mark.parametrize("arguments", [("--client", "unknown", "--json"), ("--action", "--json")])
def test_invalid_bootstrap_arguments_have_structured_failure_without_downloads(bootstrap: BootstrapFixture, arguments: tuple[str, ...]) -> None:
    process = bootstrap.run(*arguments)

    assert process.returncode == 2
    assert json.loads(process.stdout)["errors"][0]["code"] == "INVALID_ARGUMENTS"
    assert not bootstrap.managed.exists()


def test_missing_dependencies_are_not_installed_without_install_missing(bootstrap: BootstrapFixture) -> None:
    process = bootstrap.run("--client", "qwen", "--json")

    assert process.returncode == 1
    assert json.loads(process.stdout)["errors"][0]["code"] == "BOOTSTRAP_PYTHON_UNAVAILABLE"
    assert not bootstrap.managed.exists()
