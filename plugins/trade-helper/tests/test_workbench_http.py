"""HTTP trust boundaries hold even when another loopback site obtains a cookie."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.workbench_auth import ControlCommand, SessionRegistry, control_signature
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ControlAction, ServiceRecord


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppContext:
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "workspace"))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(tmp_path / "workspace/config/trade-helper.json"))
    record = ServiceRecord(instance_id="a" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19541, pid=123, started_at=datetime.now(timezone.utc), customer_db=tmp_path / "customers.sqlite")

    def refuse_unexpected_stop() -> None:
        pytest.fail("Untrusted browser request attempted to stop the service")

    return AppContext(record, SessionRegistry(record), refuse_unexpected_stop)


@pytest.fixture
def client(context: AppContext) -> Iterator[TestClient]:
    with TestClient(create_workbench_app(context), base_url=context.record.origin) as client:
        yield client


def control_headers(client: TestClient, context: AppContext, action: ControlAction) -> dict[str, str]:
    challenge = secrets.token_urlsafe(32)
    proof = client.get("/_identity", headers={"X-Trade-Challenge": challenge})
    server_nonce = proof.json()["server_nonce"]
    command = ControlCommand(action, challenge, server_nonce)
    return {"X-Trade-Control-Nonce": server_nonce, "X-Trade-Control-Proof": control_signature(context.record, command)}


def test_root_does_not_issue_a_session_and_api_requires_both_capabilities(client: TestClient, context: AppContext) -> None:
    root = client.get("/")
    assert "set-cookie" not in root.headers
    assert client.get("/api/status").status_code == 401
    bootstrap = context.sessions.issue_bootstrap()
    grant = context.sessions.consume_bootstrap(bootstrap.nonce.get_secret_value())
    client.cookies.set(context.sessions.cookie_name, grant.cookie.get_secret_value())

    cookie_only = client.get("/api/status")
    authenticated = client.get("/api/status", headers={"X-Trade-Session": grant.header.get_secret_value()})

    assert cookie_only.status_code == 401
    assert authenticated.status_code == 200
    assert authenticated.json()["status"] == "ready"
    assert authenticated.headers["cache-control"] == "no-store"


def test_cross_site_and_rebound_host_are_rejected_even_with_session(client: TestClient, context: AppContext) -> None:
    grant = context.sessions.consume_bootstrap(context.sessions.issue_bootstrap().nonce.get_secret_value())
    client.cookies.set(context.sessions.cookie_name, grant.cookie.get_secret_value())
    headers = {"X-Trade-Session": grant.header.get_secret_value()}

    cross_site = client.get("/api/status", headers={**headers, "Origin": "https://outside.example"})
    rebound = client.get("/api/status", headers={**headers, "Host": "127.0.0.1.outside.example"})
    unbound_write = client.post("/api/status", headers=headers, json={})

    assert cross_site.status_code == 403
    assert rebound.status_code == 400
    assert unbound_write.status_code == 403


def test_private_form_nonce_is_single_use_and_cookie_is_httponly(client: TestClient, context: AppContext) -> None:
    prepared = client.post("/_control/open", headers=control_headers(client, context, ControlAction.OPEN))
    assert prepared.status_code == 200
    nonce = prepared.json()["nonce"]

    opened = client.post("/_session", data={"nonce": nonce}, headers={"Origin": "null"})
    replay = client.post("/_session", data={"nonce": nonce}, headers={"Origin": "null"})

    assert opened.status_code == 200
    assert "httponly" in opened.headers["set-cookie"].lower()
    assert "samesite=strict" in opened.headers["set-cookie"].lower()
    assert "nonce-" in opened.headers["content-security-policy"]
    assert replay.status_code == 401
    assert "set-cookie" not in replay.headers


def test_browser_origin_cannot_use_owner_control_route(client: TestClient, context: AppContext) -> None:
    response = client.post("/_control/stop", headers={**control_headers(client, context, ControlAction.STOP), "Origin": context.record.origin})

    assert response.status_code == 403


def test_expired_handoff_nonce_is_rejected(client: TestClient, context: AppContext, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.workbench_auth as auth

    grant = context.sessions.issue_bootstrap()
    now = auth.time.monotonic()
    monkeypatch.setattr(auth.time, "monotonic", lambda: now + 91)

    response = client.post("/_session", data={"nonce": grant.nonce.get_secret_value()}, headers={"Origin": "null"})

    assert response.status_code == 401


def test_control_proof_cannot_be_replayed_after_a_public_rechallenge(client: TestClient, context: AppContext) -> None:
    challenge = secrets.token_urlsafe(32)
    first = client.get("/_identity", headers={"X-Trade-Challenge": challenge}).json()
    command = ControlCommand(ControlAction.OPEN, challenge, first["server_nonce"])
    headers = {"X-Trade-Control-Nonce": command.server_nonce, "X-Trade-Control-Proof": control_signature(context.record, command)}
    accepted = client.post("/_control/open", headers=headers)
    assert accepted.status_code == 200
    client.get("/_identity", headers={"X-Trade-Challenge": challenge})

    replay = client.post("/_control/open", headers=headers)

    assert replay.status_code == 403


def test_prebuilt_shell_serves_its_assets_without_exposing_source_or_private_state(client: TestClient) -> None:
    from html.parser import HTMLParser

    class AssetReferences(HTMLParser):
        """Mutable parser accumulator for the shipped entry's external assets."""
        def __init__(self) -> None:
            super().__init__()
            self.urls: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attributes = dict(attrs)
            if tag in {"script", "link"}:
                value = attributes.get("src") or attributes.get("href")
                if value:
                    self.urls.append(value)

    document = client.get("/")
    references = AssetReferences()
    references.feed(document.text)

    assert document.status_code == 200
    assert document.headers["content-type"].startswith("text/html")
    assert references.urls
    for url in references.urls:
        assert url.startswith("/assets/")
        asset = client.get(url)
        assert asset.status_code == 200
        assert asset.content
        assert "set-cookie" not in asset.headers
    assert client.get("/assets/%2e%2e/workbench_auth.py").status_code == 404
    assert client.get("/server.json").status_code == 404
    assert client.get("/api/customers").status_code == 401

def test_unexpected_dependency_error_is_redacted_in_response_and_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import trade_helper.workbench_http as http_app

    sensitive_text = "synthetic user note with token and private path"

    def unexpected(_settings):
        raise RuntimeError(sensitive_text)

    monkeypatch.setattr(http_app, "preferences", unexpected)
    result = client.get("/")
    assert result.status_code == 500
    assert result.json()["error"]["code"] == "WORKBENCH_REQUEST_FAILED"
    assert result.headers["cache-control"] == "no-store"
    assert sensitive_text not in result.text and sensitive_text not in caplog.text
    assert "WORKBENCH_REQUEST_FAILED" in caplog.text
