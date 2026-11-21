"""Diagnostic exports contain only the fixed status projection."""

import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from trade_helper.cli import main
from trade_helper.config import ensure_workspace
from trade_helper.database import CustomerDatabase


def test_diagnostics_ignores_business_contents_credentials_and_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    workspace = tmp_path / "private-customer-path"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(workspace))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(workspace / "config/trade-helper.json"))
    config = ensure_workspace()
    database = CustomerDatabase(Path(str(config["customer_db"])))
    database.upsert({"email": "private-customer@example.test", "notes": "private-trade-note"})
    Path(str(config["smtp_config"])).write_text('{"password":"private-smtp-secret"}', encoding="utf-8")
    (Path(str(config["logs_dir"])) / "server.log").write_text("private-log-token", encoding="utf-8")
    original = database.path.read_bytes()
    path = tmp_path / "diagnostics.zip"
    command = ["diagnostics", "--output", str(path), "--json"]

    main(command)
    assert json.loads(capsys.readouterr().out)["status"] == "created"
    with ZipFile(path) as archive:
        assert archive.namelist() == ["diagnostics.json"]
        decoded = archive.read("diagnostics.json").decode()
    summary = json.loads(decoded)
    assert summary["health"]["checks"]["database"] is True
    assert summary["health"]["checks"]["email_configured"] is True
    assert summary["workbench"]["status"] == "stopped"
    assert all(value not in decoded for value in (
        str(workspace), "private-customer@", "private-trade-note", "private-smtp-secret", "private-log-token", "paths",
    ))
    assert database.path.read_bytes() == original
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0
    complete = path.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(command)
    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "DIAGNOSTICS_WRITE_FAILED"
    assert path.read_bytes() == complete
