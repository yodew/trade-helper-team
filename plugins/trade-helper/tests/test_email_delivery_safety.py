"""SMTP uncertainty, immutable previews, and customer revisions at the real sender."""

from __future__ import annotations

import json
import smtplib
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import pytest

from trade_helper.config import ensure_workspace
from trade_helper.database import CustomerDatabase
from trade_helper.email_service import EmailPlanError, create_send_plan, get_send_plan, send_plan


@dataclass(frozen=True, slots=True)
class Scenario:
    database: CustomerDatabase
    image: Path
    smtp: Path
    plan_id: str
    token: str


@pytest.fixture
def scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Scenario:
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "managed"))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(tmp_path / "managed/config/trade-helper.json"))
    ensure_workspace()
    database = CustomerDatabase()
    customer = database.upsert({"company": "Example", "email": "buyer@example.test"})
    samples = tmp_path / "samples"
    samples.mkdir()
    image = samples / "样品.jpg"
    image.write_bytes(b"confirmed sample image")
    smtp = tmp_path / "smtp.json"
    smtp.write_text(json.dumps({"host": "smtp.example.test", "port": 25, "from_email": "sender@example.test", "use_tls": False}))
    preview = create_send_plan(sample_dir=samples, subject_template="Samples", body_template="Please review", customer_ids=[customer["customer_id"]])
    return Scenario(database, image, smtp, preview["plan_id"], preview["confirmation_token"])


class AcceptingSMTP:
    def __init__(self, **kwargs: str | int | float) -> None:
        self.messages: list[EmailMessage] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.messages.append(message)
        return {}


