"""The native launcher must execute the verified generation, not new source files."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path


def test_launcher_keeps_verified_generation_when_plugin_source_changes(tmp_path: Path) -> None:
    plugin = tmp_path / "发布 中文"
    scripts = plugin / "scripts"
    scripts.mkdir(parents=True)
    original = Path(__file__).resolve().parents[1] / "scripts"
    for name in ("run_mcp.py", "install_runtime.py", "install_files.py"):
        shutil.copy2(original / name, scripts / name)
    home = tmp_path / "managed"
    runtime = home / "runtimes" / ("a" * 32) / "runtime"
    venv.EnvBuilder(with_pip=False).create(runtime)
    package = runtime / "site-packages/trade_helper"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "mcp_server.py").write_text("print('verified-generation')\n")
    source = plugin / "src/trade_helper"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text("")
    (source / "mcp_server.py").write_text("raise SystemExit('unverified-source')\n")
    (home / "runtime-state.json").write_text(json.dumps({"format_version": 1, "runtime": str(runtime)}))
    environment = {**os.environ, "HOME": str(tmp_path), "TRADE_HELPER_HOME": str(home), "TRADE_HELPER_UV_ENVIRONMENT": "", "PYTHONPATH": str(package.parent)}

    process = subprocess.run([sys.executable, str(scripts / "run_mcp.py")], capture_output=True, text=True, env=environment, check=False, timeout=10)

    assert process.returncode == 0, process.stderr
    assert process.stdout.strip() == "verified-generation"
