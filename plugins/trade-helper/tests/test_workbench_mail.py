"""Workbench mail from authenticated preview through persisted SMTP outcomes."""

from __future__ import annotations

import json
import secrets
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.codex_launch import AssistantPaths, CodexLaunch
from trade_helper.codex_service import AssistantService
from trade_helper.database import CustomerDatabase
from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord


def mail_client(database: CustomerDatabase, assistant: AssistantService | None = None) -> TestClient:
    record = ServiceRecord(
        instance_id="c" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19549,
        pid=123, started_at=datetime.now(timezone.utc), customer_db=database.path,
    )
    sessions = SessionRegistry(record)
    grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
    browser = TestClient(create_workbench_app(AppContext(record, sessions, lambda: None, assistant=assistant)), base_url=record.origin)
    browser.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
    browser.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": record.origin})
    return browser


class LocalFakeSMTP:
    def __init__(self, second_refused: bool) -> None:
        self.messages: list[EmailMessage] = []
        self.second_refused = second_refused

    def __enter__(self) -> LocalFakeSMTP:
        return self

    def __exit__(self, *_values: Exception | type[Exception] | None) -> None:
        return None

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.messages.append(message)
        if self.second_refused and len(self.messages) == 2:
            return {"second@example.test": (550, b"refused")}
        return {}


@pytest.fixture
def scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[CustomerDatabase, Path]:
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "资料"))
    config = tmp_path / "config.json"
    smtp = tmp_path / "smtp.json"
    config.write_text(json.dumps({"smtp_config": str(smtp), "send_delay_seconds": 0}))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(config))
    smtp.write_text(json.dumps({"host": "smtp.example.test", "port": 25, "from_email": "sender@example.test", "use_tls": False}))
    db = CustomerDatabase()
    db.upsert({"company": "甲", "email": "first@example.test"})
    db.upsert({"company": "乙", "email": "second@example.test"})
    samples = tmp_path / "样品 图"
    samples.mkdir()
    (samples / "样品.jpg").write_bytes(b"synthetic earlier image")
    return db, samples


