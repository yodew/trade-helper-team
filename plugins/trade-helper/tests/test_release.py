"""Release payloads must be complete, repeatable, and free of private data."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest


REPOSITORY = Path(__file__).resolve().parents[3]
PLUGIN = Path("plugins/trade-helper")


def build(source: Path, destination: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(source / PLUGIN / "scripts/build_release.py"), "--output-dir", str(destination)],
        capture_output=True, text=True, check=False,
    )


@pytest.fixture
def source_tree(tmp_path: Path) -> Path:
    source = tmp_path / "发布 源码"
    shutil.copytree(
        REPOSITORY, source,
        ignore=shutil.ignore_patterns(".git", ".omo", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist"),
    )
    return source


def test_release_is_reproducible_and_extracts_into_a_working_install_plan(tmp_path: Path) -> None:
    first = build(REPOSITORY, tmp_path / "first")
    second = build(REPOSITORY, tmp_path / "second")
    assert first.returncode == second.returncode == 0, first.stderr + second.stderr
    first_payload = json.loads(first.stdout)
    second_payload = json.loads(second.stdout)
    archive = Path(first_payload["archive"])
    assert archive.read_bytes() == Path(second_payload["archive"]).read_bytes()
    assert first_payload["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    extracted = tmp_path / "解压 目录"
    with ZipFile(archive) as package:
        package.extractall(extracted)
        names = set(package.namelist())
    assert {"AGENTS.md", "INSTALL-AGENT.md", "plugins/trade-helper/AGENTS.md", ".agents/plugins/marketplace.json"} <= names
    manifest = json.loads((extracted / "release-manifest.json").read_text())
    for entry in manifest["files"]:
        assert hashlib.sha256((extracted / entry["path"]).read_bytes()).hexdigest() == entry["sha256"]
    home = tmp_path / "isolated-home"
    plan = subprocess.run(
        [sys.executable, str(extracted / PLUGIN / "scripts/install.py"), "--client", "qwen", "--dry-run", "--json"],
        capture_output=True, text=True, check=False,
        env={**os.environ, "HOME": str(home), "TRADE_HELPER_HOME": str(home / ".trade-helper")},
    )
    assert plan.returncode == 0, plan.stderr
    assert json.loads(plan.stdout)["status"] == "planned"
    assert not home.exists()


def test_release_excludes_customer_data_credentials_and_developer_outputs(source_tree: Path, tmp_path: Path) -> None:
    plugin = source_tree / PLUGIN
    private_paths = [
        "skills/customer-info-manager/data/customers.sqlite", "skills/sample-email-sender/outbox/preview.json",
        "config/smtp.json", ".venv/lib/private.py", "tests/screenshot.png", "customer-card-implementation.png",
        "skills/sample-email-sender/outbox/private.md",
    ]
    for relative in private_paths:
        path = plugin / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"private-release-sentinel")
    result = build(source_tree, tmp_path / "output")
    assert result.returncode == 0, result.stderr
    with ZipFile(json.loads(result.stdout)["archive"]) as package:
        names = set(package.namelist())
        assert all(str(PLUGIN / relative) not in names for relative in private_paths)
        assert all(b"private-release-sentinel" not in package.read(name) for name in names)


def test_release_records_schema_declaration_without_executing_runtime_source(source_tree: Path, tmp_path: Path) -> None:
    schema = source_tree / PLUGIN / "src/trade_helper/database_schema.py"
    schema.write_text(
        "from typing import Final\nSUPPORTED_READ_VERSIONS: Final = (0, 2)\n"
        "SUPPORTED_WRITE_VERSIONS: Final = (2,)\nraise RuntimeError('must not execute')\n",
        encoding="utf-8",
    )
    result = build(source_tree, tmp_path / "output")
    assert result.returncode == 0, result.stdout
    with ZipFile(json.loads(result.stdout)["archive"]) as package:
        declaration = json.loads(package.read("release-manifest.json"))["database_compatibility"]
    assert declaration == {
        "status": "declared", "read_versions": [0, 2], "write_versions": [2], "requires_structural_match": True,
    }


@pytest.mark.parametrize("failure", ["version", "symlink", "secret", "local_path", "missing_workbench_asset"])
def test_invalid_release_inputs_fail_without_publishing_a_package(source_tree: Path, tmp_path: Path, failure: str) -> None:
    plugin = source_tree / PLUGIN
    if failure == "version":
        path = plugin / "qwen-extension.json"
        manifest = json.loads(path.read_text())
        manifest["version"] = "99.0.0"
        path.write_text(json.dumps(manifest))
    elif failure == "symlink":
        (plugin / "src/trade_helper/link.py").symlink_to(plugin / "src/trade_helper/config.py")
    elif failure == "secret":
        (plugin / "src/trade_helper/leak.py").write_text('secret = "sk-proj-' + 'a' * 48 + '"\n')
    elif failure == "missing_workbench_asset":
        next((plugin / "src/trade_helper/workbench_static/assets").glob("*.js")).unlink()
    else:
        (plugin / "src/trade_helper/leak.py").write_text('path = "/Users/yangchen/Documents/private"\n')
    destination = tmp_path / "output"
    result = build(source_tree, destination)
    assert result.returncode != 0
    assert json.loads(result.stdout)["status"] == "failed"
    assert not list(destination.glob("*.zip"))
    assert "sk-proj-" not in result.stdout + result.stderr
