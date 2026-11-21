"""Real stdio lifecycle calls preserve storage and expose only public state."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Final

import pytest
from anyio.to_thread import run_sync
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from trade_helper import workbench_manager
from trade_helper.workbench_client import local_client
from trade_helper.workbench_mcp import LifecycleFailure
from trade_helper.workbench_models import ServiceRecord, ServiceState, WorkbenchStatus
from trade_helper.workbench_storage import read_private_model

pytestmark: Final = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[ClientSession, Path]]:
    root = tmp_path / "工作台 MCP 资料"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(root))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(root / "config/trade-helper.json"))
    parameters = StdioServerParameters(command=sys.executable, args=["-m", "trade_helper.mcp_server"], env=dict(os.environ))
    try:
        async with stdio_client(parameters) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            yield client, root
    finally:
        await run_sync(workbench_manager.stop)


async def test_stdio_open_status_stop_preserve_history_and_keep_capabilities_private(session: tuple[ClientSession, Path]) -> None:
    client, root = session
    absent = await client.call_tool("workbench_status")
    assert WorkbenchStatus.model_validate(absent.structuredContent).status == ServiceState.STOPPED
    assert not root.exists()
    database = root / "data/customers.sqlite"
    database.parent.mkdir(parents=True)
    original = b"opaque historical file: lifecycle must not initialize or migrate it"
    database.write_bytes(original)

    opened = await client.call_tool("workbench_open", {"launch_browser": False})
    running = WorkbenchStatus.model_validate(opened.structuredContent)
    repeated = await client.call_tool("workbench_open", {"launch_browser": False})
    status = await client.call_tool("workbench_status")
    private = read_private_model(root / "run/workbench/server.json", ServiceRecord)
    with local_client(private) as http:
        page = http.get("/")
        protected = http.get("/api/settings")
    stopped = await client.call_tool("workbench_stop")
    after = await client.call_tool("workbench_status")

    assert not opened.isError and running.status == ServiceState.RUNNING
    assert running.opened is False and Path(running.launch_document).is_file()
    assert WorkbenchStatus.model_validate(repeated.structuredContent).instance_id == running.instance_id
    assert WorkbenchStatus.model_validate(status.structuredContent).instance_id == running.instance_id
    assert page.status_code == 200 and 'data-theme="light"' in page.text
    assert protected.status_code == 401
    assert WorkbenchStatus.model_validate(stopped.structuredContent).status == ServiceState.STOPPED
    assert WorkbenchStatus.model_validate(after.structuredContent).status == ServiceState.STOPPED
    assert database.read_bytes() == original
    public = opened.model_dump_json()
    nonce = re.search(r'name="nonce" value="([^\"]+)"', Path(running.launch_document).read_text())
    assert nonce is not None
    if nonce.group(1) in public or private.secret.get_secret_value() in public:
        pytest.fail("MCP output leaked a private lifecycle capability")
    assert "?" not in running.url and "#" not in running.url


async def test_stdio_invalid_service_record_returns_safe_structured_failure(session: tuple[ClientSession, Path]) -> None:
    client, root = session
    record = root / "run/workbench/server.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"secret": "synthetic-private-sentinel"}))
    record.chmod(0o600)
    try:
        result = await client.call_tool("workbench_status")
    finally:
        record.unlink()

    failure = LifecycleFailure.model_validate(result.structuredContent)
    assert result.isError
    assert failure.status == "failed"
    assert failure.errors[0].code == "WORKBENCH_STATE_INVALID"
    assert "synthetic-private-sentinel" not in result.model_dump_json()
