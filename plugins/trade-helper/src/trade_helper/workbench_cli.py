"""CLI lifecycle transport; public output excludes service and browser capabilities."""

from __future__ import annotations

import argparse
import json
import sys
from enum import Enum
from pathlib import Path

from pydantic import ValidationError
from typing_extensions import assert_never

from .workbench_models import ServiceState, WorkbenchError, WorkbenchStatus


class WorkbenchOperation(str, Enum):
    START = "start"
    OPEN = "open"
    STATUS = "status"
    STOP = "stop"


def _execute(args: argparse.Namespace) -> WorkbenchStatus:
    from . import workbench_manager as manager

    operation = WorkbenchOperation(args.workbench_command)
    match operation:
        case WorkbenchOperation.START:
            return manager.start(port=args.port, database=args.db)
        case WorkbenchOperation.OPEN:
            return manager.open_workbench(port=args.port, database=args.db, launch_browser=not args.no_browser)
        case WorkbenchOperation.STATUS:
            return manager.status()
        case WorkbenchOperation.STOP:
            return manager.stop()
        case unexpected:
            assert_never(unexpected)


def command_workbench(args: argparse.Namespace) -> None:
    try:
        result = _execute(args)
    except (WorkbenchError, OSError, ValidationError) as exc:
        match exc:
            case WorkbenchError():
                code, message = exc.code, str(exc)
            case OSError() | ValidationError():
                code, message = "WORKBENCH_OPERATION_FAILED", "工作台操作未完成，已保留原状态。"
            case unexpected:
                assert_never(unexpected)
        if args.json:
            print(json.dumps({"status": "failed", "errors": [{"code": code, "message": message}]}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1) from None
    if args.json:
        print(result.model_dump_json())
        return
    match result.status:
        case ServiceState.RUNNING:
            print("工作台服务就绪：" + result.url)
            if result.launch_document and not result.opened:
                print("本机会话入口：" + result.launch_document)
        case ServiceState.STOPPED:
            print("工作台已停止。")
        case ServiceState.UNVERIFIED:
            print("无法确认现有端口属于本插件，未发送停止指令。")
        case unexpected:
            assert_never(unexpected)


def _start_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--port", type=int, default=0, help="默认自动选择本机空闲端口")
    parser.add_argument("--db", type=Path, help="明确选择客户库，不修改全局配置")


def register_workbench_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    workbench = commands.add_parser("workbench", help="启动、打开、检查或停止本机工作台")
    operations = workbench.add_subparsers(dest="workbench_command", required=True)
    for operation in WorkbenchOperation:
        parser = operations.add_parser(operation.value)
        parser.add_argument("--json", action="store_true", help="返回不含会话凭据的结构化状态")
        match operation:
            case WorkbenchOperation.START:
                _start_options(parser)
            case WorkbenchOperation.OPEN:
                _start_options(parser)
                parser.add_argument("--no-browser", action="store_true", help="只生成私有本机入口，供无界面环境使用")
            case WorkbenchOperation.STATUS | WorkbenchOperation.STOP:
                pass
            case unexpected:
                assert_never(unexpected)
        parser.set_defaults(handler=command_workbench)
