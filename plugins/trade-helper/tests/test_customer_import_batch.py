"""Test authenticated imports through customer and history round trips."""

from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from test_customer_import import browser_for
from trade_helper.database import CustomerDatabase

BASE = "/api/customer-import"


def _choice(row: dict, action: str = "new", target: int | None = None) -> dict:
    return {"number": row["number"], "revision": row["revision"], "action": action, "target_id": target}


def _payload(preview: dict, *choices: dict) -> dict:
    return {"columns": preview["mapping"], "confirmed": True, "decisions": choices}


def test_confirmed_batch_fills_blank_fields_and_undo_preserves_old_rows(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "history.sqlite")
    db.initialize()
    with db.connect() as conn:
        conn.execute("ALTER TABLE customers ADD COLUMN legacy_value BLOB")
        conn.execute(
            "INSERT INTO customers(id,name,email,created_at,updated_at,legacy_value) VALUES(9,?,?,?,?,?)",
            ("原联系人", "sales@example.test", "原创建", "原更新", b"\x00\xff"),
        )
        conn.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(9,'历史','原日期')")
        conn.commit()
    client = browser_for(db)
    preview = client.post(f"{BASE}/preview/csv", content=(
        "name,email,country,trade_terms\n"
        "忽略此姓名,sales@example.test,日本,EXW\n"
        "新增客户,new@example.test,中国,FOB\n"
        "错误行,not-an-email,韩国,CIF\n"
    ).encode()).json()
    first, second, invalid = preview["rows"]
    endpoint = f"{BASE}/{preview['id']}"
    choices = (_choice(first, "merge", 9), _choice(second))

    before = db.path.read_bytes()
    assert client.post(f"{endpoint}/commit", json={**_payload(preview, *choices), "confirmed": 1}).status_code == 422
    assert client.post(f"{endpoint}/commit", json=_payload(preview, *choices, _choice(invalid))).status_code == 422
    assert db.path.read_bytes() == before

    finished = client.post(f"{endpoint}/commit", json=_payload(preview, *choices))
    assert finished.status_code == 201, finished.text
    assert {key: finished.json()[key] for key in ("inserted", "merged", "skipped")} == {
        "inserted": 1, "merged": 1, "skipped": 1,
    }
    assert client.post(f"{endpoint}/commit", json=_payload(preview, *choices)).status_code == 409
    with db.connect(read_only=True) as conn:
        record = conn.execute("SELECT * FROM customers WHERE id=9").fetchone()
        assert (record["name"], record["country"], record["trade_terms"], record["legacy_value"]) == (
            "原联系人", "日本", "EXW", b"\x00\xff",
        )

    reopened = browser_for(db)
    assert reopened.get(f"{BASE}/history").json()["items"] == [finished.json()]
    assert reopened.post(f"{endpoint}/undo", json={"confirmed": False}).status_code == 422
    undone = reopened.post(f"{endpoint}/undo", json={"confirmed": True})
    assert undone.status_code == 200, undone.text
    assert undone.json()["undone_at"]
    with db.connect(read_only=True) as conn:
        record, = conn.execute("SELECT * FROM customers").fetchall()
        assert (record["id"], record["name"], record["country"], record["legacy_value"], record["created_at"]) == (
            9, "原联系人", None, b"\x00\xff", "原创建",
        )
        assert conn.execute("SELECT tag FROM customer_tags WHERE customer_id=9").fetchone()[0] == "历史"


def test_stale_preview_and_later_relationship_leave_entire_batch_intact(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "conflict.sqlite")
    db.initialize()
    client = browser_for(db)
    content = b"company,email\nOne,one@example.test\nTwo,two@example.test\n"
    stale = client.post(f"{BASE}/preview/csv", content=content).json()
    db.upsert({"company": "One was entered by another client", "email": "one@example.test"})
    response = client.post(f"{BASE}/{stale['id']}/commit", json=_payload(stale, *map(_choice, stale["rows"])))
    assert response.status_code == 409 and response.json()["error"]["code"] == "IMPORT_STALE"
    assert client.get(f"{BASE}/history").json()["items"] == []

    fresh = client.post(f"{BASE}/preview/csv", content=b"company\nThree\nFour\n").json()
    path = f"{BASE}/{fresh['id']}"
    assert client.post(f"{path}/commit", json=_payload(fresh, *map(_choice, fresh["rows"]))).status_code == 201
    with db.connect() as conn:
        conn.execute("CREATE TABLE legacy_deals (customer_id INTEGER REFERENCES customers(id) ON DELETE CASCADE)")
        conn.execute("INSERT INTO legacy_deals SELECT id FROM customers WHERE company='Four'")
        conn.commit()
    before = db.path.read_bytes()
    conflict = client.post(f"{path}/undo", json={"confirmed": True})
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IMPORT_UNDO_CONFLICT"
    assert db.path.read_bytes() == before


