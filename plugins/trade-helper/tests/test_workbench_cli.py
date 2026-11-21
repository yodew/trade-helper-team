"""The public CLI must dispatch lifecycle actions and keep credentials private."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_cli_json_lifecycle_and_invalid_port_preserve_business_files(tmp_path: Path) -> None:
    root = tmp_path / "工作台 资料"
    database = tmp_path / "历史 客户.sqlite"
    database.write_bytes(b"existing historical file, never opened by lifecycle")
    original = database.read_bytes()
    env = dict(os.environ, TRADE_HELPER_HOME=str(root), TRADE_HELPER_CONFIG=str(root / "config/trade-helper.json"))

    def invoke(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "trade_helper.cli", "workbench", *arguments, "--json"], env=env, capture_output=True, text=True, timeout=15, check=False)

    try:
        absent = invoke("status")
        assert absent.returncode == 0
        assert json.loads(absent.stdout)["status"] == "stopped"
        assert not root.exists()
        invalid = invoke("start", "--port", "65536", "--db", str(database))
        assert invalid.returncode == 1
        assert json.loads(invalid.stdout)["errors"][0]["code"] == "WORKBENCH_OPERATION_FAILED"
        assert not root.exists()
        started = invoke("start", "--db", str(database))
        assert started.returncode == 0, started.stderr
        running = json.loads(started.stdout)
        assert running["status"] == "running"
        assert json.loads(invoke("status").stdout)["instance_id"] == running["instance_id"]
        opened = invoke("open", "--db", str(database), "--no-browser")
        assert opened.returncode == 0, opened.stderr
        public = json.loads(opened.stdout)
        assert public["instance_id"] == running["instance_id"]
        assert Path(public["launch_document"]).is_file()
        assert set(public) == {"status", "url", "pid", "instance_id", "opened", "launch_document"}
        private = json.loads((root / "run/workbench/server.json").read_text())
        assert private["secret"] not in started.stdout + opened.stdout
        stopped = invoke("stop")
        assert stopped.returncode == 0
        assert json.loads(stopped.stdout)["status"] == "stopped"
        assert database.read_bytes() == original
    finally:
        invoke("stop")
