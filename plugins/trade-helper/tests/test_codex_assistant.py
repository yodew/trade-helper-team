"""Owned subprocess behavior at the authenticated HTTP boundary, with isolated data."""
from __future__ import annotations

import json
import secrets
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.database import CustomerDatabase
from trade_helper.codex_launch import AssistantPaths, CodexLaunch
from trade_helper.codex_models import AssistantView
from trade_helper.codex_service import AssistantService
from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord


@dataclass(frozen=True, slots=True)
class Harness:
    root: Path
    launch: CodexLaunch
    audit: Path
    record: ServiceRecord

    def client(self) -> TestClient:
        sessions = SessionRegistry(self.record)
        grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
        browser = TestClient(create_workbench_app(AppContext(self.record, sessions, lambda: None, assistant=AssistantService(self.launch))), base_url=self.record.origin)
        browser.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
        browser.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": self.record.origin})
        return browser


@pytest.fixture
def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Harness:
    root = tmp_path / "助手 独立资料"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(root))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(root / "config/trade-helper.json"))
    peer = Path(__file__).with_name("support") / "fake_codex_app_server.py"
    mode = str(getattr(request, "param", "normal"))
    launch = CodexLaunch((sys.executable, str(peer), mode, str(tmp_path / "requests.jsonl")), AssistantPaths(root / "assistant-test"))
    if mode == "missing":
        launch = CodexLaunch((str(tmp_path / "missing-codex"),), launch.paths)
    record = ServiceRecord(instance_id="e" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19547, pid=123, started_at=datetime.now(timezone.utc), customer_db=root / "data/customers.sqlite")
    return Harness(root, launch, tmp_path / "requests.jsonl", record)


def wait_state(client: TestClient, expected: set[str], text: str | None = None) -> AssistantView:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = client.get("/api/assistant/events")
        value = AssistantView.model_validate_json(response.text)
        if value.state.value in expected and (text is None or any(item.text == text for item in value.messages)):
            return value
        time.sleep(0.01)
    pytest.fail("Assistant did not reach the expected state")


@pytest.mark.parametrize("harness", ["normal", "final_only"], indirect=True)
def test_lazy_assistant_streams_only_owned_text_and_resumes_its_mapping(harness: Harness) -> None:
    with harness.client() as client:
        assert client.get("/api/assistant/status").json()["state"] == "disconnected"
        assert not harness.root.exists()
        assert client.post("/api/assistant/connect").json()["state"] == "ready"
        assert client.post("/api/assistant/turn", json={"text": "合成测试问题"}).status_code == 200
        view = wait_state(client, {"ready"})
        assert [item.text for item in view.messages] == ["合成测试问题", "第一段。第二段。"]
        assert "synthetic-account-secret" not in view.model_dump_json()
        assert "foreign-private-text" not in view.model_dump_json()
    mapping = harness.launch.paths.root / "session.json"
    before = mapping.read_bytes()
    with harness.client() as reconnected:
        assert reconnected.post("/api/assistant/connect").status_code == 200
        assert reconnected.post("/api/assistant/turn", json={"text": "继续本机测试"}).status_code == 200
        wait_state(reconnected, {"ready"})
    requests = [json.loads(line) for line in harness.audit.read_text().splitlines()]
    assert sum(packet.get("method") == "thread/start" for packet in requests) == 1
    assert sum(packet.get("method") == "thread/resume" for packet in requests) == 1
    assert mapping.read_bytes() == before
    assert not harness.record.customer_db.exists()


@pytest.mark.parametrize("harness", ["normal", "final_only"], indirect=True)
def test_reused_item_ids_keep_separate_replies_across_turns(harness: Harness) -> None:
    with harness.client() as client:
        client.post("/api/assistant/connect")
        client.post("/api/assistant/turn", json={"text": "第一个问题"})
        wait_state(client, {"ready"})
        client.post("/api/assistant/turn", json={"text": "第二个问题"})
        view = wait_state(client, {"ready"})
        assert [(item.role, item.text) for item in view.messages] == [
            ("user", "第一个问题"), ("assistant", "第一段。第二段。"),
            ("user", "第二个问题"), ("assistant", "第一段。第二段。"),
        ]


@pytest.mark.parametrize("harness", ["approval", "permissions", "file"], indirect=True)
def test_approvals_allow_only_scoped_rejection_and_reject_replay(harness: Harness) -> None:
    with harness.client() as client:
        client.post("/api/assistant/connect")
        client.post("/api/assistant/turn", json={"text": "测试审批拒绝"})
        pending = wait_state(client, {"approval"})
        assert len(pending.approvals) == 1
        assert "synthetic-approval-secret" not in pending.model_dump_json()
        identity = pending.approvals[0].id
        assert client.post("/api/assistant/approval", json={"id": identity, "decision": "accept"}).status_code == 422
        assert client.post("/api/assistant/approval", json={"id": identity, "decision": "reject"}).status_code == 200
        completed = wait_state(client, {"ready"})
        assert completed.messages[-1].text == "审批拒绝后继续。"
        assert client.post("/api/assistant/approval", json={"id": identity, "decision": "reject"}).status_code == 409
    responses = [json.loads(line) for line in harness.audit.read_text().splitlines() if json.loads(line).get("id") == "approval-1"]
    assert len(responses) == 1
    assert responses[0]["result"] in ({"decision": "decline"}, {"permissions": {}, "scope": "turn"})


