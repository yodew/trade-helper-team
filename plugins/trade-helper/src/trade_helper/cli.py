from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .cli_arguments import register_business_commands
from .maintenance_cli import register_data_commands
from .workbench_cli import register_workbench_commands
from .lead_workflow_cli import register_lead_commands
from .customer_followups import FollowUpQuery, FollowUpView, select_followups
from .healthcheck import healthcheck_result
from .config import config_path, ensure_workspace, write_smtp_template
from .database import CustomerDatabase, CustomerError
from .diagnostics import run_diagnostics
from .email_service import EmailPlanError, create_send_plan, revise_send_plan, send_plan
from .smtp_setup import configure_email


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _customer_summary(customer: dict[str, Any], detailed: bool = False) -> str:
    lines = [
        f"#{customer['id']} {customer.get('name') or 'Unnamed contact'} | {customer.get('company') or 'Company not recorded'} | {customer.get('country') or 'Country not recorded'}",
        "Contact: " + " / ".join(str(value) for value in (customer.get("email"), customer.get("whatsapp"), customer.get("phone")) if value),
        "Tags: " + (", ".join(customer.get("tags", [])) or "not recorded"),
        f"Stage: {customer.get('stage') or 'not recorded'} | Priority: {customer.get('priority') or 'not recorded'} | Source: {customer.get('source') or 'not recorded'}",
        f"Interested products: {customer.get('interested_products') or 'not recorded'}",
        f"Next follow-up: {customer.get('next_follow_up_at') or 'not recorded'}",
    ]
    if detailed:
        lines.extend([
            f"Packaging: {customer.get('packaging_requirements') or 'not recorded'}",
            f"Certification: {customer.get('certification_requirements') or 'not recorded'}",
            f"Payment terms: {customer.get('payment_terms') or 'not recorded'}",
            f"Trade terms: {customer.get('trade_terms') or 'not recorded'}",
            f"Destination port: {customer.get('destination_port') or 'not recorded'}",
            f"Target price: {customer.get('target_price') or 'not recorded'}",
            f"Quantity: {customer.get('quantity') or 'not recorded'}",
            "Recent events:",
        ])
        events = customer.get("events", [])
        lines.extend(
            [f"- {event['event_at']} {event['event_type']}: {event['content']}" for event in events]
            or ["- none recorded"]
        )
        lines.extend(["Notes:", str(customer.get("notes") or "not recorded")])
    return "\n".join(lines)


def _parse_json_object(text: str) -> dict[str, Any]:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value


def _customer_filters(args: argparse.Namespace) -> dict[str, Any]:
    keys = (
        "name", "company", "email", "phone", "whatsapp", "country", "region", "city", "source",
        "stage", "priority", "product", "target_price", "quantity", "packaging", "certification",
        "payment_terms", "trade_terms", "destination_port", "notes", "query",
    )
    result = {key: getattr(args, key, None) for key in keys if getattr(args, key, None) not in (None, "")}
    if getattr(args, "tag", None):
        result["tags"] = args.tag
    return result


def command_setup(_: argparse.Namespace) -> None:
    config = ensure_workspace()
    database = CustomerDatabase(Path(str(config["customer_db"])))
    database.initialize()
    smtp_template = write_smtp_template()
    print("外贸助手工作目录已初始化。")
    print(f"工作目录：{config['workspace_dir']}")
    print(f"统一配置：{config_path()}")
    print(f"客户数据库：{database.path}")
    print(f"邮箱配置示例：{smtp_template}")


def command_configure(args: argparse.Namespace) -> None:
    if args.configure_command == "email":
        configure_email(test_connection=not args.skip_test)


