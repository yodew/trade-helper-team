"""Owned background ASGI worker; only a proven owner may request shutdown."""

from __future__ import annotations

import argparse
import errno
import os
import socket
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from .database_lock import database_lock
from .codex_service import AssistantService
from .maintenance_models import MaintenanceError
from .workbench_auth import SessionRegistry
from .workbench_http import AppContext, create_workbench_app
from .workbench_models import LaunchPlan, ServiceRecord, WorkbenchError
from .workbench_storage import WorkbenchPaths, read_private_model, write_private_model


def serve(plan_path: Path) -> None:
    paths = WorkbenchPaths.current()
    if plan_path.resolve().parent != paths.root.resolve():
        raise WorkbenchError("WORKBENCH_LAUNCH_INVALID", "启动文件不在本机受管目录。")
    plan = read_private_model(plan_path, LaunchPlan)
    with database_lock(paths.service_lock, timeout=0), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", plan.requested_port))
        listener.listen(128)
        record = ServiceRecord(instance_id=plan.instance_id, secret=plan.secret, port=int(listener.getsockname()[1]), pid=os.getpid(), started_at=datetime.now(timezone.utc), customer_db=plan.customer_db)

        def shutdown() -> None:
            server.should_exit = True

        app = create_workbench_app(AppContext(record, SessionRegistry(record), shutdown, plan.timezone_name, AssistantService.current(record.customer_db)))
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=record.port, workers=1, access_log=False, proxy_headers=False, server_header=False, date_header=False, log_level="warning", timeout_graceful_shutdown=3))
        write_private_model(paths.record, record)
        try:
            server.run(sockets=[listener])
        finally:
            if paths.record.is_file():
                current = read_private_model(paths.record, ServiceRecord)
                if current.instance_id == record.instance_id:
                    paths.record.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description="Trade Helper owned local workbench worker")
    parser.add_argument("--launch", type=Path, required=True)
    args = parser.parse_args()
    try:
        serve(args.launch)
    except MaintenanceError:
        raise SystemExit(18) from None
    except OSError as exc:
        raise SystemExit(17 if exc.errno == errno.EADDRINUSE else 1) from None
    except WorkbenchError:
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