def test_constraints_and_duplicate_decisions_roll_back_earlier_rows(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "duplicate.sqlite")
    db.initialize()
    db.upsert({"email": "known@example.test"})
    client = browser_for(db)
    preview = client.post(f"{BASE}/preview/csv", content=(
        b"company,email\nFirst,first@example.test\nKnown,known@example.test\nDuplicate,FIRST@example.test\n"
    )).json()
    endpoint = f"{BASE}/{preview['id']}/commit"
    first, second, third = map(_choice, preview["rows"])
    before = db.path.read_bytes()
    assert client.post(endpoint, json=_payload(preview, first, first)).status_code == 422
    response = client.post(endpoint, json=_payload(preview, first, third))
    assert response.status_code == 422 and "第 4 行" in response.json()["error"]["message"]
    response = client.post(endpoint, json=_payload(preview, first, second))
    assert response.status_code == 422 and response.json()["error"]["code"] == "IMPORT_CONSTRAINT"
    assert db.path.read_bytes() == before


def test_workbook_preserves_trade_fields_and_history_as_text(tmp_path: Path) -> None:
    source = CustomerDatabase(tmp_path / "source.sqlite")
    source.initialize()
    with source.connect() as conn:
        conn.execute(
            "INSERT INTO customers(id,name,email,phone,trade_terms,notes,region,city,created_at,updated_at) "
            "VALUES(11,?,?,?,?,?,?,?,?,?)",
            ("=SUM(1,2)", "old-email", "0012", "CIF", "+cmd", "", "  ", "原创建", "原更新"),
        )
        conn.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(11,'=标签','原时间')")
        conn.execute(
            "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES(11,?,?,?,?)",
            ("原类别", "=跟进资料" * 5000, "原发生", "原创建"),
        )
        conn.commit()
    before = source.path.read_bytes()
    result = browser_for(source).get(f"{BASE}/export")
    assert result.status_code == 200, result.text[:200]
    workbook = load_workbook(BytesIO(result.content), read_only=True)
    try:
        sheet = workbook.worksheets[0]
        rows = list(sheet.iter_rows())
        assert rows[1][0].value == "=SUM(1,2)" and rows[1][0].data_type == "s"
        assert all(cell.data_type != "f" for cell in rows[1])
    finally:
        workbook.close()
    assert source.path.read_bytes() == before

    destination = CustomerDatabase(tmp_path / "destination.sqlite")
    client = browser_for(destination)
    response = client.post(f"{BASE}/preview/xlsx", content=result.content)
    assert response.status_code == 201, response.text
    preview = response.json()
    row, = preview["rows"]
    assert row["errors"] == [] and row["archived_tags"] == row["archived_events"] == 1
    endpoint = f"{BASE}/{preview['id']}"
    finished = client.post(f"{endpoint}/commit", json=_payload(preview, _choice(row)))
    assert finished.status_code == 201, finished.text
    with destination.connect(read_only=True) as actual, source.connect(read_only=True) as original:
        for table, columns in (
            ("customers", "name,email,phone,trade_terms,notes,region,city,created_at,updated_at"),
            ("customer_tags", "tag,created_at"),
            ("customer_events", "event_type,content,event_at,created_at"),
        ):
            statement = f"SELECT {columns} FROM {table}"
            assert actual.execute(statement).fetchall() == original.execute(statement).fetchall()

    undone = client.post(f"{endpoint}/undo", json={"confirmed": True})
    assert undone.status_code == 200, undone.text
    with destination.connect(read_only=True) as conn:
        assert all(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0 for table in (
            "customers", "customer_tags", "customer_events",
        ))


def test_ten_thousand_rows_stay_paginated_and_oversized_file_is_rejected(tmp_path: Path) -> None:
    db = CustomerDatabase(tmp_path / "large.sqlite")
    client = browser_for(db)
    csv = b"company,email\n" + b"".join(f"Company {index},p{index}@example.test\n".encode() for index in range(10000))
    response = client.post(f"{BASE}/preview/csv", content=csv)
    assert response.status_code == 201
    first = response.json()
    assert first["total"] == 10000 and len(first["rows"]) == 25
    last = client.post(f"{BASE}/{first['id']}/mapping", json={"columns": first["mapping"], "offset": 9999}).json()
    assert [row["number"] for row in last["rows"]] == [10001]
    assert client.post(f"{BASE}/preview/csv", content=csv + b"Too many,last@example.test\n").status_code == 422
    assert not db.path.exists()


def test_ten_thousand_new_customers_commit_and_undo_as_one_batch(tmp_path: Path) -> None:
    from trade_helper.import_batch import commit_import, undo_import
    from trade_helper.import_batch_models import ImportChoice, ImportSubmission
    from trade_helper.import_files import read_import_file
    from trade_helper.import_preview import ImportMapping, ImportPreviews, project_rows

    db = CustomerDatabase(tmp_path / "volume.sqlite")
    previews = ImportPreviews(db)
    sheet = read_import_file(b"company\n" + b"".join(f"Company {index}\n".encode() for index in range(10000)), "csv")
    preview = previews.stage(sheet)
    mapping = ImportMapping(columns=preview.mapping)
    rows, _ = project_rows(sheet, mapping, {}, {row.number for row in sheet.rows})
    request = ImportSubmission(
        columns=preview.mapping, confirmed=True,
        decisions=tuple(ImportChoice(number=row.number, action="new", revision=row.revision) for row in rows),
    )
    receipt = commit_import(previews, preview.id, request)
    assert receipt.inserted == 10000
    with db.connect(read_only=True) as conn:
        assert conn.execute("SELECT count(*) FROM customers").fetchone()[0] == 10000
    assert undo_import(previews, receipt.id).undone_at
    with db.connect(read_only=True) as conn:
        assert conn.execute("SELECT count(*) FROM customers").fetchone()[0] == 0
