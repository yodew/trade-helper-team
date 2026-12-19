"""Account API integration against an explicitly provisioned test database."""

import json
import os
import sqlite3
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from trade_helper_team.admin_setup import digest
from trade_helper_team.assistant_attachments import (
    AttachmentInputError,
    MailAttachment,
    attachment_inputs,
)
from trade_helper_team.assistant_models import DraftPreview, ProgressEvent
from trade_helper_team.assistant_worker import (
    Work,
    fail,
    record_progress,
    save_result,
)
from trade_helper_team.capacity import sample
from trade_helper_team.codex_rpc import ModelCatalog, ModelOption, RunResult
from trade_helper_team.database import database
from trade_helper_team.inbox_reader import parse_message
from trade_helper_team.inbox_sync import IncomingMailbox, record
from trade_helper_team.legacy_import import Mapping, execute
from trade_helper_team.mail_crypto import open_password
from trade_helper_team.mail_worker import Result, build_message, claim, finish_delivery
from trade_helper_team.main import app
from trade_helper_team.operations import heartbeat
from trade_helper_team.queue_control import apply

pytestmark = pytest.mark.skipif(
    os.environ.get("TRADE_HELPER_RUN_DATABASE_TESTS") != "1",
    reason="Requires a fresh, migrated PostgreSQL test database",
)


