"""Argument parsing and output boundaries for the legacy installer facade."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Callable

from install_errors import InstallFailure, InstallerArgumentParser
from install_status import InstallationResult

Execute = Callable[[argparse.Namespace], InstallationResult]
Failure = Callable[[BaseException, list[str] | None], InstallationResult]


def run_json(args: argparse.Namespace, execute: Execute, failure: Failure) -> int:
    """Run installation with all human and child-process logs redirected to stderr."""
    saved_stdout = os.dup(sys.stdout.fileno())
    sys.stdout.flush()
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    try:
        try:
            result = execute(args)
            exit_code = 1 if result["errors"] else 0
        except BaseException as exc:  # noqa: BROAD_EXCEPT_OK: final bootstrap boundary includes cancellation.
            if isinstance(exc, KeyboardInterrupt):
                result = failure(InstallFailure("INSTALL_CANCELLED", "安装已取消。", "install"), args.client)
            else:
                result = failure(exc, args.client)
            exit_code = 1
    finally:
        sys.stdout.flush()
        os.dup2(saved_stdout, sys.stdout.fileno())
        os.close(saved_stdout)
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return exit_code


def build_parser(clients: tuple[str, ...]) -> argparse.ArgumentParser:
    parser = InstallerArgumentParser(description="外贸助手一键安装器（中国大陆镜像优先）")
    parser.add_argument("--action", choices=("install", "status", "repair", "update", "uninstall"), default="install", help="安装、只读状态、修复、更新或保留数据卸载")
    parser.add_argument("--client", choices=clients, action="append", help="指定客户端；省略时自动检测")
    parser.add_argument("--all", action="store_true", help="配置全部五个客户端")
    parser.add_argument("--install-missing", action="store_true", help="允许安装 uv 和 Python 运行环境")
    parser.add_argument("--dry-run", action="store_true", help="只显示安装计划")
    parser.add_argument("--configure-email", action="store_true", help="安装后启动邮箱配置向导")
    parser.add_argument("--json", action="store_true", help="标准输出只返回机器可读的最终结果")
    return parser


def run_cli(argv: list[str] | None, clients: tuple[str, ...], execute: Execute, failure: Failure) -> None:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    json_requested = "--json" in raw_args
    try:
        args = build_parser(clients).parse_args(raw_args)
    except InstallFailure as exc:
        if json_requested:
            print(json.dumps(failure(exc), ensure_ascii=False, separators=(",", ":")))
            raise SystemExit(2) from exc
        print(exc.message, file=sys.stderr)
        raise SystemExit(2) from exc
    if args.json:
        raise SystemExit(run_json(args, execute, failure))
    try:
        result = execute(args)
        if result["errors"]:
            for issue in result["errors"]:
                print(issue.get("message", "检查未通过。"), file=sys.stderr)
            raise SystemExit(1)
    except InstallFailure as exc:
        raise SystemExit(exc.message) from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit("安装子进程执行失败，请保留上方错误信息后重试。") from exc
    except OSError as exc:
        raise SystemExit("安装无法读写所需文件或启动子进程，请检查目录权限后重试。") from exc
