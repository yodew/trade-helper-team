"""CLI transport for explicit backup, restore, and migration workflows."""

from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import asdict
from enum import Enum
from pathlib import Path
from typing import Literal

from typing_extensions import assert_never

from .config import configured_path
from .database_values import CustomerError
from .maintenance import BackupRecord, MigrationResult, RestorePreview, RestoreResult


class DataOperation(str, Enum):
    BACKUP = "backup"
    VERIFY = "verify"
    RESTORE_PREVIEW = "restore-preview"
    RESTORE = "restore"
    MIGRATE = "migrate"


DataStatus = Literal["created", "verified", "previewed", "restored", "migrated", "unchanged"]


def _execute(args: argparse.Namespace) -> tuple[DataStatus, BackupRecord | MigrationResult | RestorePreview | RestoreResult]:
    from .maintenance import (
        RestoreRequest, create_backup, inspect_backup, migrate_database, preview_restore, restore_database,
    )

    operation = DataOperation(args.data_command)
    match operation:
        case DataOperation.VERIFY:
            return "verified", inspect_backup(args.backup)
        case DataOperation.BACKUP:
            return "created", create_backup(args.db or configured_path("customer_db"), args.backups_dir or configured_path("backups_dir"))
        case DataOperation.RESTORE_PREVIEW:
            return "previewed", preview_restore(args.db or configured_path("customer_db"), args.backup)
        case DataOperation.RESTORE:
            request = RestoreRequest(
                database_path=args.db or configured_path("customer_db"), backup_path=args.backup,
                confirmation_token=args.confirm, backups_dir=args.backups_dir or configured_path("backups_dir"),
            )
            return "restored", restore_database(request)
        case DataOperation.MIGRATE:
            result = migrate_database(args.db or configured_path("customer_db"), args.backups_dir or configured_path("backups_dir"))
            return result.status, result
        case unexpected:
            assert_never(unexpected)


def command_data(args: argparse.Namespace) -> None:
    try:
        status, record = _execute(args)
    except (CustomerError, OSError, sqlite3.DatabaseError, ValueError) as exc:
        if args.json:
            print(json.dumps({
                "status": "failed", "operation": args.data_command,
                "errors": [{"code": str(getattr(exc, "code", "DATA_OPERATION_FAILED")), "message": str(exc)}],
            }, ensure_ascii=False))
        else:
            print(f"数据操作失败：{exc}")
        raise SystemExit(1) from exc
    if args.json:
        # Declared record fields contain only JSON primitives, tuples, and Paths.
        print(json.dumps({"status": status, "operation": args.data_command, "result": asdict(record)}, ensure_ascii=False, default=str))
    else:
        messages: dict[DataStatus, str] = {
            "created": "已创建并验证客户数据库备份。", "verified": "备份校验通过。",
            "previewed": "恢复预览已准备好，请审阅影响并明确确认后再恢复；尚未修改客户资料。",
            "restored": "客户数据库已恢复，恢复前的状态已另行备份。",
            "migrated": "数据迁移完成，原始状态已备份。", "unchanged": "数据库已是当前兼容版本，无需迁移。",
        }
        print(messages[status])
        match record:
            case RestorePreview():
                current = {item.table: item.rows for item in record.current_counts}
                restored = {item.table: item.rows for item in record.backup.counts}
                labels = {
                    "customers": "客户", "customer_tags": "标签", "customer_events": "跟进记录",
                    "send_plans": "邮件预览", "email_deliveries": "投递记录", "trade_helper_migrations": "迁移记录",
                }
                for table in sorted(current.keys() | restored.keys()):
                    print(f"{labels.get(table, '扩展数据（' + table + '）')}：当前 {current.get(table, 0)} → 恢复后 {restored.get(table, 0)}")
            case BackupRecord():
                print(f"备份文件：{record.path}")
            case RestoreResult():
                print(f"恢复前安全备份：{record.safety_backup.path}")
            case MigrationResult():
                if record.backup is not None:
                    print(f"迁移前备份：{record.backup.path}")
            case unexpected:
                assert_never(unexpected)


def register_data_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    data = commands.add_parser("data", help="备份、校验、预览恢复和显式迁移客户数据")
    operations = data.add_subparsers(dest="data_command", required=True)
    for operation in DataOperation:
        parser = operations.add_parser(operation.value)
        parser.add_argument("--json", action="store_true", help="返回结构化结果，供 Agent 内部处理")
        match operation:
            case DataOperation.VERIFY:
                parser.add_argument("--backup", type=Path, required=True)
            case DataOperation.RESTORE_PREVIEW:
                parser.add_argument("--db", type=Path)
                parser.add_argument("--backup", type=Path, required=True)
            case DataOperation.RESTORE:
                parser.add_argument("--db", type=Path)
                parser.add_argument("--backup", type=Path, required=True)
                parser.add_argument("--backups-dir", type=Path)
                parser.add_argument("--confirm", default="", help="当前恢复预览的确认摘要")
            case DataOperation.BACKUP | DataOperation.MIGRATE:
                parser.add_argument("--db", type=Path)
                parser.add_argument("--backups-dir", type=Path)
            case unexpected:
                assert_never(unexpected)
        parser.set_defaults(handler=command_data)