def test_initialization_and_employee_session_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRADE_HELPER_RESOURCE_DIR", str(tmp_path))
    owner = {"login_name": "owner", "password": "test-password-123"}
    setup = owner | {"display_name": "管理员", "token": "test-token"}
    setup_path = "/api/v1/setup/admin"
    login = "/api/v1/auth/login"
    me = "/api/v1/auth/me"
    employees = "/api/v1/employees"

    with database().begin() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 0
        )
        connection.execute(
            text(
                "UPDATE admin_setup SET token_hash=:token, expires_at=:expiry WHERE id=1"
            ),
            {
                "token": digest(setup["token"]),
                "expiry": datetime.now(UTC) - timedelta(minutes=1),
            },
        )

    with (
        TestClient(app, base_url="https://testserver") as admin,
        TestClient(app, base_url="https://testserver") as employee,
    ):
        assert admin.post(setup_path, json=setup).status_code == 403
        with database().begin() as connection:
            connection.execute(
                text(
                    "UPDATE admin_setup SET expires_at=now()+interval '1 minute' WHERE id=1"
                )
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [
                pool.submit(client.post, setup_path, json=setup)
                for client in (admin, employee)
            ]
            assert sorted(request.result().status_code for request in requests) == [
                201,
                403,
            ]
        assert admin.post(setup_path, json=setup).status_code == 403

        invalid = admin.post(login, json=owner | {"password": "hidden"})
        assert invalid.status_code == 422
        assert "hidden" not in invalid.text
        assert admin.post(login, json=owner).status_code == 200
        headers = {"X-CSRF-Token": admin.cookies["__Host-team-csrf"]}
        worker = owner | {"login_name": "worker"}
        fields = worker | {"display_name": "员工"}

        assert admin.post(employees, json=fields).status_code == 403
        created = admin.post(employees, json=fields, headers=headers)
        assert created.status_code == 201
        assert admin.post(employees, json=fields, headers=headers).status_code == 409
        assert employee.post(login, json=worker).status_code == 200
        assert employee.get(employees).status_code == 403
        assert employee.get(me).status_code == 200

        path = f"{employees}/{created.json()['id']}/status"
        assert (
            admin.patch(path, json={"is_active": False}, headers=headers).status_code
            == 200
        )
        assert employee.get(me).status_code == 401
        assert employee.post(login, json=worker).status_code == 401
        assert (
            admin.patch(path, json={"is_active": True}, headers=headers).status_code
            == 200
        )
        assert employee.get(me).status_code == 401
        assert employee.post(login, json=worker).status_code == 200
        logout_headers = {"X-CSRF-Token": employee.cookies["__Host-team-csrf"]}
        assert (
            employee.post("/api/v1/auth/logout", headers=logout_headers).status_code
            == 204
        )
        assert employee.get(me).status_code == 401

        assert employee.post(login, json=worker).status_code == 200
        issue_path = f"{employees}/{created.json()['id']}/password-reset"
        reset_path = "/api/v1/auth/password-reset"
        assert (
            employee.post(
                issue_path,
                headers={"X-CSRF-Token": employee.cookies["__Host-team-csrf"]},
            ).status_code
            == 403
        )
        old = admin.post(issue_path, headers=headers)
        assert old.status_code == 201
        new = admin.post(issue_path, headers=headers)
        assert new.status_code == 201
        assert new.headers["Cache-Control"] == "no-store"
        password = "new-test-password-123"
        assert (
            employee.post(
                reset_path, json={"token": old.json()["token"], "password": password}
            ).status_code
            == 403
        )
        reset = {"token": new.json()["token"], "password": password}
        assert employee.post(reset_path, json=reset).status_code == 204
        assert employee.post(reset_path, json=reset).status_code == 403
        assert employee.get(me).status_code == 401
        assert employee.post(login, json=worker).status_code == 401
        assert (
            employee.post(login, json=worker | {"password": password}).status_code
            == 200
        )

        second = owner | {"login_name": "worker-two", "display_name": "第二位员工"}
        assert admin.post(employees, json=second, headers=headers).status_code == 201
        with TestClient(app, base_url="https://testserver") as colleague:
            assert (
                colleague.post(
                    login,
                    json={
                        "login_name": second["login_name"],
                        "password": second["password"],
                    },
                ).status_code
                == 200
            )
            verify_resource_access(admin, employee, colleague, tmp_path)
            mail_key = tmp_path / "mail-key"
            mail_key.write_bytes(b64encode(bytes(range(32))))
            monkeypatch.setenv("TRADE_HELPER_MAIL_KEY_FILE", str(mail_key))
            verify_lead_retry(admin, colleague)
            verify_lead_review(admin, employee, colleague)
            verify_mail_queue(admin, employee, colleague, worker | {"password": password})
            assert admin.get("/api/v1/health/ready?workers=true").status_code == 503
            with database().begin() as connection:
                for name in ("smtp", "imap", "assistant"):
                    heartbeat(connection, name)
                sample(connection)
            assert admin.get("/api/v1/health/ready?workers=true").status_code == 200
            assert admin.get("/api/v1/health/ready?workers=true&since=4102444800").status_code == 503
            stats = admin.get("/api/v1/system").json()
            assert stats["volume_online"] and stats["host_booted_at"]
            assert stats["last_ai_check_status"] == "succeeded"
            assert stats["history"][0]["temporary_bytes"] == 0
            from trade_helper_team.lan_access import LanStatus

            endpoint = "/api/v1/system/refresh-access"
            target = {"current_ip": "10.2.0.1", "bound_ip": "10.1.0.1"}
            assert admin.post(endpoint, json=target).status_code == 403
            assert colleague.post(endpoint, json=target, headers={
                "X-CSRF-Token": colleague.cookies["__Host-team-csrf"]
            }).status_code == 403
            assert admin.post(endpoint, json={**target, "host":"bogus"}, headers=headers).status_code == 422
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr("trade_helper_team.operations.refresh_access",
                              lambda fields: LanStatus(bound_ip=fields.current_ip))
                assert admin.post(endpoint, json=target, headers=headers).json()["bound_ip"] == target["current_ip"]
            verify_legacy_import(tmp_path)


def verify_resource_access(
    admin: TestClient,
    owner: TestClient,
    colleague: TestClient,
    storage: Path,
) -> None:
    png = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aEeoAAAAASUVORK5CYII="
    )
    endpoint = "/api/v1/resources"
    owner_csrf = {"X-CSRF-Token": owner.cookies["__Host-team-csrf"]}
    admin_csrf = {"X-CSRF-Token": admin.cookies["__Host-team-csrf"]}
    colleague_csrf = {"X-CSRF-Token": colleague.cookies["__Host-team-csrf"]}
    assert (
        owner.post(
            endpoint,
            params={"visibility": "public", "name": "公共.png"},
            content=png,
            headers=owner_csrf,
        ).status_code
        == 403
    )
    assert (
        owner.post(
            endpoint,
            params={"visibility": "private", "name": "fake.png"},
            content=b"html",
            headers=owner_csrf,
        ).status_code
        == 415
    )
    assert list(storage.iterdir()) == []
    oversize = png + bytes(20 * 1024 * 1024)
    assert (
        owner.post(
            endpoint,
            params={"visibility": "private", "name": "huge.png"},
            content=oversize,
            headers=owner_csrf,
        ).status_code
        == 413
    )
    assert list(storage.iterdir()) == []

    private = owner.post(
        endpoint,
        params={"visibility": "private", "name": "私人.png"},
        content=png,
        headers=owner_csrf,
    )
    assert private.status_code == 201
    assert owner.patch(f"{endpoint}/{private.json()['id']}", headers=owner_csrf, json={
        "name": "私人.png", "description": "样品内部规格",
    }).json()["description"] == "样品内部规格"
    private_url = f"{endpoint}/{private.json()['id']}/file"
    assert owner.get(private_url).content == png
    assert colleague.get(private_url).status_code == 404
    assert admin.get(private_url).status_code == 404
    assert colleague.get(endpoint, params={"visibility": "private"}).json() == []
    assert (
        colleague.delete(
            private_url.removesuffix("/file"), headers=colleague_csrf
        ).status_code
        == 404
    )

    public = admin.post(
        endpoint,
        params={"visibility": "public", "name": "公共.png"},
        content=png,
        headers=admin_csrf,
    )
    assert public.status_code == 201
    public_id = public.json()["id"]
    private_id = private.json()["id"]
    category_api = f"{endpoint}/categories"
    assert owner.get(category_api, params={"visibility": "private"}).json() == [{"name": "", "count": 1}]
    assert colleague.get(category_api, params={"visibility": "private"}).json() == []
    assert colleague.get(f"{endpoint}/metadata", params=[("ids", private_id), ("ids", public_id)]).json() == [public.json()]
    mixed_batch = {"ids": [private_id, public_id], "visibility": "private", "category": "样品"}
    assert owner.patch(category_api, json=mixed_batch, headers=owner_csrf).status_code == 404
    assert owner.get(category_api, params={"visibility": "private"}).json() == [{"name": "", "count": 1}]
    assert owner.patch(category_api, json={"ids": [public_id], "visibility": "public", "category": "样品"},
                       headers=owner_csrf).status_code == 403
    assert owner.patch(category_api, json=mixed_batch | {"ids": [private_id]}, headers=owner_csrf).status_code == 204
    assert owner.get(category_api, params={"visibility": "private"}).json() == [{"name": "样品", "count": 1}]
    assert owner.get(endpoint, params={"visibility": "private", "category": "样品", "search": "私人"}).json()[0]["id"] == private_id
    assert owner.get(endpoint, params={"visibility": "private", "category": ""}).json() == []
    assert owner.get(f"{endpoint}/{public_id}/file").content == png
    assert colleague.get(f"{endpoint}/{public_id}/file").content == png
    assert (
        owner.delete(f"{endpoint}/{public_id}", headers=owner_csrf).status_code == 404
    )
    assert (
        admin.patch(
            f"{endpoint}/{public_id}",
            json={"name": "样品.png", "category": "目录"},
            headers=admin_csrf,
        ).status_code
        == 200
    )
    assert (
        colleague.get(
            endpoint, params={"visibility": "public", "search": "样品"}
        ).json()[0]["id"]
        == public_id
    )
    replacement = admin.post(
        endpoint,
        params={"visibility": "public", "name": "新样品.png", "replaces": public_id},
        content=png,
        headers=admin_csrf,
    )
    assert replacement.status_code == 201
    new_id = replacement.json()["id"]
    assert colleague.get(f"{endpoint}/{public_id}/file").status_code == 404
    assert colleague.get(f"{endpoint}/{new_id}/file").content == png
    assert admin.delete(f"{endpoint}/{new_id}", headers=admin_csrf).status_code == 204
    assert colleague.get(f"{endpoint}/{new_id}/file").status_code == 404
    with database().connect() as connection:
        actions = (
            connection.execute(text("SELECT action FROM resource_audit ORDER BY id"))
            .scalars()
            .all()
        )
        assert actions == ["upload", "edit", "replace", "upload", "archive"]