@pytest.mark.parametrize("harness", ["running"], indirect=True)
def test_cancel_waits_for_protocol_completion_and_keeps_text(harness: Harness) -> None:
    with harness.client() as client:
        client.post("/api/assistant/connect")
        client.post("/api/assistant/turn", json={"text": "取消测试"})
        active = wait_state(client, {"running"}, "第一段。")
        assert active.messages[-1].text == "第一段。"
        assert client.post("/api/assistant/cancel").status_code == 200
        completed = wait_state(client, {"ready"})
        assert completed.messages[-1].text == "第一段。"
        assert client.post("/api/assistant/cancel").status_code == 409


@pytest.mark.parametrize("harness", ["early"], indirect=True)
def test_completion_before_turn_ack_does_not_restore_running_state(harness: Harness) -> None:
    with harness.client() as client:
        client.post("/api/assistant/connect")
        result = client.post("/api/assistant/turn", json={"text": "乱序测试"})
        assert result.status_code == 200
        completed = wait_state(client, {"ready"})
        assert completed.messages[-1].text == "早到的回复。"


@pytest.mark.parametrize("harness", ["version", "login", "protocol", "oversized", "profile", "missing", "timeout"], indirect=True)
def test_unavailable_capabilities_do_not_create_or_change_customer_data(harness: Harness) -> None:
    database = CustomerDatabase(harness.record.customer_db)
    database.upsert({"name": "历史测试客户", "notes": "保留原值"})
    original = harness.record.customer_db.read_bytes()
    with harness.client() as client:
        result = client.post("/api/assistant/connect")
        if result.status_code == 200 and result.json()["state"] == "ready":
            result = client.post("/api/assistant/turn", json={"text": "权限检查"})
        assert result.status_code == 409 or result.json()["state"] == "needs_login"
        assert "synthetic-private-raw-protocol" not in result.text
        assert client.get("/api/settings").status_code == 200
        assert client.get("/api/preferences").status_code == 200
        assert client.get("/api/customers").json()["customers"][0]["notes"] == "保留原值"
    assert harness.record.customer_db.read_bytes() == original


@pytest.mark.parametrize("harness", ["disconnect"], indirect=True)
def test_disconnect_retains_partial_text_and_reconnect_never_resends(harness: Harness) -> None:
    with harness.client() as client:
        client.post("/api/assistant/connect")
        client.post("/api/assistant/turn", json={"text": "只发送一次"})
        stopped = wait_state(client, {"error"})
        assert any(item.text == "第一段。" for item in stopped.messages)
        assert any("结果待核实" in item.text for item in stopped.messages)
        assert client.post("/api/assistant/connect").json()["state"] == "ready"
    requests = [json.loads(line) for line in harness.audit.read_text().splitlines()]
    assert sum(packet.get("method") == "turn/start" for packet in requests) == 1


@pytest.mark.parametrize("contents", [b'{"version":2,"local_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","thread_id":"owned-thread"}', b'broken JSON'])
def test_future_or_invalid_mapping_is_not_replaced(harness: Harness, contents: bytes) -> None:
    harness.launch.paths.prepare()
    mapping = harness.launch.paths.root / "session.json"
    mapping.write_bytes(contents)
    with harness.client() as client:
        client.post("/api/assistant/connect")
        result = client.post("/api/assistant/turn", json={"text": "不覆盖历史会话"})
        assert result.status_code == 409
        assert result.json()["error"]["code"] == "CODEX_SESSION_INVALID"
    assert mapping.read_bytes() == contents


@pytest.mark.parametrize("harness", ["mismatch"], indirect=True)
def test_resume_cannot_substitute_another_codex_thread(harness: Harness) -> None:
    harness.launch.paths.prepare()
    mapping = harness.launch.paths.root / "session.json"
    original = b'{"version":1,"local_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","thread_id":"owned-thread"}'
    mapping.write_bytes(original)
    with harness.client() as client:
        client.post("/api/assistant/connect")
        result = client.post("/api/assistant/turn", json={"text": "只继续自己的对话"})
        assert result.status_code == 409
        assert result.json()["error"]["code"] == "CODEX_SESSION_INVALID"
    assert mapping.read_bytes() == original
    assert not any(json.loads(line).get("method") == "turn/start" for line in harness.audit.read_text().splitlines())


def test_child_uses_private_codex_home_and_cannot_inherit_smtp_credentials(harness: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    unrelated = tmp_path / "其他 Codex 资料"
    unrelated.mkdir()
    auth = unrelated / "auth.json"
    original = b'{"credential":"synthetic-unrelated-credential"}'
    auth.write_bytes(original)
    monkeypatch.setenv("CODEX_HOME", str(unrelated))
    monkeypatch.setenv("HOME", str(unrelated))
    monkeypatch.setenv("SMTP_PASSWORD", "synthetic-smtp-secret")
    with harness.client() as client:
        assert client.post("/api/assistant/connect").json()["state"] == "ready"
    assert (harness.launch.paths.codex_home / "fake-process-started").is_file()
    assert not (unrelated / "fake-process-started").exists()
    assert not harness.audit.with_suffix(".environment-leak").exists()
    assert auth.read_bytes() == original


def test_assistant_api_requires_the_existing_workbench_session(harness: Harness) -> None:
    with harness.client() as client:
        client.headers.pop("X-Trade-Session")
        assert client.get("/api/assistant/events").status_code == 401
        assert client.post("/api/assistant/connect", headers={"Origin": "http://foreign.example.test"}).status_code == 403
    assert not harness.root.exists()
