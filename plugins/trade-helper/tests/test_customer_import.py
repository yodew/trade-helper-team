"""Import files remain read-only while mapping and checking old customer data."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.database import CustomerDatabase
from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord


def browser_for(db: CustomerDatabase) -> TestClient:
    record = ServiceRecord(
        instance_id="f" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19554,
        pid=123, started_at=datetime.now(timezone.utc), customer_db=db.path,
    )
    sessions = SessionRegistry(record)
    grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
    browser = TestClient(create_workbench_app(AppContext(record, sessions, lambda: None)), base_url=record.origin)
    browser.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
    browser.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": record.origin})
    return browser


def test_gb18030_mapping_flags_duplicate_and_invalid_rows_without_updating_history(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "中文 历史库.sqlite")
    with sqlite3.connect(db.path) as conn:
        conn.executescript(Path(__file__).with_name("fixtures").joinpath("schema-v0.2.0.sql").read_text())
        conn.execute("PRAGMA user_version=0")
        conn.execute("ALTER TABLE customers ADD COLUMN legacy_value TEXT")
        conn.execute(
            "INSERT INTO customers(id,name,company,email,phone,created_at,updated_at,legacy_value) VALUES(9,?,?,?,?,?,?,?)",
            ("王某", "原始采购公司", "Sales@Example.test", "+86 123-456-7890", "原日期", "原更新时间", "保留"),
        )
    before = db.path.read_bytes()
    client = browser_for(db)
    content = (
        "Company Name,电话,电子邮件,未知字段\r\n"
        "旧企业别名,+861234567890,sales@example.test, 原始换行前 \r\n"
        "测试公司,,broken-address,备注\r\n"
        "重复行,,SALES@example.test,第二份资料\r\n"
        ",,,\r\n"
    ).encode("gb18030")
    response = client.post("/api/customer-import/preview/csv", content=content)
    assert response.status_code == 201
    preview = response.json()
    assert preview["source"] == "GB18030"
    assert preview["mapping"] == ["company", "phone", "email", None]
    assert [row["number"] for row in preview["rows"]] == [2, 3, 4]
    first, invalid, duplicate = preview["rows"]
    assert first["duplicates"] == [{
        "customer_id": 9, "name": "王某", "company": "原始采购公司", "reasons": ["邮箱", "电话或 WhatsApp"],
    }]
    assert invalid["errors"]
    assert duplicate["same_file_rows"] == [2]

    endpoint = f"/api/customer-import/{preview['id']}/mapping"
    assert client.post(endpoint, json={"columns": ["company", "phone", "email", "email"]}).status_code == 422
    remapped = client.post(endpoint, json={"columns": ["company", "phone", "email", "notes"]}).json()
    assert remapped["rows"][0]["values"]["notes"] == " 原始换行前 "
    assert db.path.read_bytes() == before


def test_xlsx_preview_rejects_formula_rows_and_preserves_dates_and_text_ids(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "尚未建立.sqlite")
    client = browser_for(db)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "测试客户"
    sheet.append(["公司", "电话", "下次跟进"])
    sheet.append(["正常行", "0012345678", datetime(2026, 11, 21, 8, 30)])
    sheet.append(["待修正", '="1234567890"', None])
    sheet2 = workbook.create_sheet("第二页")
    sheet2.append(["公司"])
    sheet2.append(["忽略该页"])
    with BytesIO() as buffer:
        workbook.save(buffer)
        first = client.post("/api/customer-import/preview/xlsx", content=buffer.getvalue())

    assert first.status_code == 201
    preview = first.json()
    assert preview["source"] == "测试客户"
    assert preview["total"] == 2
    assert preview["rows"][0]["values"]["phone"] == "0012345678"
    assert preview["rows"][0]["values"]["next_follow_up_at"] == "2026-11-21 08:30:00"
    assert preview["rows"][1]["errors"]
    assert "phone" not in preview["rows"][1]["values"]
    assert not db.path.exists()


def test_blank_and_malformed_imports_do_not_create_customer_database(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "untouched.sqlite")
    client = browser_for(db)
    assert client.post("/api/customer-import/preview/csv", content=b"").status_code == 422
    assert client.post("/api/customer-import/preview/csv", content=b'company,email\n"unfinished').status_code == 422
    assert client.post("/api/customer-import/preview/xlsx", content=b"not an xlsx").status_code == 422
    assert not db.path.exists()