def command_healthcheck(args: argparse.Namespace) -> None:
    try:
        result = healthcheck_result()
    except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: CLI boundary emits only a sanitized error.
        result = {
            "status": "failed",
            "version": __version__,
            "clients": [],
            "runtime": {"status": "not_checked", "python_version": sys.version.split()[0], "uv_available": False},
            "registration": {},
            "verification": {"status": "failed", "checks": {}, "paths": {}},
            "warnings": [],
            "errors": [{
                "code": "HEALTHCHECK_UNEXPECTED_ERROR",
                "message": "环境检查发生未预期错误，请重新运行修复。",
                "stage": "healthcheck",
            }],
            "next_action": "repair",
        }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    else:
        checks = result["verification"].get("checks", {})
        paths = result["verification"].get("paths", {})
        print(f"[{'正常' if checks.get('python') else '失败'}] Python {result['runtime']['python_version']}")
        print(f"[{'正常' if result['runtime']['uv_available'] else '提醒'}] uv：{'已找到' if result['runtime']['uv_available'] else '未找到（不影响已安装运行环境）'}")
        for key in ("workspace_dir", "outbox_dir", "logs_dir", "backups_dir"):
            print(f"[{'正常' if checks.get(key) else '失败'}] {key}：{paths.get(key, '未知')}")
        print(f"[{'正常' if checks.get('database') else '失败'}] 客户数据库：{paths.get('customer_db', '未知')}")
        print(f"[{'正常' if checks.get('email_configured') else '待配置'}] 发件邮箱：{paths.get('smtp_config', '请运行 trade-helper configure email')}")
        for error in result["errors"]:
            print(f"[错误] {error['code']}：{error['message']}")
        if not result["errors"]:
            print("环境检查完成，可以使用外贸助手。")
    if result["errors"]:
        raise SystemExit(1)


def command_customer(args: argparse.Namespace) -> None:
    database = CustomerDatabase(args.db)
    if args.customer_command == "init":
        database.initialize()
        print(f"Customer database ready: {database.path}")
    elif args.customer_command == "upsert":
        data = _parse_json_object(args.data) if args.data else _parse_json_object(args.file.read_text(encoding="utf-8"))
        result = database.upsert(data)
        print(f"Customer {result['action']}: #{result['customer_id']}")
        print(_customer_summary(result["customer"], detailed=True))
        if result["changed_fields"]:
            print("Changed fields: " + ", ".join(result["changed_fields"]))
        if result["tags_added"]:
            print("Tags added: " + ", ".join(result["tags_added"]))
    elif args.customer_command == "search":
        result = database.search(_customer_filters(args), args.limit, args.offset)
        print(f"Found {result['total']} customer{'s' if result['total'] != 1 else ''}")
        for index, customer in enumerate(result["customers"], start=args.offset + 1):
            print("")
            print(f"{index}. " + _customer_summary(customer))
        if result["offset"] + len(result["customers"]) < result["total"]:
            print(f"\nMore results available after offset {result['offset'] + len(result['customers'])}.")
    elif args.customer_command == "show":
        if args.customer_id:
            customer = database.get(args.customer_id)
        else:
            result = database.search(_customer_filters(args), limit=2)
            if result["total"] != 1:
                raise CustomerError(f"Expected one customer, found {result['total']}. Use a customer ID.")
            customer = result["customers"][0]
        print(_customer_summary(customer, detailed=True))
    elif args.customer_command == "add-event":
        print(_customer_summary(database.add_event(args.customer_id, args.type, args.content, args.event_at, args.next_follow_up_at, expected_updated_at=args.expected_updated_at), detailed=True))
    elif args.customer_command == "list-tags":
        with database.connect(read_only=True) as conn:
            rows = conn.execute("SELECT tag,COUNT(*) AS count FROM customer_tags GROUP BY lower(tag) ORDER BY tag COLLATE NOCASE").fetchall()
        print("Customer tags:")
        for row in rows:
            print(f"- {row['tag']} ({row['count']})")
    elif args.customer_command == "follow-ups":
        query = FollowUpQuery(FollowUpView(args.view), datetime.now(timezone.utc), args.timezone or database.timezone_name, args.limit, args.offset)
        with database.connect(read_only=True) as connection:
            selection = select_followups(connection, query)
        if args.json:
            print(json.dumps(asdict(selection), ensure_ascii=False))
        else:
            print(f"跟进事项：{selection.total}；逾期 {selection.summary.overdue}，今日 {selection.summary.today}，未来7天 {selection.summary.next7}，日期待处理 {selection.summary.invalid}")
            for customer_id in selection.customer_ids:
                print(_customer_summary(database.get(customer_id)))


