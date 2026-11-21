"""Serialize local service lifecycle and prove ownership before any control request."""

from __future__ import annotations

import os
import secrets
import stat
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from uuid import uuid4

from pydantic import SecretStr

from .config import load_config
from .customer_time import business_zone
from .database_lock import database_lock
from .maintenance_models import MaintenanceError
from .workbench_browser import create_launch_document
from .workbench_client import request_shutdown, service_verified
from .workbench_models import DatabaseSelection, LaunchPlan, ServiceRecord, ServiceState, WorkbenchError, WorkbenchStatus
from .workbench_storage import WorkbenchPaths, read_private_model, write_private_model


def _public(record: ServiceRecord, state: ServiceState = ServiceState.RUNNING) -> WorkbenchStatus:
    return WorkbenchStatus(status=state, url=record.origin, pid=record.pid, instance_id=record.instance_id)


def _service_free(paths: WorkbenchPaths) -> bool:
    try:
        with database_lock(paths.service_lock, timeout=0):
            return True
    except MaintenanceError:
        return False


def status() -> WorkbenchStatus:
    paths = WorkbenchPaths.current()
    if not paths.record.is_file():
        return WorkbenchStatus(status=ServiceState.STOPPED)
    record = read_private_model(paths.record, ServiceRecord)
    return _public(record, ServiceState.RUNNING if service_verified(record) else ServiceState.UNVERIFIED)


def _database_selection(database: Path | None) -> tuple[Path, str]:
    try:
        config = load_config()
        settings = DatabaseSelection.model_validate({"customer_db": database if database is not None else config["customer_db"], "business_timezone": config["business_timezone"]})
        business_zone(settings.business_timezone)
        return settings.customer_db.expanduser().resolve(), settings.business_timezone
    except (OSError, ValueError):
        raise WorkbenchError("WORKBENCH_CONFIG_INVALID", "无法读取工作台数据配置，已保留原文件。") from None


def _private_log(log: Path) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    if os.name == "posix":
        flags |= os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(log, flags, 0o600)
    except OSError:
        raise WorkbenchError("WORKBENCH_LOG_UNAVAILABLE", "无法安全打开工作台日志，请检查日志文件与权限。") from None
    if os.name == "posix":
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise OSError("not a private regular file")
            os.fchmod(descriptor, 0o600)
        except OSError:
            os.close(descriptor)
            raise WorkbenchError("WORKBENCH_LOG_UNAVAILABLE", "无法安全打开工作台日志，请检查日志文件与权限。") from None
    return descriptor


def _spawn(paths: WorkbenchPaths, plan_path: Path) -> subprocess.Popen[bytes]:
    command = [sys.executable, "-m", "trade_helper.workbench_server", "--launch", str(plan_path)]
    log = paths.root / "server.log"
    descriptor = _private_log(log)
    with os.fdopen(descriptor, "ab") as output:
        if os.name == "nt":
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True)
    # The owned worker outlives this call; a reaper retains and eventually closes its handle.
    threading.Thread(target=process.wait, name="trade-helper-workbench-reaper", daemon=True).start()
    return process


def _wait_started(paths: WorkbenchPaths, process: subprocess.Popen[bytes], instance: str) -> ServiceRecord:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if paths.record.is_file():
            record = read_private_model(paths.record, ServiceRecord)
            if record.instance_id == instance and service_verified(record):
                return record
        code = process.poll()
        if code is not None:
            if code == 17:
                raise WorkbenchError("WORKBENCH_PORT_UNAVAILABLE", "所选端口不可用，请换一个端口或使用自动选择。")
            raise WorkbenchError("WORKBENCH_START_FAILED", "工作台未能启动，原有服务和业务数据保持不变。")
        time.sleep(0.05)
    # Only this Popen handle is ours; no PID from a stale record is ever signalled.
    raise WorkbenchError("WORKBENCH_START_TIMEOUT", "工作台启动超时，已结束本次创建的进程。")


def start(*, port: int = 0, database: Path | None = None) -> WorkbenchStatus:
    paths = WorkbenchPaths.current()
    selected, zone = _database_selection(database)
    plan = LaunchPlan(instance_id=uuid4().hex, secret=SecretStr(secrets.token_urlsafe(32)), requested_port=port, customer_db=selected, timezone_name=zone)
    try:
        paths.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = paths.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022)):
            raise OSError("not a trusted directory")
    except OSError:
        raise WorkbenchError("WORKBENCH_DIRECTORY_UNAVAILABLE", "工作台运行目录不可用，请检查目录位置与权限。") from None
    try:
        with database_lock(paths.manager_lock):
            if paths.record.is_file():
                existing = read_private_model(paths.record, ServiceRecord)
                if service_verified(existing):
                    if existing.customer_db != selected:
                        raise WorkbenchError("WORKBENCH_DATABASE_CONFLICT", "工作台正在使用另一份客户库，请先停止后再切换。")
                    if port and port != existing.port:
                        raise WorkbenchError("WORKBENCH_ALREADY_RUNNING", "工作台已在其他端口运行，请先停止后再更换端口。")
                    return _public(existing)
            if not _service_free(paths):
                raise WorkbenchError("WORKBENCH_UNRESPONSIVE", "工作台进程仍持有运行锁，未重复启动或强制结束。")
            launch_path = paths.root / ("launch-" + plan.instance_id + ".json")
            write_private_model(launch_path, plan)
            try:
                process = _spawn(paths, launch_path)
                ready = False
                try:
                    record = _wait_started(paths, process, plan.instance_id)
                    ready = True
                finally:
                    if not ready and process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
            finally:
                launch_path.unlink(missing_ok=True)
            return _public(record)
    except MaintenanceError:
        raise WorkbenchError("WORKBENCH_BUSY", "工作台正在启动或停止，请稍后重试。") from None


def stop() -> WorkbenchStatus:
    paths = WorkbenchPaths.current()
    if not paths.record.is_file():
        return WorkbenchStatus(status=ServiceState.STOPPED)
    try:
        with database_lock(paths.manager_lock):
            if not paths.record.is_file():
                return WorkbenchStatus(status=ServiceState.STOPPED)
            record = read_private_model(paths.record, ServiceRecord)
            if not service_verified(record):
                return _public(record, ServiceState.UNVERIFIED)
            request_shutdown(record)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if _service_free(paths):
                    return WorkbenchStatus(status=ServiceState.STOPPED)
                time.sleep(0.05)
            raise WorkbenchError("WORKBENCH_STOP_TIMEOUT", "工作台尚未完成关闭；未强制结束其他进程。")
    except MaintenanceError:
        raise WorkbenchError("WORKBENCH_BUSY", "工作台正在启动或停止，请稍后重试。") from None


def open_workbench(*, port: int = 0, database: Path | None = None, launch_browser: bool = True) -> WorkbenchStatus:
    result = start(port=port, database=database)
    paths = WorkbenchPaths.current()
    record = read_private_model(paths.record, ServiceRecord)
    document = create_launch_document(paths, record)
    opened = webbrowser.open(document.as_uri(), new=2) if launch_browser else False
    return result.model_copy(update={"opened": opened, "launch_document": str(document)})
