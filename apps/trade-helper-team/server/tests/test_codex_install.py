"""Exercise the dedicated Codex installer offline with a miniature release."""

import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tarfile

import pytest


@pytest.mark.parametrize("platform", ["Darwin:arm64", "Linux:aarch64", "Linux:x86_64"])
def test_codex_installer_repairs_missing_tools(tmp_path: Path, platform: str):
    source = Path(__file__).resolve().parents[2] / "ops" / "install-codex.sh"
    script = source.read_text()
    version = re.search(r"^version=(.+)$", script, re.M)[1]
    cli = f"#!/bin/sh\necho 'codex-cli {version}'\n".encode()
    archive = tmp_path / "release.tar.gz"
    tools = ("codex-code-mode-host", "codex-exec-server")
    with tarfile.open(archive, "w:gz") as package:
        for name in ("codex", *tools):
            contents = cli if name == "codex" else b"#!/bin/sh\nexit 0\n"
            item = tarfile.TarInfo(f"bin/{name}")
            item.size = len(contents)
            package.addfile(item, io.BytesIO(contents))

    # Pin the test copy to the fixture digest. Leave the actual digest check intact.
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    installer = tmp_path / "install.sh"
    installer.write_text(re.sub(r"sha=[0-9a-f]{64}", "sha=" + digest, script))
    system, arch = platform.split(":")
    for command, body in {
        "uname": f'if [[ "$1" == -s ]]; then echo {system}; else echo {arch}; fi',
        "curl": '[[ "$*" == *"/codex-package-"* ]] || exit 1\ncp "$ARCHIVE" "${!#}"',
    }.items():
        stub = tmp_path / command
        stub.write_text("#!/bin/bash\n" + body + "\n")
        stub.chmod(0o755)
    target = tmp_path / "team bin" / "codex"
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "ARCHIVE": str(archive)}
    command = ["bash", str(installer), str(target)]
    subprocess.run(command, env=env, check=True)
    assert target.read_bytes() == cli
    for tool in tools:
        helper = target.with_name(tool)
        helper.unlink()
        subprocess.run(command, env=env, check=True)
        assert os.access(helper, os.X_OK)

    archive.write_bytes(b"invalid download")
    subprocess.run(command, env=env, check=True)  # Already complete, no download.
    target.with_name(tools[0]).unlink()
    assert subprocess.run(command, env=env).returncode != 0
    assert target.read_bytes() == cli
    assert not target.with_name(tools[0]).exists()
