"""Release metadata and production upgrade guards. Never run the real installer here."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib

import pytest

from trade_helper_team import __version__

APP = Path(__file__).resolve().parents[2]
ROOT = APP.parents[1]


def test_team_release_metadata():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert tomllib.loads((APP / "server/pyproject.toml").read_text())["project"]["version"] == __version__
    assert json.loads((APP / "web/package.json").read_text())["version"] == __version__
    tag = "team-v" + __version__
    assert tag in (ROOT / "README.md").read_text()
    assert (ROOT / "CHANGELOG.md").read_text().split("\n## ", 1)[1].startswith(tag + " ")
    release = subprocess.check_output(["bash", APP / "ops/release-id.sh"], text=True).strip()
    assert re.fullmatch(re.escape(__version__) + "-[a-f0-9]{32}", release)


@pytest.mark.parametrize("option", ["--check", "--apply", "--init-new"])
def test_no_new_installation_from_upgrade(tmp_path: Path, option: str):
    result = subprocess.run(["bash", APP / "ops/upgrade.sh", option], env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]})
    assert result.returncode != 0
    assert not list(tmp_path.iterdir())


def test_upgrade_version_order():
    for old, new, allowed in [("0.9.0", "0.10.0", True), ("0.10.0", "0.9.0", False), ("1.1.1", "1.1.1", True)]:
        result = subprocess.run(["bash", "-ec", 'source ops/deployment-preflight.sh; check_upgrade_version "$1" "$2"',
                                 "bash", old + "-abc", new + "-def"], cwd=APP)
        assert (result.returncode == 0) is allowed


def test_upgrade_preflight_reads_existing_identity_without_rebinding(tmp_path: Path):
    data = tmp_path / "original"
    registry = tmp_path / "registration"
    registry.mkdir()
    (data / "keys").mkdir(parents=True)
    key = data / "keys/mail.key"
    key.write_bytes(b"fixture")
    identity = "123:456 " + hashlib.sha256(key.read_bytes()).hexdigest()
    for root in (registry, data):
        (root / "database-identity").write_text(identity + "\n")

    def verify(current: str):
        return subprocess.run(["bash", "-ec", 'source ops/deployment-preflight.sh; verify_database "$1"', "bash", current],
                              cwd=APP, env={"PATH": os.environ["PATH"], "data_dir": str(data), "registry_dir": str(registry)})

    assert verify("123:456").returncode == 0
    assert verify("123:457").returncode != 0
    key.write_bytes(b"different")
    assert verify("123:456").returncode != 0
    for root in (registry, data):
        assert (root / "database-identity").read_text() == identity + "\n"