def test_replaced_preview_sends_only_latest_recipient_content_and_attachment(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    db, samples = scenario
    smtp = LocalFakeSMTP(second_refused=False)
    monkeypatch.setattr(smtplib, "SMTP", lambda **_kwargs: smtp)
    browser = mail_client(db)
    draft = {"sample_directory": str(samples), "subject": "样品 {company}", "body": "旧正文", "customer_ids": [1]}
    original = browser.post("/api/mail/preview", json=draft)
    assert original.status_code == 201
    old_id = original.json()["plan_id"]
    assert "confirmation_token" not in original.json()

    new_folder = tmp_path / "新样品"
    new_folder.mkdir()
    (new_folder / "新图.png").write_bytes(b"latest synthetic image")
    revised = browser.post("/api/mail/preview", json={
        **draft, "sample_directory": str(new_folder), "body": "新正文", "customer_ids": [2], "replaces": old_id,
    })
    assert revised.status_code == 201
    assert revised.json()["messages"][0]["email"] == "second@example.test"
    assert revised.json()["files"] == ["新图.png"]
    assert browser.post("/api/mail/confirm", json={"plan_id": old_id, "confirmed": True}).status_code == 409
    current = {"plan_id": revised.json()["plan_id"]}
    assert browser.post("/api/mail/confirm", json=current).status_code == 422
    assert browser.post("/api/mail/confirm", json={**current, "confirmed": 1}).status_code == 422
    assert smtp.messages == []

    sent = browser.post("/api/mail/confirm", json={**current, "confirmed": True})
    assert sent.status_code == 200
    assert browser.post("/api/mail/confirm", json={**current, "confirmed": True}).status_code == 409
    assert len(smtp.messages) == 1
    assert smtp.messages[0]["To"].addresses[0].addr_spec == "second@example.test"
    assert smtp.messages[0].get_body().get_content().strip() == "新正文"
    assert [item.get_filename() for item in smtp.messages[0].iter_attachments()] == ["新图.png"]


def test_partial_delivery_remains_readable_after_restart(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    db, samples = scenario
    smtp = LocalFakeSMTP(second_refused=True)
    monkeypatch.setattr(smtplib, "SMTP", lambda **_kwargs: smtp)
    browser = mail_client(db)
    preview = browser.post("/api/mail/preview", json={
        "sample_directory": str(samples), "subject": "Samples", "body": "Review", "customer_ids": [1, 2],
    }).json()
    confirmation = {"plan_id": preview["plan_id"], "confirmed": True}
    sent = browser.post("/api/mail/confirm", json=confirmation)
    assert sent.status_code == 200
    assert sent.json()["status"] == "partial"

    reopened = mail_client(db)
    history = reopened.get("/api/mail/history").json()["items"][0]
    assert history["sent"] == 1 and history["failed"] == 1
    assert history["deliveries"] == [{"customer_id": 1, "status": "sent"}, {"customer_id": 2, "status": "failed"}]
    assert reopened.post("/api/mail/confirm", json=confirmation).status_code == 409
    assert len(smtp.messages) == 2


def test_reopened_history_marks_durable_interrupted_attempt_without_resending(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    db, samples = scenario
    smtp = LocalFakeSMTP(second_refused=False)
    monkeypatch.setattr(smtplib, "SMTP", lambda **_kwargs: smtp)
    browser = mail_client(db)
    preview = browser.post("/api/mail/preview", json={
        "sample_directory": str(samples), "subject": "Samples", "body": "Review", "customer_ids": [1, 2],
    }).json()
    with db.connect() as conn:
        conn.execute("UPDATE send_plans SET status='sending' WHERE id=?", (preview["plan_id"],))
        conn.execute("UPDATE email_deliveries SET status='sending' WHERE plan_id=? AND customer_id=1", (preview["plan_id"],))
        conn.commit()

    reopened = mail_client(db)
    history = reopened.get("/api/mail/history").json()["items"][0]
    assert history["status"] == "needs_review"
    assert history["uncertain"] == 1 and history["unattempted"] == 1
    assert smtp.messages == []


@pytest.mark.parametrize("failure", ["attachment", "acknowledgement"])
def test_changed_attachment_or_failed_acknowledgement_has_no_second_attempt(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    from trade_helper import email_delivery_state

    db, samples = scenario
    smtp = LocalFakeSMTP(second_refused=False)
    monkeypatch.setattr(smtplib, "SMTP", lambda **_kwargs: smtp)
    browser = mail_client(db)
    preview = browser.post("/api/mail/preview", json={
        "sample_directory": str(samples), "subject": "Samples", "body": "Review", "customer_ids": [1],
    }).json()
    if failure == "attachment":
        (samples / "样品.jpg").write_bytes(b"changed after preview")
    else:
        def failed_acknowledgement(*_arguments: Exception) -> None:
            raise OSError("simulated storage failure")

        monkeypatch.setattr(email_delivery_state, "append_event", failed_acknowledgement)
    confirmation = {"plan_id": preview["plan_id"], "confirmed": True}

    reply = browser.post("/api/mail/confirm", json=confirmation)
    history = browser.get("/api/mail/history").json()["items"][0]

    expected = {"attachment": (409, 0, 1, 0), "acknowledgement": (200, 1, 0, 1)}[failure]
    assert (reply.status_code, len(smtp.messages), history["unattempted"], history["uncertain"]) == expected
    assert browser.post("/api/mail/confirm", json=confirmation).status_code == 409
    assert len(smtp.messages) == expected[1]


def test_smtp_connection_failure_keeps_unattempted_recipients_distinct(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    db, samples = scenario

    def unavailable(**_settings: str | int | float) -> LocalFakeSMTP:
        raise smtplib.SMTPConnectError(421, "synthetic unavailable")

    monkeypatch.setattr(smtplib, "SMTP", unavailable)
    browser = mail_client(db)
    preview = browser.post("/api/mail/preview", json={
        "sample_directory": str(samples), "subject": "Samples", "body": "Review", "customer_ids": [1, 2],
    }).json()
    sent = browser.post("/api/mail/confirm", json={"plan_id": preview["plan_id"], "confirmed": True})
    assert sent.status_code == 409
    history = browser.get("/api/mail/history").json()["items"][0]
    assert (history["sent"], history["failed"], history["uncertain"], history["unattempted"]) == (0, 0, 0, 2)


def test_selected_lead_can_be_followed_up_and_sent_the_confirmed_revision(
    scenario: tuple[CustomerDatabase, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from trade_helper.lead_workflow import LeadWorkflow

    db, samples = scenario
    smtp = LocalFakeSMTP(second_refused=False)
    monkeypatch.setattr(smtplib, "SMTP", lambda **_kwargs: smtp)
    root = db.path.parent
    peer = Path(__file__).with_name("support") / "fake_codex_app_server.py"
    assistant = AssistantService(CodexLaunch(
        (sys.executable, str(peer), "protocol", str(root / "assistant-qa.jsonl")),
        AssistantPaths(root / "isolated-assistant"),
    ))
    browser = mail_client(db, assistant)
    with browser:
        assert browser.post("/api/assistant/connect").status_code == 409
        assert browser.get("/api/assistant/status").json()["state"] == "incompatible"
        assert browser.get("/api/customers").json()["total"] == 2
    verified = LeadWorkflow(db).today().isoformat()
    staged = browser.post("/api/leads", json={
        "research_request": {"product": "纺织品"},
        "candidates": [{
            "company": "测试面料采购商", "website": "https://textile.example.test",
            "contacts": [{
                "type": "email", "value": "orders@textile.example.test",
                "source_url": "https://textile.example.test/contact",
                "public_business_contact": True, "verification_status": "verified_official_domain",
                "last_verified_date": verified,
            }],
        }],
    })
    assert staged.status_code == 201
    batch = staged.json()
    selection = {"batch_id": batch["id"], "candidate_id": batch["candidates"][0]["candidate_id"]}
    review = browser.get("/api/leads/preview", params=selection).json()
    approved = browser.post("/api/leads/confirm", json={**selection, "revision": review["revision"], "reviewed": True})
    assert approved.status_code == 201
    customer_id = approved.json()["customer_id"]
    customer = browser.get(f"/api/customers/{customer_id}").json()
    followed = browser.post(f"/api/customers/{customer_id}/events", json={
        "expected_updated_at": customer["updated_at"], "content": "核对样品规格", "next_follow_up_at": verified,
    })
    assert followed.status_code == 200

    draft = {"sample_directory": str(samples), "subject": "Samples for {company}", "body": "Version one", "customer_ids": [customer_id]}
    initial = browser.post("/api/mail/preview", json=draft).json()
    final = browser.post("/api/mail/preview", json={**draft, "body": "Confirmed specs", "replaces": initial["plan_id"]}).json()
    assert not smtp.messages
    completed = browser.post("/api/mail/confirm", json={"plan_id": final["plan_id"], "confirmed": True})
    assert completed.status_code == 200
    assert len(smtp.messages) == 1
    assert smtp.messages[0]["To"].addresses[0].addr_spec == "orders@textile.example.test"
    assert smtp.messages[0].get_body().get_content().strip() == "Confirmed specs"
    current = db.get(customer_id)
    assert current["next_follow_up_at"] == verified
    assert "核对样品规格" in {event["content"] for event in current["events"]}
    assert "sample_email_sent" in {event["event_type"] for event in current["events"]}
    assert browser.get("/api/mail/history").json()["items"][0]["sent"] == 1