def test_post_acceptance_acknowledgement_failure_is_not_retried(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.email_delivery_state as state

    wire = AcceptingSMTP()
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    def refuse_event(connection, event):
        raise ValueError("simulated acknowledgement storage failure")

    monkeypatch.setattr(state, "append_event", refuse_event)

    result = send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert result["status"] == "needs_review"
    assert result["counts"] == {"unknown": 1}
    with pytest.raises(EmailPlanError):
        send_plan(scenario.plan_id, scenario.token, scenario.smtp)
    assert len(wire.messages) == 1
    assert get_send_plan(scenario.plan_id, scenario.token)["status"] == "needs_review"


def test_attachment_bytes_are_frozen_before_smtp_connection(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    wire = AcceptingSMTP()

    def connect(**kwargs):
        scenario.image.write_bytes(b"changed after preview validation")
        return wire

    monkeypatch.setattr(smtplib, "SMTP", connect)

    send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    parts = list(wire.messages[0].iter_attachments())
    assert parts[0].get_payload(decode=True) == b"confirmed sample image"


def test_concurrent_confirmation_cannot_change_the_active_sender_state(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    wire = AcceptingSMTP()
    original_send = wire.send_message
    refused: list[bool] = []

    def send(message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        with pytest.raises(EmailPlanError):
            send_plan(scenario.plan_id, scenario.token, scenario.smtp)
        refused.append(True)
        return original_send(message)

    monkeypatch.setattr(wire, "send_message", send)
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    result = send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert refused == [True]
    assert result["status"] == "completed"
    assert len(wire.messages) == 1


def test_delivery_and_customer_edit_keep_the_database_consistent(
    scenario: Scenario, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered, release = Event(), Event()
    wire = AcceptingSMTP()
    send_message = wire.send_message

    def wait_for_edit(message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        entered.set()
        if not release.wait(timeout=5):
            pytest.fail("customer update did not finish")
        return send_message(message)

    monkeypatch.setattr(wire, "send_message", wait_for_edit)
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    def send():
        return send_plan(scenario.plan_id, scenario.token, scenario.smtp, customer_db=scenario.database.path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(send)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(EmailPlanError):
                pool.submit(send).result(timeout=5)
            updated = scenario.database.update_fields(1, {"notes": "Parallel customer edit"})
            assert updated["notes"] == "Parallel customer edit"
        finally:
            release.set()
        assert first.result(timeout=5)["status"] == "completed"

    assert len(wire.messages) == 1
    with scenario.database.connect(read_only=True) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        customer = scenario.database.get(1)
        assert customer["notes"] == "Parallel customer edit"
        assert [event["event_type"] for event in customer["events"]].count("sample_email_sent") == 1


def test_email_event_advances_customer_revision_and_preserves_creation_time(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    with scenario.database.connect() as connection:
        connection.execute("UPDATE customers SET updated_at='2099-01-01T00:00:00+00:00'")
        connection.commit()
    before = scenario.database.get(1)
    wire = AcceptingSMTP()
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    after = scenario.database.get(1)
    assert datetime.fromisoformat(after["updated_at"]) > datetime.fromisoformat(before["updated_at"])
    assert after["created_at"] == before["created_at"]
    assert after["events"][0]["event_type"] == "sample_email_sent"


@pytest.mark.parametrize("transport_error", [smtplib.SMTPServerDisconnected("reply lost after DATA"), smtplib.SMTPDataError(251, b"unexpected positive response")])
def test_transport_ambiguity_requires_review_without_automatic_retry(scenario: Scenario, monkeypatch: pytest.MonkeyPatch, transport_error: smtplib.SMTPException) -> None:
    wire = AcceptingSMTP()

    def disconnect(message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        wire.messages.append(message)
        raise transport_error

    monkeypatch.setattr(wire, "send_message", disconnect)
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    result = send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert result["status"] == "needs_review"
    assert result["counts"] == {"unknown": 1}
    with pytest.raises(EmailPlanError):
        send_plan(scenario.plan_id, scenario.token, scenario.smtp)
    assert len(wire.messages) == 1


@pytest.mark.parametrize("change", ["address", "payload", "interrupted"])
def test_changed_or_uncertain_preview_stops_before_smtp(scenario: Scenario, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    with scenario.database.connect() as connection:
        match change:
            case "address":
                connection.execute("UPDATE customers SET email='changed@example.test'")
            case "payload":
                row = connection.execute("SELECT payload_json FROM send_plans").fetchone()
                payload = json.loads(row[0])
                payload["messages"][0]["body"] = "unconfirmed replacement"
                connection.execute("UPDATE send_plans SET payload_json=?", (json.dumps(payload),))
            case "interrupted":
                connection.execute("UPDATE email_deliveries SET status='sending'")
                connection.execute("UPDATE send_plans SET status='sending'")
        connection.commit()
    connections: list[bool] = []

    def connect(**kwargs):
        connections.append(True)
        return AcceptingSMTP()

    monkeypatch.setattr(smtplib, "SMTP", connect)

    with pytest.raises(EmailPlanError):
        send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert connections == []
    if change == "interrupted":
        result = get_send_plan(scenario.plan_id, scenario.token)
        assert result["status"] == "needs_review"
        assert result["counts"] == {"unknown": 1}


def test_multiple_recipient_header_is_refused_before_smtp(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    from trade_helper.email_values import canonical_json, hash_text

    with scenario.database.connect() as connection:
        payload = json.loads(connection.execute("SELECT payload_json FROM send_plans").fetchone()[0])
        payload["messages"][0]["email"] = "first@example.test, second@example.test"
        encoded = canonical_json(payload)
        connection.execute("UPDATE send_plans SET payload_json=?,plan_hash=?", (encoded, hash_text(encoded)))
        connection.commit()
    connections: list[bool] = []

    def connect(**kwargs):
        connections.append(True)
        return AcceptingSMTP()

    monkeypatch.setattr(smtplib, "SMTP", connect)

    with pytest.raises(EmailPlanError):
        send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert connections == []


def test_restore_cannot_erase_active_delivery_acknowledgement(scenario: Scenario, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from trade_helper.maintenance import MaintenanceError, RestoreRequest, create_backup, preview_restore, restore_database

    snapshot = create_backup(scenario.database.path, tmp_path / "backups")
    wire = AcceptingSMTP()
    original_send = wire.send_message

    def send(message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        accepted = original_send(message)
        preview = preview_restore(scenario.database.path, snapshot.path)
        with pytest.raises(MaintenanceError, match="正在"):
            restore_database(RestoreRequest(scenario.database.path, snapshot.path, preview.confirmation_token, tmp_path / "backups"))
        return accepted

    monkeypatch.setattr(wire, "send_message", send)
    monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

    result = send_plan(scenario.plan_id, scenario.token, scenario.smtp)

    assert result["status"] == "completed"
    assert result["counts"] == {"sent": 1}
    with pytest.raises(EmailPlanError):
        send_plan(scenario.plan_id, scenario.token, scenario.smtp)
    assert len(wire.messages) == 1


def test_custom_database_delivery_prevents_runtime_update(scenario: Scenario, monkeypatch: pytest.MonkeyPatch) -> None:
    from support.install_harness import CleanInstallHarness

    harness = CleanInstallHarness()
    try:
        plugin = harness.source_tree()
        installed, payload = harness.run_install(plugin, client="qwen")
        assert installed.returncode == 0, installed.stderr
        monkeypatch.setenv("TRADE_HELPER_HOME", str(harness.home / ".trade-helper"))
        monkeypatch.setenv("TRADE_HELPER_CONFIG", str(harness.home / ".trade-helper/config/trade-helper.json"))
        selection = harness.home / ".trade-helper/runtime-state.json"
        before = selection.read_bytes()
        wire = AcceptingSMTP()
        original_send = wire.send_message

        def send(message: EmailMessage) -> dict[str, tuple[int, bytes]]:
            process, result = harness.run_install(plugin, client="qwen", action="update")
            assert process.returncode == 1
            assert result["errors"][0]["code"] == "DELIVERY_OR_MAINTENANCE_ACTIVE"
            return original_send(message)

        monkeypatch.setattr(wire, "send_message", send)
        monkeypatch.setattr(smtplib, "SMTP", lambda **kwargs: wire)

        result = send_plan(scenario.plan_id, scenario.token, scenario.smtp, customer_db=scenario.database.path)

        assert result["status"] == "completed"
        assert selection.read_bytes() == before
        assert len(wire.messages) == 1
    finally:
        harness.cleanup()

def test_mail_template_rendering_preserves_safe_formats_and_bounds_expansion() -> None:
    from trade_helper.email_service import render_template
    from trade_helper.email_values import EmailPlanError

    values = {"name": "Ana"}
    assert render_template("{{{name:>6}}} {name!r}", values) == "{   Ana} 'Ana'"
    with pytest.raises(EmailPlanError, match="width"):
        render_template("{name:>1000000}", values)
    with pytest.raises(EmailPlanError, match="rendered email"):
        render_template("{name:>40000}{name:>40000}", values)