def verify_mail_queue(
    admin: TestClient, employee: TestClient, colleague: TestClient, employee_login: dict[str,str]
) -> None:
    employee_csrf = {"X-CSRF-Token": employee.cookies["__Host-team-csrf"]}
    admin_csrf = {"X-CSRF-Token": admin.cookies["__Host-team-csrf"]}
    settings = {
        "address": "sender@example.com",
        "display_name": "Samples",
        "username": "sender",
        "password": "test-only-smtp-password",
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "imap_host": "imap.example.com",
        "signature": "Regards,\nSamples Team",
    }
    configured = employee.put(
        "/api/v1/mail/mailbox", json=settings, headers=employee_csrf
    )
    assert configured.status_code == 200
    assert configured.json() == {
        key: value for key, value in settings.items() if key != "password"
    }
    assert colleague.get("/api/v1/mail/mailbox").json() is None
    probe_url = "/api/v1/assistant/connection-check"
    assert employee.get(probe_url).status_code == 403
    assert employee.post(probe_url, headers=employee_csrf).status_code == 403
    assert admin.get(probe_url).json() is None
    settings_url = "/api/v1/assistant/connection"
    change_url = settings_url + "/model"
    choice = {"model": "qa-model", "effort": "high"}
    assert employee.get(settings_url).status_code == 403
    assert employee.put(change_url, json=choice, headers=employee_csrf).status_code == 403
    assert admin.put(change_url, json=choice).status_code == 403
    with pytest.MonkeyPatch.context() as patch:
        catalog = ModelCatalog(
            default="qa-default",
            models=[
                ModelOption(id="qa-model", label="Test", images=True, efforts=("low", "high")),
                ModelOption(id="qa-default", label="Default", images=True, efforts=("low",)),
                ModelOption(id="deployment", label="Deployed", images=True, efforts=("medium",)),
            ],
        )
        patch.delenv("TRADE_HELPER_CODEX_MODEL", raising=False)
        patch.setattr("trade_helper_team.assistant.current_catalog", lambda: catalog)
        assert admin.get(settings_url).json()["model"] == "qa-default"
        assert admin.put(change_url, json={"model": None, "effort": "high"}, headers=admin_csrf).status_code == 422
        assert admin.put(change_url, json={"model": None, "effort": "low"}, headers=admin_csrf).status_code == 204
        assert admin.get(settings_url).json()["effort"] == "low"
        assert admin.put(change_url, json={"model": None}, headers=admin_csrf).status_code == 204
        patch.setenv("TRADE_HELPER_CODEX_MODEL", "deployment")
        assert admin.put(change_url, json={"model": None, "effort": "medium"}, headers=admin_csrf).status_code == 204
        assert admin.get(settings_url).json()["model"] == "deployment"
        assert admin.put(change_url, json={"model": "missing"}, headers=admin_csrf).status_code == 422
        assert admin.put(change_url, json=choice, headers=admin_csrf).status_code == 204
        assert admin.get(settings_url).json()["model"] == "qa-model"
        assert admin.put(change_url, json={**choice, "effort": "ultra"}, headers=admin_csrf).status_code == 422
        assert admin.get(settings_url).json()["effort"] == "high"
        patch.setattr("trade_helper_team.assistant.current_catalog", lambda: None)
        assert admin.put(change_url, json={"model": "other"}, headers=admin_csrf).status_code == 503
        assert admin.get(settings_url).json()["override"] == "qa-model"
        assert admin.put(change_url, json={"model": None, "effort": "low"}, headers=admin_csrf).status_code == 503
        probe = admin.post(probe_url, headers=admin_csrf)
        assert probe.json()["requested_effort"] == "high"
        assert admin.put(change_url, json={"model": None}, headers=admin_csrf).status_code == 204
        assert admin.get(settings_url).json()["model"] == "deployment"
    assert admin.get(settings_url).json()["effort"] is None
    assert probe.status_code == 202
    assert admin.post(probe_url, headers=admin_csrf).json()["id"] == probe.json()["id"]
    with database().begin() as connection:
        work = Work.model_validate(
            connection.execute(
                text(
                    "UPDATE assistant_jobs SET status='running' WHERE id=:id RETURNING id,account_id,kind,payload,requested_model,requested_effort"
                ),
                {"id": probe.json()["id"]},
            )
            .mappings()
            .one()
        )
    assert work.payload == {}
    assert work.requested_model == "qa-model"
    assert work.requested_effort == "high"
    save_result(work, RunResult('{"status":"ok"}', "test-thread", "test-turn", False, "qa-served"))
    assert admin.get(probe_url).json()["actual_model"] == "qa-served"
    assert admin.get(probe_url).json()["requested_effort"] == "high"
    assert admin.get(probe_url).json()["status"] == "succeeded"
    assert employee.get(f"/api/v1/assistant/jobs/{work.id}").status_code == 404
    with database().connect() as connection:
        mailbox = IncomingMailbox.model_validate(
            connection.execute(
                text(
                    "SELECT account_id,address,imap_host,username,encrypted_password,version FROM mailboxes"
                )
            )
            .mappings()
            .one()
        )
    raw = (
        b"From: Buyer <buyer@example.com>\r\nSubject: Sample request\r\n"
        b"Message-ID: <sample@example.com>\r\nContent-Type: text/plain\r\n\r\nPlease send samples."
    )
    record(mailbox, 100, 1, parse_message(raw))
    record(mailbox, 100, 1, parse_message(raw))
    received = employee.get("/api/v1/mail/inbox").json()
    assert len(received) == 1
    assert colleague.get(f"/api/v1/mail/inbox/{received[0]['id']}").status_code == 404
    verify_inbox_preview(admin,employee,colleague,mailbox,employee_csrf,received[0]["id"])
    created = employee.post(
        "/api/v1/customers",
        headers=employee_csrf,
        json={
            "company": "Sample Buyer",
            "market": "US",
            "contacts": [{"name": "Buyer", "email": "buyer@example.com"}],
            "tags": [" ＶＩＰ ", "vip", "样品待寄"],
        },
    )
    assert created.status_code == 201
    assert set(created.json()["tags"]) == {"VIP", "样品待寄"}
    customers_url = "/api/v1/customers"
    assert employee.get(customers_url, params={"tag": "vip"}).json()[0]["id"] == created.json()["id"]
    assert employee.get(customers_url, params={"search": "样品"}).json()[0]["id"] == created.json()["id"]
    assert employee.get(f"{customers_url}/tags", params={"search": "vi"}).json() == ["VIP"]
    assert colleague.get(f"{customers_url}/tags", params={"search": "vi"}).json() == []
    assert colleague.get(customers_url, params={"tag": "VIP"}).json() == []
    assert employee.get(f"/api/v1/mail/inbox/{received[0]['id']}").json()[
        "customers"
    ] == [created.json()["id"]]
    payload = {
        "recipients": [
            {"customer_id": created.json()["id"], "email": "buyer@example.com"}
        ],
        "subject": "Samples for {{company}}",
        "body": "Hello {{contact}}",
    }
    source = employee.post(
        "/api/v1/resources",
        params={"visibility": "private", "name": "sample.png"},
        headers=employee_csrf | {"X-Resource-Description": b64encode("型号 CT-08".encode()).decode()},
        content=(
            b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aEeoAAAAASUVORK5CYII=")
        ),
    )
    assert source.status_code == 201
    file_id = source.json()["id"]
    resource_url = f"/api/v1/resources/{file_id}/preview"
    assert colleague.get(resource_url + "?thumbnail=true").status_code == 404
    assert admin.get(resource_url).status_code == 404
    thumb = employee.get(resource_url + "?thumbnail=true")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    assert "no-store" in thumb.headers["cache-control"]
    assert thumb.content.startswith(bytes.fromhex("ffd8"))
    assert employee.get(resource_url).json()["pages"] == 1
    draft = employee.post(
        "/api/v1/mail/drafts", headers=employee_csrf,
        json={"content": payload | {"attachments": [source.json()["id"]]}},
    ).json()
    request = employee.post(
        "/api/v1/assistant/drafts",
        headers=employee_csrf,
        json={"draft_id": draft["id"], "purpose": "sample"},
    )
    assert request.status_code == 202
    assert (
        colleague.get(f"/api/v1/assistant/jobs/{request.json()['id']}").status_code
        == 404
    )
    with database().begin() as connection:
        assistant_job = Work.model_validate(
            connection.execute(
                text(
                    "UPDATE assistant_jobs SET status='running' WHERE id=:id RETURNING id,account_id,kind,payload"
                ),
                {"id": request.json()["id"]},
            )
            .mappings()
            .one()
        )
    monitor = f"/api/v1/assistant/jobs/{assistant_job.id}"
    for other in (admin, colleague):
        for endpoint in ("/progress", "/events"):
            assert other.get(monitor + endpoint).status_code == 404
    event = ProgressEvent(kind="writing", at=datetime.now(UTC))
    partial = DraftPreview(subject="In progress", body="Only the owner can see this")
    record_progress(assistant_job.id, event, 44, partial)
    live = employee.get(monitor + "/progress").json()
    assert live["preview"] == partial.model_dump()
    assert live["started_at"] and live["ai_at"] and live["output_chars"] == 44
    assert "payload" not in live and "thread_id" not in live
    assert employee.get(f"/api/v1/mail/drafts/{draft['id']}").json()["version"] == draft["version"]
    save_result(
        assistant_job,
        RunResult(
            '{"subject":"Assistant subject","body":"Assistant body","attachment_note":"核对型号"}',
            "t",
            "turn",
            False,
        ),
    )
    record_progress(assistant_job.id, event, 50, partial)
    end = employee.get(monitor + "/events")
    assert end.headers["content-type"].startswith("text/event-stream")
    assert "no-store" in end.headers["cache-control"]
    done = json.loads(end.text.removeprefix("data: "))
    assert done["status"] == "succeeded" and done["preview"] is None and done["finished_at"]
    assert done["attachment_note"] == "核对型号"
    with database().connect() as connection:
        assert "preview" not in connection.execute(text(
            "SELECT activity FROM assistant_jobs WHERE id=:id"
        ), {"id": assistant_job.id}).scalar_one()
    snapshots = assistant_job.payload["attachments"]
    assert isinstance(snapshots, list) and len(snapshots) == 1
    selected_attachment = MailAttachment.model_validate(snapshots[0])
    assert selected_attachment.description == "型号 CT-08"
    parts = attachment_inputs(assistant_job.account_id, (selected_attachment,))
    assert json.loads(parts[0]["text"])["description"] == "型号 CT-08"
    assert parts[1]["url"].startswith("data:image/jpeg;base64,")
    with pytest.raises(AttachmentInputError, match="attachment_unavailable"):
        attachment_inputs(UUID(colleague.get("/api/v1/auth/me").json()["id"]), (selected_attachment,))
    assert employee.get(f"/api/v1/assistant/jobs/{assistant_job.id}").json()["attachment_note"] == "核对型号"
    assert "attachment_note" not in employee.get("/api/v1/mail/drafts").json()[0]["content"]
    assert (
        employee.get("/api/v1/mail/drafts").json()[0]["content"]["subject"]
        == "Assistant subject"
    )
    response = employee.post(
        "/api/v1/mail/previews", headers=employee_csrf, json=payload | {"attachments": [file_id]}
    )
    assert response.status_code == 201, response.text
    batch = response.json()
    delivery_id = batch["deliveries"][0]["id"]
    delivery_file = f"/api/v1/mail/deliveries/{delivery_id}/attachments/{file_id}/preview"
    assert employee.get(delivery_file + "?thumbnail=true").content == thumb.content
    assert employee.get(delivery_file).json()["pages"] == 1
    assert colleague.get(delivery_file + "?thumbnail=true").status_code == 404
    assert admin.get(delivery_file).status_code == 403
    assert employee.get(delivery_file.replace(file_id, delivery_id)).status_code == 404
    assert batch["deliveries"][0]["subject"] == "Samples for Sample Buyer"
    assert batch["deliveries"][0]["body"] == "Hello Buyer\n\nRegards,\nSamples Team"
    with database().begin() as connection:
        assert claim(connection) is None
    url = f"/api/v1/mail/previews/{batch['id']}/confirm"
    assert (
        employee.post(url, headers=employee_csrf).json()["deliveries"][0]["status"]
        == "queued"
    )
    assert (
        employee.post(url, headers=employee_csrf).json()["deliveries"][0]["status"]
        == "queued"
    )
    new_signature = {key: value for key, value in settings.items() if key not in ("signature", "password")}
    assert employee.put("/api/v1/mail/mailbox", headers=employee_csrf, json=new_signature | {"signature": "New signature"}).status_code == 200
    assert employee.put("/api/v1/mail/mailbox", headers=employee_csrf, json=new_signature).json()["signature"] == "New signature"
    assert colleague.get(f"/api/v1/mail/batches/{batch['id']}").status_code == 404
    assert employee.get("/api/v1/mail/batches").json()[0]["recipients"] == ["buyer@example.com"]
    with database().begin() as connection:
        job = claim(connection)
        assert job is not None
        assert (
            open_password(job.account_id, job.encrypted_password)
            == settings["password"]
        )
        message = build_message(job)
        assert message["To"] == "buyer@example.com"
        assert str(message["Message-ID"]).startswith(f"<{job.id}@")
        assert [part.get_filename() for part in message.iter_attachments()] == ["sample.png"]
        assert message.get_body().get_content().strip() == "Hello Buyer\n\nRegards,\nSamples Team"
    with database().begin() as connection:
        assert claim(connection) is None
        finish_delivery(connection, job.id, Result("sent"))
        finish_delivery(connection, job.id, Result("sent"))

    customer_path = f"/api/v1/customers/{created.json()['id']}"
    history = employee.get(f"{customer_path}/follow-ups").json()
    assert [item["body"] for item in history] == ["已发送邮件至 buyer@example.com"]
    assert history[0]["event_type"] == "email_sent"
    assert employee.post(f"{customer_path}/follow-ups", headers=employee_csrf, json={
        "body": "A manual entry cannot claim delivery", "event_type": "email_sent",
    }).status_code == 422
    assert employee.get(customer_path).json()["latest_follow_up"]["body"] == history[0]["body"]
    assert employee.get(customer_path).json()["next_follow_up"] is None
    now = datetime.now(UTC)
    bounds = {"start": (now - timedelta(days=1)).isoformat(), "end": (now + timedelta(days=1)).isoformat()}
    assert employee.get("/api/v1/customers/follow-up-activity", params=bounds).json()[0]["id"] == history[0]["id"]
    assert employee.get("/api/v1/customers/follow-up-activity", params=bounds | {"tag": "vip"}).json()[0]["id"] == history[0]["id"]
    assert employee.get("/api/v1/customers/follow-up-activity", params=bounds | {"tag": "missing"}).json() == []
    assert colleague.get("/api/v1/customers/follow-up-activity", params=bounds).json() == []

    update = {"company": "Sample Buyer", "market": "US", "version": 1,
              "contacts": [{"name": "Buyer", "email": "buyer@example.com"}]}
    preserved = employee.put(customer_path, headers=employee_csrf, json=update)
    assert preserved.status_code == 200
    assert set(preserved.json()["tags"]) == {"VIP", "样品待寄"}
    assert employee.put(customer_path, headers=employee_csrf, json=update | {"tags": []}).status_code == 409
    cleared = employee.put(customer_path, headers=employee_csrf, json=update | {
        "version": preserved.json()["version"], "tags": [],
    })
    assert cleared.status_code == 200
    assert cleared.json()["tags"] == []
    assert employee.get(customers_url, params={"tag": "VIP"}).json() == []

    record(mailbox, 100, 2, parse_message(b"From: buyer@example.com\r\nSubject: Follow-up\r\n\r\nReply here."))
    unthreaded = next(message for message in employee.get("/api/v1/mail/inbox").json() if message["subject"] == "Follow-up")
    reply = employee.post("/api/v1/mail/previews", headers=employee_csrf, json=payload | {"reply_to": unthreaded["id"]})
    assert reply.status_code == 201
    assert employee.post(f"/api/v1/mail/previews/{reply.json()['id']}/confirm", headers=employee_csrf).status_code == 200
    with database().begin() as connection:
        reply_job = claim(connection)
        assert reply_job is not None and reply_job.in_reply_to is None
        finish_delivery(connection, reply_job.id, Result("sent"))
    assert [item["event_type"] for item in employee.get(f"{customer_path}/follow-ups").json()] == [
        "email_reply_sent", "email_sent",
    ]

    response = employee.post(
        "/api/v1/mail/previews", headers=employee_csrf, json=payload
    )
    frozen_id = response.json()["id"]
    assert (
        employee.post(
            f"/api/v1/mail/previews/{frozen_id}/confirm", headers=employee_csrf
        ).status_code
        == 200
    )
    account_id = employee.get("/api/v1/auth/me").json()["id"]
    url = f"/api/v1/employees/{account_id}/status"
    assert (
        admin.patch(url, headers=admin_csrf, json={"is_active": False}).status_code
        == 200
    )
    assert (
        admin.patch(url, headers=admin_csrf, json={"is_active": True}).status_code
        == 200
    )
    with database().begin() as connection:
        assert claim(connection) is None
        state = connection.execute(
            text("SELECT status FROM mail_deliveries WHERE batch_id=:id"),
            {"id": frozen_id},
        ).scalar_one()
        assert state == "frozen"
    apply("after-restore")
    with database().begin() as connection:
        assert claim(connection) is None
        assert sorted(connection.execute(text("SELECT status FROM mail_deliveries")).scalars()) == [
            "sent", "sent", "uncertain",
        ]
    apply("resume")
    with database().begin() as connection:
        assert claim(connection) is None

    assert employee.post("/api/v1/auth/login", json=employee_login).status_code == 200
    employee_csrf = {"X-CSRF-Token": employee.cookies["__Host-team-csrf"]}
    limits_path = "/api/v1/mail/mailbox/limits"
    assert employee.put(limits_path, headers=employee_csrf, json={"daily_send_limit": 1}).status_code == 200
    assert employee.get(limits_path).json()["daily_send_limit"] == 1
    queued = employee.post("/api/v1/mail/previews", headers=employee_csrf, json=payload).json()
    assert employee.post(f"/api/v1/mail/previews/{queued['id']}/confirm", headers=employee_csrf).status_code == 200
    with database().begin() as connection:
        assert claim(connection) is None
    queued_path = f"/api/v1/mail/batches/{queued['id']}"
    assert employee.get(queued_path).json()["deliveries"][0]["reason"] == "daily_limit"

    preference_path = f"{customer_path}/contact-preferences"
    stop = {"email": "buyer@example.com", "stopped": True}
    assert colleague.put(preference_path, headers={"X-CSRF-Token": colleague.cookies["__Host-team-csrf"]}, json=stop).status_code == 404
    assert employee.put(preference_path, headers=employee_csrf, json=stop).status_code == 200
    with database().begin() as connection:
        assert claim(connection) is None
    assert employee.get(queued_path).json()["deliveries"][0]["reason"] == "contact_stopped"
    excluded = employee.post("/api/v1/mail/previews", headers=employee_csrf, json=payload).json()
    assert excluded["deliveries"][0]["status"] == "cancelled"
    assert employee.post(f"/api/v1/mail/previews/{excluded['id']}/confirm", headers=employee_csrf).status_code == 409
    assert admin.put(preference_path, headers=admin_csrf, json=stop | {"stopped": False}).status_code == 200

    assert employee.put(limits_path, headers=employee_csrf, json={"send_interval_seconds": 3600}).status_code == 200
    next_mail = employee.post("/api/v1/mail/previews", headers=employee_csrf, json=payload).json()
    assert employee.post(f"/api/v1/mail/previews/{next_mail['id']}/confirm", headers=employee_csrf).status_code == 200
    assert employee.get(f"/api/v1/mail/batches/{next_mail['id']}").json()["deliveries"][0]["reason"] == "send_interval"
    with database().begin() as connection:
        assert claim(connection) is None

    own_mail = employee.get(f"{customer_path}/mail").json()
    assert {item["direction"] for item in own_mail} == {"sent", "received"}
    assert colleague.get(f"{customer_path}/mail").status_code == 404
    before = employee.get(customer_path).json()
    reminder = employee.put(f"{customer_path}/reminder", headers=employee_csrf, json={
        "version": before["version"], "next_follow_up": (now + timedelta(days=1)).isoformat(),
    })
    assert reminder.status_code == 200 and reminder.json()["next_follow_up"]
    assert len(employee.get(f"{customer_path}/follow-ups").json()) == 2

    assert employee.post(f"/api/v1/mail/batches/{next_mail['id']}/cancel", headers=employee_csrf).status_code == 200
    assert employee.put(limits_path, headers=employee_csrf, json={}).status_code == 200
    other = employee.post(customers_url, headers=employee_csrf, json={
        "company": "Still Interested", "market": "US",
        "contacts": [{"name": "Buyer", "email": "other@example.com"}],
    }).json()
    mixed = employee.post("/api/v1/mail/previews", headers=employee_csrf, json=payload | {
        "recipients": payload["recipients"] + [{"customer_id": other["id"], "email": "other@example.com"}],
        "scheduled_at": (now + timedelta(days=1)).isoformat(),
    }).json()
    assert employee.post(f"/api/v1/mail/previews/{mixed['id']}/confirm", headers=employee_csrf).status_code == 200
    assert employee.put(preference_path, headers=employee_csrf, json=stop).status_code == 200
    with database().begin() as connection:
        connection.execute(text("UPDATE mail_batches SET scheduled_at=now() WHERE id=:id"), {"id": mixed["id"]})
        deliveries = [job for job in (claim(connection), claim(connection)) if job is not None]
        assert [job.recipient for job in deliveries] == ["other@example.com"]
        finish_delivery(connection, deliveries[0].id, Result("sent"))
    checked = employee.get(f"/api/v1/mail/batches/{mixed['id']}").json()["deliveries"]
    assert [(item["status"],item["reason"]) for item in checked] == [
        ("cancelled","contact_stopped"), ("sent",None),
    ]

    profile = employee.put("/api/v1/auth/me", headers=employee_csrf, json={"display_name": "Sample seller"})
    assert profile.json()["display_name"] == "Sample seller"
    assert employee.get("/api/v1/auth/me").json()["display_name"] == "Sample seller"
    record(mailbox, 100, 3, parse_message(
        b"From: New Buyer <new-buyer@example.com>\r\nSubject: From another address\r\n\r\nHello"
    ))
    new_message = next(item for item in employee.get("/api/v1/mail/inbox").json() if item["sender"] == "new-buyer@example.com")
    link_path = f"/api/v1/mail/inbox/{new_message['id']}/customer"
    other_csrf = {"X-CSRF-Token": colleague.cookies["__Host-team-csrf"]}
    assert colleague.put(link_path, headers=other_csrf, json={"customer_id": other["id"]}).status_code == 404
    for _ in range(2):
        linked = employee.put(link_path, headers=employee_csrf, json={"customer_id": other["id"]})
        assert linked.json()["customers"] == [other["id"]]
    path = f"/api/v1/customers/{other['id']}"
    assert [c["email"] for c in employee.get(path).json()["contacts"]] == ["other@example.com", "new-buyer@example.com"]
    assert new_message["id"] in {item["id"] for item in employee.get(f"{path}/mail").json()}
    lines = b"Company,Market,Email\nStill-Interested,US,other@example.com"
    import_response = employee.post("/api/v1/customer-files/preview", headers=employee_csrf,
        params={"filename": "import.csv", "mapping": '{"company":0,"market":1,"email":2}'}, content=lines)
    assert import_response.status_code == 201 and import_response.json()["rows"][0]["possible_duplicate"]


