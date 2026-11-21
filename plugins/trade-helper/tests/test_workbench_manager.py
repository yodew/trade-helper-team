"""Exercise real loopback processes, including stale records and foreign services."""

from __future__ import annotations

import concurrent.futures
import os
import secrets
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from pydantic import SecretStr

from trade_helper import workbench_manager as manager
from trade_helper.workbench_models import ServiceRecord, ServiceState, WorkbenchError
from trade_helper.workbench_storage import WorkbenchPaths, write_private_model


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "工作台 资料"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(root))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(root / "config/trade-helper.json"))
    yield root
    manager.stop()


def test_start_is_idempotent_and_stop_reopen_uses_new_owned_instance(isolated: Path) -> None:
    first = manager.start()
    second = manager.start()

    assert first.instance_id == second.instance_id
    assert first.url == second.url
    assert manager.status().status == ServiceState.RUNNING
    assert not (isolated / "data/customers.sqlite").exists()
    assert manager.stop().status == ServiceState.STOPPED
    assert manager.stop().status == ServiceState.STOPPED
    restarted = manager.start()
    assert restarted.instance_id != first.instance_id


def test_simultaneous_start_returns_one_service(isolated: Path) -> None:
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(lambda _: manager.start(), range(2)))

    assert results[0].instance_id == results[1].instance_id
    assert results[0].pid == results[1].pid


def test_reserved_port_does_not_replace_or_stop_its_listener(isolated: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as foreign:
        foreign.bind(("127.0.0.1", 0))
        foreign.listen()
        port = foreign.getsockname()[1]

        with pytest.raises(WorkbenchError, match="端口不可用"):
            manager.start(port=port)

        assert foreign.fileno() >= 0
        assert manager.status().status == ServiceState.STOPPED


def test_status_before_start_has_no_directory_side_effects(isolated: Path) -> None:
    result = manager.status()

    assert result.status == ServiceState.STOPPED
    assert not isolated.exists()


def test_open_creates_private_one_time_document_without_url_credentials(isolated: Path) -> None:
    result = manager.open_workbench(launch_browser=False)

    document = Path(result.launch_document)
    assert result.status == ServiceState.RUNNING
    assert "?" not in result.url and "#" not in result.url
    assert document.is_file()
    if os.name == "posix":
        assert document.stat().st_mode & 0o077 == 0
    assert "nonce=" not in result.url
    assert "_session" in document.read_text()


def test_stale_pid_record_does_not_authorize_stopping_foreign_service(isolated: Path, tmp_path: Path) -> None:
    instance = uuid4().hex
    posted = tmp_path / "foreign-posted"
    program = '''
import json, os, sys, threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        body=json.dumps({"instance_id":sys.argv[1],"pid":os.getpid(),"signature":"0"*64,"server_nonce":"n"*43}).encode()
        self.send_response(200); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        Path(sys.argv[2]).write_text("unexpected management request")
        self.send_response(200);self.send_header("Content-Length","0");self.end_headers()
        threading.Thread(target=self.server.shutdown,daemon=True).start()
server=HTTPServer(("127.0.0.1",0),Handler)
print(server.server_port,flush=True)
server.serve_forever()
'''
    with subprocess.Popen([sys.executable, "-c", program, instance, str(posted)], stdout=subprocess.PIPE, text=True) as foreign:
        try:
            assert foreign.stdout is not None
            port = int(foreign.stdout.readline())
            fake = ServiceRecord(instance_id=instance, secret=SecretStr(secrets.token_urlsafe(32)), port=port, pid=foreign.pid, started_at=datetime.now(timezone.utc), customer_db=isolated / "data/customers.sqlite")
            write_private_model(WorkbenchPaths.current().record, fake)

            rejected = manager.stop()
            started = manager.start()

            assert rejected.status == ServiceState.UNVERIFIED
            assert started.instance_id != instance
            assert started.url != fake.origin
            assert foreign.poll() is None
            assert not posted.exists()
        finally:
            foreign.terminate()
            foreign.wait(timeout=5)

@pytest.mark.skipif(os.name != "posix", reason="macOS private log permissions")
def test_existing_log_is_private_and_a_link_cannot_redirect_output(isolated: Path, tmp_path: Path) -> None:
    root = WorkbenchPaths.current().root
    root.mkdir(parents=True)
    log = root / "server.log"
    unrelated = tmp_path / "unrelated.log"
    unrelated.write_text("existing file")
    log.symlink_to(unrelated)

    with pytest.raises(WorkbenchError) as error:
        manager.start()
    assert error.value.code == "WORKBENCH_LOG_UNAVAILABLE"
    assert unrelated.read_text() == "existing file" and not WorkbenchPaths.current().record.exists()

    log.unlink()
    log.write_text("previous diagnostic\n")
    log.chmod(0o644)
    assert manager.start().status == ServiceState.RUNNING
    assert log.stat().st_mode & 0o077 == 0
    assert log.read_text().startswith("previous diagnostic\n")
