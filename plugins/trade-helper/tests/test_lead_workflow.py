"""Cross-entry candidate staging, preview and customer creation."""

from __future__ import annotations

import json
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.cli import main
from trade_helper.database import CustomerDatabase
from trade_helper.lead_workflow import LeadWorkflow
from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord


@pytest.fixture
def records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[CustomerDatabase, TestClient]:
    monkeypatch.setenv("TRADE_HELPER_HOME", str(tmp_path / "测试 工作区"))
    monkeypatch.delenv("TRADE_HELPER_CONFIG", raising=False)
    database = CustomerDatabase()
    record = ServiceRecord(
        instance_id="b" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19542,
        pid=123, started_at=datetime.now(timezone.utc), customer_db=database.path,
    )
    sessions = SessionRegistry(record)
    grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
    client = TestClient(create_workbench_app(AppContext(record, sessions, lambda: None)), base_url=record.origin)
    client.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
    client.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": record.origin})
    return database, client


def test_cli_stage_and_browser_confirm_store_only_selected_facts(
    records: tuple[CustomerDatabase, TestClient], tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    database, browser = records
    database.path.parent.mkdir(parents=True)
    with sqlite3.connect(database.path) as conn:
        fixture = Path(__file__).parent / "fixtures/schema-v0.2.0.sql"
        conn.executescript(fixture.read_text())
        conn.execute("PRAGMA user_version = 0")
    historical = database.upsert({"company": "历史客户", "tags": ["旧记录"], "next_follow_up_at": "原日期"})
    with database.connect() as conn:
        conn.execute("ALTER TABLE customers ADD COLUMN legacy_private TEXT")
        conn.execute("UPDATE customers SET legacy_private='保留值'")
        conn.commit()
    before = database.path.read_bytes()
    research = tmp_path / "待核对 候选.json"
    research.write_text(json.dumps({
        "research_request": {"product": "毯子", "as_of_date": "2024-01-01"},
        "candidates": [
            {"company": "中文候选甲", "website": "https://buyer.example", "evidence": [
                {"url": "https://public.example/a", "source_type": "procurement", "event_date": "2023-01-01"},
            ], "contacts": [{
                "type": "email", "value": "buyer@buyer.example", "source_url": "https://buyer.example/contact",
                "public_business_contact": True, "verification_status": "verified_official_domain",
                "last_verified_date": "2024-01-01",
            }]},
            {"company": "中文候选甲别名", "website": "https://www.buyer.example/about"},
            {"company": "中文候选乙"},
            {"company": "中文候选丙"},
        ],
    }, ensure_ascii=False))
    main(["leads", "stage", "--input", str(research)])
    batch_id = json.loads(capsys.readouterr().out)["batch_id"]

    batches = browser.get("/api/leads").json()["batches"]
    assert [item["id"] for item in batches] == [batch_id]
    batch = browser.get(f"/api/leads/{batch_id}").json()
    assert batch["deduplicated"] == 1
    assert {lead["company"] for lead in batch["candidates"]} == {"中文候选甲", "中文候选乙", "中文候选丙"}
    lead = next(item for item in batch["candidates"] if item["company"] == "中文候选甲")
    assert lead["evidence"][0]["url"] == "https://public.example/a"
    assert lead["contacts"][0]["last_verified_date"] == "2024-01-01"
    selection = {"batch_id": batch_id, "candidate_id": lead["candidate_id"]}
    preview = browser.get("/api/leads/preview", params=selection).json()
    assert len(preview["warnings"]) == 4
    assert preview["duplicates"] == []
    assert "email" not in preview["fields"]
    assert database.path.read_bytes() == before
    request = {**selection, "revision": preview["revision"]}
    assert browser.post("/api/leads/confirm", json=request).status_code == 422

    response = browser.post("/api/leads/confirm", json={**request, "reviewed": True})
    assert response.status_code == 201
    customer_id = response.json()["customer_id"]
    assert browser.get(f"/api/customers/{customer_id}").json()["company"] == "中文候选甲"
    customer = database.get(customer_id)
    assert customer["email"] is None
    assert customer["stage"] == "potential customer"
    assert customer["interested_products"] == "毯子"
    assert "https://public.example/a" in customer["notes"]
    assert browser.post("/api/leads/confirm", json={**request, "reviewed": True}).status_code == 409
    assert browser.get("/api/leads/preview", params=selection).json()["imported_customer_id"] == customer_id
    assert browser.get("/api/customers").json()["total"] == 2
    old = database.get(historical["customer_id"])
    assert old["legacy_private"] == "保留值"
    assert old["tags"] == ["旧记录"]
    assert old["next_follow_up_at"] == "原日期"
    with database.connect(read_only=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0


def test_late_duplicate_from_plugin_blocks_browser_confirmation(
    records: tuple[CustomerDatabase, TestClient],
) -> None:
    database, browser = records
    batch = browser.post("/api/leads", json={
        "research_request": {"product": "样品"},
        "candidates": [{
            "company": "不同公司名",
            "contacts": [{
                "type": "whatsapp", "value": "+86 (123) 456-7890", "source_url": "https://example.test/contact",
                "public_business_contact": True, "verification_status": "verified_public_source",
            }],
        }],
    })
    assert batch.status_code == 201
    assert not database.path.exists()
    staged = batch.json()
    selection = {"batch_id": staged["id"], "candidate_id": staged["candidates"][0]["candidate_id"]}
    preview = browser.get("/api/leads/preview", params=selection).json()
    assert preview["duplicates"] == []
    existing = database.upsert({"company": "已存在", "phone": "+861234567890"})
    before = database.path.read_bytes()

    rejected = browser.post("/api/leads/confirm", json={**selection, "revision": preview["revision"], "reviewed": True})

    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "LEAD_DUPLICATE"
    duplicates = browser.get("/api/leads/preview", params=selection).json()["duplicates"]
    assert duplicates == [{"id": existing["customer_id"], "company": "已存在", "reasons": ["电话或 WhatsApp"]}]
    assert database.path.read_bytes() == before


def test_invalid_or_future_candidate_data_do_not_stage(records: tuple[CustomerDatabase, TestClient]) -> None:
    database, browser = records
    for payload in [
        {"research_request": {"product": "样品"}, "candidates": [{"company": "某公司", "website": "javascript:alert(1)"}]},
        {"research_request": {"product": "样品", "as_of_date": "2070-01-01"}, "candidates": [{"company": "某公司"}]},
    ]:
        assert browser.post("/api/leads", json=payload).status_code == 422
    assert browser.get("/api/leads").json() == {"batches": []}
    assert not database.path.exists()


def test_concurrent_confirmation_creates_one_customer_with_fresh_contact(
    records: tuple[CustomerDatabase, TestClient],
) -> None:
    database, browser = records
    today = LeadWorkflow(database).today().isoformat()
    batch = browser.post("/api/leads", json={
        "research_request": {"product": "样品", "as_of_date": today},
        "candidates": [{
            "company": "可联系的测试公司", "website": "https://buyer.example",
            "contacts": [{
                "type": "email", "value": "orders@buyer.example", "source_url": "https://buyer.example/contact",
                "public_business_contact": True, "verification_status": "verified_official_domain",
                "last_verified_date": today,
            }],
        }],
    }).json()
    selection = {"batch_id": batch["id"], "candidate_id": batch["candidates"][0]["candidate_id"]}
    preview = browser.get("/api/leads/preview", params=selection).json()
    assert preview["fields"]["email"] == "orders@buyer.example"
    assert not database.path.exists()

    request = {**selection, "revision": preview["revision"], "reviewed": True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(browser.post, "/api/leads/confirm", json=request) for _ in range(2)]
        responses = [job.result() for job in jobs]

    assert sorted(response.status_code for response in responses) == [201, 409]
    saved_id = next(response.json()["customer_id"] for response in responses if response.status_code == 201)
    assert database.get(saved_id)["email"] == "orders@buyer.example"
    assert browser.get("/api/customers").json()["total"] == 1