def verify_legacy_import(tmp_path: Path) -> None:
    source = tmp_path / "history.sqlite"
    with closing(sqlite3.connect(source)) as old:
        old.executescript("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY,company TEXT,country TEXT,name TEXT,email TEXT,next_follow_up_at TEXT);
            CREATE TABLE customer_tags(id INTEGER PRIMARY KEY,customer_id INTEGER,tag TEXT);
            CREATE TABLE customer_events(id INTEGER PRIMARY KEY,customer_id INTEGER,content TEXT,event_at TEXT);
            INSERT INTO customers VALUES (1,'Legacy Company','CA','Buyer','buyer@example.com','2025-01-01T09:00');
            INSERT INTO customer_tags VALUES (1,1,'历史');
            INSERT INTO customer_events VALUES (1,1,'Legacy note','2025-01-01T10:00');
        """)
    before = source.read_bytes()
    mapping = Mapping(
        admin="owner", default_owner="worker-two", source_time_zone="Asia/Shanghai"
    )
    fingerprint, preview = execute(source, mapping, None)
    assert preview[0].status == "ready"
    assert execute(source, mapping, fingerprint)[1][0].status == "imported"
    assert execute(source, mapping, fingerprint)[1][0].status == "already_imported"
    assert source.read_bytes() == before
    with database().connect() as connection:
        note = connection.execute(
            text("""
            SELECT f.body FROM customer_follow_ups AS f JOIN customers AS c ON c.id=f.customer_id
            WHERE c.company='Legacy Company'
        """)
        ).scalar_one()
        assert note == "Legacy note"
        label = connection.execute(text("""
            SELECT t.label FROM customer_tags AS t JOIN customers AS c ON c.id=t.customer_id
            WHERE c.company='Legacy Company'
        """)).scalar_one()
        assert label == "历史"


def verify_lead_retry(admin: TestClient, employee: TestClient) -> None:
    headers = {"X-CSRF-Token": admin.cookies["__Host-team-csrf"]}
    criteria = {
        "product": "Sample fabric",
        "market": "Japan",
        "customer_type": "Importer",
        "freshness_months": 6,
        "limit": 4,
    }
    job = admin.post("/api/v1/assistant/leads", json=criteria, headers=headers)
    assert job.status_code == 202
    job_id = job.json()["id"]
    retry = f"/api/v1/assistant/leads/{job_id}/retry"
    progress = f"/api/v1/assistant/leads/{job_id}/progress"
    with database().begin() as connection:
        connection.execute(
            text("UPDATE assistant_jobs SET status='running' WHERE id=:id"),
            {"id": job_id},
        )
    assert admin.get(progress).json()["events"] == []
    event = ProgressEvent(
        kind="search_completed", at=datetime.now(UTC), detail="Japan fabric importers"
    )
    record_progress(UUID(job_id), event)
    running = admin.get(progress).json()
    assert running["status"] == "running"
    assert running["events"] == [event.model_dump(mode="json")]
    assert employee.get(progress).status_code == 403
    assert employee.get(f"/api/v1/assistant/jobs/{job_id}/events").status_code == 404
    assert running["searches"] == 1
    assert running["preview"] is None and running["started_at"]
    assert "no-store" in admin.get(progress).headers["cache-control"]
    with database().begin() as connection:
        fail(connection, job_id, "search_unavailable")
    record_progress(UUID(job_id), event)
    failed = admin.get(progress).json()
    assert failed["status"] == "failed"
    assert failed["events"] == running["events"]
    original = next(
        row for row in admin.get("/api/v1/assistant/jobs").json() if row["id"] == job_id
    )
    assert original["status"] == "failed" and original["can_retry"]
    assert (
        employee.post(
            retry, headers={"X-CSRF-Token": employee.cookies["__Host-team-csrf"]}
        ).status_code
        == 403
    )
    with database().begin() as connection:
        connection.execute(text("UPDATE operations_control SET assistant_effort='low' WHERE id=1"))
    response = admin.post(retry, headers=headers)
    assert response.json()["requested_effort"] == "low"
    with database().begin() as connection:
        connection.execute(text("UPDATE operations_control SET assistant_effort=NULL WHERE id=1"))
    assert response.status_code == 202
    assert response.json()["id"] == job_id
    assert response.json()["status"] == "queued"
    assert admin.get(progress).json()["events"] == []
    assert admin.post(retry, headers=headers).status_code == 409
    with database().begin() as connection:
        row = (
            connection.execute(
                text("SELECT payload,reason FROM assistant_jobs WHERE id=:id"),
                {"id": job_id},
            )
            .mappings()
            .one()
        )
        assert row["payload"] == criteria and row["reason"] is None
        connection.execute(
            text("""
            UPDATE assistant_jobs SET status='failed',payload='{}'::jsonb,lead_criteria=NULL WHERE id=:id
        """),
            {"id": job_id},
        )
    legacy = next(
        row for row in admin.get("/api/v1/assistant/jobs").json() if row["id"] == job_id
    )
    assert not legacy["can_retry"]
    assert admin.post(retry, headers=headers).status_code == 409


def verify_lead_review(admin: TestClient, employee: TestClient, colleague: TestClient) -> None:
    leads = "/api/v1/assistant/leads"
    customers = "/api/v1/customers"
    headers = {"X-CSRF-Token": admin.cookies["__Host-team-csrf"]}
    employee_headers = {"X-CSRF-Token": employee.cookies["__Host-team-csrf"]}
    criteria = {"product": "Test cotton", "market": "Canada", "customer_type": "Importer",
                "freshness_months": 12, "limit": 10}
    assert employee.get(leads).status_code == 403
    job = admin.post(leads, json=criteria, headers=headers)
    assert job.status_code == 202
    job_id = job.json()["id"]
    candidate_url = f"{leads}/{job_id}/candidates"
    assert admin.get(candidate_url).status_code == 404
    assert employee.post(customers, headers=employee_headers, json={
        "company": "B Existing Textile", "market": "Canada",
        "contacts": [{"name": "Existing contact", "email": "existing@example.com"}],
    }).status_code == 201
    with database().begin() as connection:
        work = Work.model_validate(connection.execute(
            text("""
                UPDATE assistant_jobs SET status='running' WHERE id=:id
                RETURNING id,account_id,kind,payload
            """),
            {"id": job_id},
        ).mappings().one())
    companies = ("A New Textile", "B Existing Textile", "C Failing Textile",
                 "D Fourth Textile", "E Fifth Textile", "F Sixth Textile")
    save_result(work, RunResult(json.dumps({"candidates": [
        {"company": company, "market": "Canada", "relevance": "B2B textile buyer", "contact": "",
         "email": f"{company[0].lower()}@example.com", "verified": company.startswith("A"),
         "evidence": [{"url": "https://example.com/", "explanation": "Directory",
                       "checked_at": "2025-01-01"}]}
        for company in companies
    ]}), "thread", "turn", True))

    recent = admin.get(leads, params={"limit": 1}).json()
    assert recent["items"][0]["id"] == job_id
    assert recent["items"][0]["criteria"] == criteria and recent["has_more"]
    older = admin.get(leads, params={"limit": 1, "offset": 1}).json()
    assert older["items"][0]["id"] != job_id
    assert employee.get(candidate_url).status_code == 403
    first = admin.get(candidate_url).json()
    assert [item["details"]["company"] for item in first["items"]] == list(companies[:5])
    assert first["has_more"]
    second = admin.get(candidate_url, params={"offset": 5}).json()
    assert second["items"][0]["details"]["company"] == companies[5] and not second["has_more"]

    new, duplicate, failing, *_ = first["items"]
    assert new["status"] == "unreviewed"
    review = f"{leads}/candidates/{new['id']}/review"
    assert employee.post(review, headers=employee_headers).status_code == 403
    approved = admin.post(review, headers=headers).json()
    assert approved["status"] == "recorded"
    assert admin.post(review, headers=headers).json()["customer_id"] == approved["customer_id"]
    path = f"{customers}/{approved['customer_id']}"
    entry = admin.get(path).json()
    assert entry["owner_id"] is None and entry["owner_name"] is None
    assert entry["contacts"][0]["email"] == "a@example.com"
    assert employee.get(path).status_code == 404
    assert colleague.get(path).status_code == 404
    assert admin.post(f"{leads}/candidates/{duplicate['id']}/review", headers=headers).json()["status"] == "exists"
    existing = admin.get(customers, params={"search": "B Existing Textile"}).json()
    assert len(existing) == 1 and existing[0]["contacts"][0]["email"] == "existing@example.com"

    failed_review = f"{leads}/candidates/{failing['id']}/review"
    with database().begin() as connection:
        connection.execute(text("ALTER TABLE customer_contacts ADD CONSTRAINT test_contact_failure CHECK (email <> 'c@example.com')"))
    try:
        assert admin.post(failed_review, headers=headers).json()["status"] == "failed"
        assert admin.get(customers, params={"search": "C Failing Textile"}).json() == []
    finally:
        with database().begin() as connection:
            connection.execute(text("ALTER TABLE customer_contacts DROP CONSTRAINT test_contact_failure"))
    assert admin.post(failed_review, headers=headers).json()["status"] == "recorded"

    recipient = colleague.get("/api/v1/auth/me").json()
    assert (
        admin.post(
            f"{customers}/handoffs",
            headers=headers,
            json={
                "customer_ids": [approved["customer_id"]],
                "owner_id": recipient["id"],
            },
        ).status_code
        == 204
    )
    assert colleague.get(path).json()["owner_name"] == recipient["display_name"]
    assert employee.get(path).status_code == 404
    history = admin.get(f"{path}/handoffs").json()
    assert (
        history[0]["previous_owner"] is None
        and history[0]["owner"] == recipient["display_name"]
    )


def verify_inbox_preview(
    admin, employee, colleague, mailbox, employee_csrf, initial_id
):
    from email.message import EmailMessage
    from unittest.mock import MagicMock

    item = EmailMessage()
    item["From"] = "orders@example.com"
    item["Message-ID"] = "<orders@example.com>"
    item.set_content("Plain order")
    item.add_alternative("<p>Original <strong>order</strong></p>", subtype="html")
    item.add_attachment(
        b"hello", maintype="text", subtype="plain", filename="order.txt"
    )
    parsed = parse_message(item.as_bytes())
    record(mailbox, 100, 4, parsed)
    summary = next(
        m
        for m in employee.get("/api/v1/mail/inbox").json()
        if m["sender"] == "orders@example.com"
    )
    path = f"/api/v1/mail/inbox/{summary['id']}"
    data = employee.get(path).json()
    assert (
        data["body"] == "Plain order"
        and "<strong>order</strong>" in data["formatted_body"]
    )
    attachment = f"/attachments/{data['attachments'][0]['id']}"
    url = path + attachment + "/preview"
    assert employee.get(url + "?thumbnail=true").status_code == 415
    assert colleague.get(url + "?thumbnail=true").status_code == 404
    assert admin.get(url).status_code == 403
    assert colleague.get(url).status_code == 404
    assert (
        employee.get(
            f"/api/v1/mail/inbox/{initial_id}" + attachment + "/preview"
        ).status_code
        == 404
    )
    assert employee.get(path + attachment).content == b"hello"
    response = employee.get(url)
    assert (
        response.json() == {"pages": 1, "text": "hello"}
        and "no-store" in response.headers["cache-control"]
    )
    with database().begin() as c:
        c.execute(
            text("update inbox_messages set formatted_body=null where id=:id"),
            {"id": summary["id"]},
        )
    assert employee.post(path + "/layout").status_code == 403
    assert (
        colleague.post(
            path + "/layout",
            headers={"X-CSRF-Token": colleague.cookies["__Host-team-csrf"]},
        ).status_code
        == 404
    )
    with pytest.MonkeyPatch.context() as patch:
        transport = MagicMock()
        server = transport.return_value.__enter__.return_value
        server.select.return_value = ("OK", [b"1"])
        server.response.return_value = ("UIDVALIDITY", [b"111"])
        patch.setattr("trade_helper_team.inbox.imap_transport", transport)
        assert employee.post(path + "/layout", headers=employee_csrf).status_code == 409
        server.uid.assert_not_called()
        server.response.return_value = ("UIDVALIDITY", [b"100"])
        server.uid.side_effect = [
            ("OK", [b"RFC822.SIZE 1000"]),
            ("OK", [(b"BODY[]", item.as_bytes())]),
        ]
        restored = employee.post(path + "/layout", headers=employee_csrf)
        assert restored.json() == data
        assert "BODY.PEEK" in server.uid.call_args.args[-1]
        assert employee.post(path + "/layout", headers=employee_csrf).json() == data
        assert transport.call_count == 2
        with database().begin() as c:
            c.execute(
                text("update inbox_messages set formatted_body='<p>cached</p>' where id=:id"),
                {"id": summary["id"]},
            )
        assert employee.get(path).json()["layout_outdated"]
        server.uid.side_effect = [
            ("OK", [b"RFC822.SIZE 1000"]),
            ("OK", [(b"BODY[]", item.as_bytes())]),
        ]
        assert employee.post(path + "/layout", headers=employee_csrf).json() == data
        assert not employee.get(path).json()["layout_outdated"]
    assert employee.get(path + attachment).content == b"hello"