def command_email(args: argparse.Namespace) -> None:
    if args.email_command == "preview":
        subject = args.subject_template or args.subject_template_file.read_text(encoding="utf-8").strip()
        body = args.body_template or args.body_template_file.read_text(encoding="utf-8")
        ids = []
        for value in args.customer_id or []:
            ids.extend(int(part.strip()) for part in value.split(",") if part.strip())
        plan = create_send_plan(
            sample_dir=args.sample_dir,
            subject_template=subject,
            body_template=body,
            customer_ids=ids or None,
            filters=_customer_filters(args) if not ids else None,
            customer_db=args.customer_db,
            out_dir=args.out_dir,
            include_all=args.include_all,
        )
        print("Mode: preview")
        print(f"Plan ID: {plan['plan_id']}")
        print(f"Plan hash: {plan['plan_hash']}")
        print(f"Confirmation token: {plan['confirmation_token']}")
        print(f"Expires at: {plan['expires_at']}")
        print(f"Image attachments: {plan['attachment']['file_count']} ({plan['attachment']['total_bytes']} bytes)")
        for name in plan["attachment"]["files"]:
            print(f"- {name}")
        print(f"Recipients ready: {len(plan['messages'])}")
        for index, message in enumerate(plan["messages"], start=1):
            print(f"\n{index}. #{message['customer_id']} {message.get('name') or 'Unnamed'} | {message.get('company') or 'No company'} | {message['email']}")
            print(f"   Subject: {message['subject']}")
            body_preview = message["body"] if len(plan["messages"]) == 1 else " ".join(message["body"].split())[:220]
            print(f"   Body preview: {body_preview}")
        print("\nNo email has been sent. Sending requires both the Plan ID and confirmation token shown above.")
    elif args.email_command == "revise":
        body = args.body_template or args.body_template_file.read_text(encoding="utf-8")
        subject = args.subject_template
        plan = revise_send_plan(args.plan_id, body_template=body, subject_template=subject, customer_db=args.customer_db)
        print("Mode: revised preview")
        print(f"Plan ID: {plan['plan_id']}")
        print(f"Plan hash: {plan['plan_hash']}")
        print(f"Confirmation token: {plan['confirmation_token']}")
        for message in plan["messages"]:
            print(f"\n{message['email']} | {message['subject']}")
            print(message["body"])
        print("\nThe previous confirmation token is no longer valid. No email has been sent.")
    elif args.email_command == "send":
        print(_json(send_plan(args.plan_id, args.confirmation_token, args.smtp_config, args.customer_db)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trade-helper", description="Cross-client foreign trade assistant tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").set_defaults(handler=command_setup)
    healthcheck = commands.add_parser("healthcheck")
    healthcheck.add_argument("--json", action="store_true", help="标准输出只返回机器可读结果")
    healthcheck.set_defaults(handler=command_healthcheck)
    diagnostics = commands.add_parser("diagnostics", help="生成不含业务资料和密钥的诊断包")
    diagnostics.add_argument("--output", type=Path, required=True, help="写入新的 ZIP 文件")
    diagnostics.add_argument("--json", action="store_true", help="返回结构化结果")
    diagnostics.set_defaults(handler=run_diagnostics)
    configure = commands.add_parser("configure", help="配置外贸助手")
    configure_commands = configure.add_subparsers(dest="configure_command", required=True)
    configure_email_parser = configure_commands.add_parser("email", help="配置并测试发件邮箱")
    configure_email_parser.add_argument("--skip-test", action="store_true", help="只保存配置，不测试连接")
    configure.set_defaults(handler=command_configure)

    register_business_commands(commands, {"customer": command_customer, "email": command_email})
    register_data_commands(commands)
    register_workbench_commands(commands)
    register_lead_commands(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        args.handler(args)
    except (CustomerError, EmailPlanError, ValueError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
