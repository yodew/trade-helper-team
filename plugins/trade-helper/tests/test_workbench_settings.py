"""Settings preserve historical JSON, private credentials and read-only status semantics."""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from unittest.mock import patch

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord
from trade_helper.workbench_settings import SettingsService, preferences
from trade_helper.runtime_activity import runtime_activity_lock


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    selected = tmp_path / "设置 资料"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(selected))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(selected / "config/trade-helper.json"))
    for name in tuple(os.environ):
        if name.startswith("SMTP_"):
            monkeypatch.delenv(name)
    return selected


@pytest.fixture
def client(root: Path) -> Iterator[TestClient]:
    record = ServiceRecord(instance_id="c" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19543, pid=123, started_at=datetime.now(timezone.utc), customer_db=root / "data/customers.sqlite")
    sessions = SessionRegistry(record)
    grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
    with TestClient(create_workbench_app(AppContext(record, sessions, lambda: None)), base_url=record.origin) as browser:
        browser.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
        browser.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": record.origin})
        yield browser


def test_read_only_settings_default_light_without_creating_workspace(client: TestClient, root: Path) -> None:
    theme = client.get("/api/preferences")
    status = client.get("/api/settings")
    backups = client.get("/api/backups")
    sender = client.get("/api/settings/sender")

    assert 'data-theme="light"' in client.get("/").text
    assert theme.json()["theme"] == "light"
    assert status.json()["database_status"] == "missing"
    assert status.json()["customer_db"] == str(root / "data/customers.sqlite")
    assert backups.json()["items"] == []
    assert sender.json()["configured"] is False
    assert not root.exists()


def test_theme_preserves_unknown_fields_and_survives_new_service_identity(client: TestClient, root: Path) -> None:
    path = root / "config/workbench.json"
    path.parent.mkdir(parents=True)
    original = b'{"version":1,"theme":"light","future_extension":{"keep":true}}\n'
    path.write_bytes(original)
    initial = client.get("/api/preferences").json()

    saved = client.patch("/api/preferences", json={"theme": "dark", "expected_revision": initial["revision"]})
    stale = client.patch("/api/preferences", json={"theme": "light", "expected_revision": initial["revision"]})

    assert saved.status_code == 200 and saved.json()["theme"] == "dark"
    assert stale.status_code == 409
    assert 'data-theme="dark"' in client.get("/").text
    assert json.loads(path.read_bytes())["future_extension"] == {"keep": True}
    assert next((path.parent / ".settings-history").glob("workbench.json.*.bak")).read_bytes() == original
    different = ServiceRecord(instance_id="d" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=29543, pid=321, started_at=datetime.now(timezone.utc), customer_db=root / "data/customers.sqlite")
    assert preferences(SettingsService.current(different, "Asia/Shanghai")).theme == "dark"
    assert not (root / "data/customers.sqlite").exists()


@pytest.mark.parametrize("contents", [b'{"version":2,"theme":"dark"}', b'{"theme":"system"}', b'broken JSON'])
def test_unsupported_preferences_are_preserved(client: TestClient, root: Path, contents: bytes) -> None:
    path = root / "config/workbench.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(contents)

    response = client.patch("/api/preferences", json={"theme": "light", "expected_revision": "0" * 64})

    assert response.status_code == 409
    assert path.read_bytes() == contents
    assert 'data-theme="light"' in client.get("/").text


def test_sender_save_keeps_blank_secret_and_extensions_without_smtp_connection(client: TestClient, root: Path) -> None:
    path = root / "config/smtp.json"
    path.parent.mkdir(parents=True)
    original = {"host": "smtp.example.test", "port": 587, "from_email": "sender@example.test", "username": "sender@example.test", "password": "synthetic-original-secret", "use_tls": True, "custom_extension": {"keep": [1, 2]}}
    path.write_text(json.dumps(original))
    before = path.read_bytes()
    view = client.get("/api/settings/sender")
    assert "synthetic-original-secret" not in view.text and "password" not in view.json()
    request = {key: view.json()[key] for key in ("host", "port", "username", "from_email", "from_name", "reply_to", "sender_company", "transport")}
    request.update(expected_revision=view.json()["revision"], password="", from_name="Updated sender")

    with patch("smtplib.SMTP") as smtp, patch("smtplib.SMTP_SSL") as ssl:
        response = client.put("/api/settings/sender", json=request)
        smtp.assert_not_called()
        ssl.assert_not_called()

    assert response.status_code == 200
    assert "synthetic-original-secret" not in response.text
    result = json.loads(path.read_text())
    assert result["password"] == original["password"]
    assert result["custom_extension"] == original["custom_extension"]
    assert result["from_name"] == "Updated sender"
    backup = next((path.parent / ".settings-history").glob("smtp.json.*.bak"))
    assert backup.read_bytes() == before
    if os.name == "posix":
        assert backup.stat().st_mode & 0o077 == path.stat().st_mode & 0o077 == 0
    stale = client.put("/api/settings/sender", json=request)
    assert stale.status_code == 409


def test_sender_change_refuses_active_delivery(client: TestClient, root: Path) -> None:
    view = client.get("/api/settings/sender").json()
    request = {"host": "smtp.example.test", "port": 587, "username": "sender@example.test", "password": "synthetic-secret", "from_email": "sender@example.test", "transport": "starttls", "expected_revision": view["revision"]}

    with runtime_activity_lock():
        response = client.put("/api/settings/sender", json=request)

    assert response.status_code == 409
    assert not (root / "config/smtp.json").exists()
    assert "synthetic-secret" not in response.text


def test_failed_configuration_replace_keeps_original_bytes(client: TestClient, root: Path) -> None:
    path = root / "config/workbench.json"
    path.parent.mkdir(parents=True)
    original = b'{"version":1,"theme":"light","custom":[1,2]}\n'
    path.write_bytes(original)
    revision = client.get("/api/preferences").json()["revision"]

    original_replace = os.replace

    def fail_target_replace(source: Path, target: Path) -> None:
        if target == path:
            raise OSError("synthetic replace failure")
        original_replace(source, target)

    with patch("trade_helper.private_files.os.replace", side_effect=fail_target_replace):
        result = client.patch("/api/preferences", json={"theme": "dark", "expected_revision": revision})

    assert result.status_code == 503
    assert next((path.parent / ".settings-history").glob("workbench.json.*.bak")).read_bytes() == original
    assert path.read_bytes() == original
    assert not [item for item in path.parent.glob(".workbench.json*") if not item.name.endswith(".trade-helper.lock")]
