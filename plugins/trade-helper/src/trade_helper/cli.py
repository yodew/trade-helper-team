from __future__ import annotations

import argparse
import json
import shutil
import site
import sys
from pathlib import Path
from typing import Any, Sequence

from .config import config_path, configured_path, ensure_workspace, load_config, write_smtp_template
from .database import CustomerDatabase, CustomerError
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


def command_healthcheck(_: argparse.Namespace) -> None:
    config = ensure_workspace()
    failures: list[str] = []
    print(f"[{'正常' if sys.version_info >= (3, 10) else '失败'}] Python {sys.version.split()[0]}")
    if sys.version_info < (3, 10):
        failures.append("Python 3.10+ is required")
    uv = shutil.which("uv")
    if not uv:
        home = Path.home()
        candidates = [
            Path(site.getuserbase()) / "bin" / "uv",
            Path(site.getuserbase()) / "Scripts" / "uv.exe",
            home / ".local" / "bin" / "uv",
            *sorted((home / "Library" / "Python").glob("*/bin/uv"), reverse=True),
            *sorted((home / "AppData" / "Roaming" / "Python").glob("Python*/Scripts/uv.exe"), reverse=True),
        ]
        uv = next((str(path) for path in candidates if path.is_file()), None)
    print(f"[{'正常' if uv else '提醒'}] uv：{uv or '未在 PATH 中找到（不影响已安装运行环境）'}")
    for key in ("workspace_dir", "outbox_dir", "logs_dir", "backups_dir"):
        path = Path(str(config[key])).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".trade-helper-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            failures.append(f"{key}: {exc}")
            print(f"[失败] {key}：{path}")
        else:
            print(f"[正常] {key}：{path}")
    database = CustomerDatabase()
    try:
        database.initialize()
    except Exception as exc:
        failures.append(f"database: {exc}")
        print(f"[失败] 客户数据库：{exc}")
    else:
        print(f"[正常] 客户数据库：{database.path}")
    smtp_path = configured_path("smtp_config")
    print(f"[{'正常' if smtp_path.exists() else '待配置'}] 发件邮箱：{smtp_path if smtp_path.exists() else '请运行 trade-helper configure email'}")
    if failures:
        raise SystemExit("Healthcheck failed: " + "; ".join(failures))
    print("环境检查完成，可以使用外贸助手。")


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
        print(_customer_summary(database.add_event(args.customer_id, args.type, args.content, args.event_at, args.next_follow_up_at), detailed=True))
    elif args.customer_command == "list-tags":
        database.initialize()
        with database.connect() as conn:
            rows = conn.execute("SELECT tag,COUNT(*) AS count FROM customer_tags GROUP BY lower(tag) ORDER BY tag COLLATE NOCASE").fetchall()
        print("Customer tags:")
        for row in rows:
            print(f"- {row['tag']} ({row['count']})")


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


def _add_filters(parser: argparse.ArgumentParser) -> None:
    for key in ("name", "company", "email", "phone", "whatsapp", "country", "region", "city", "source", "stage", "priority", "product", "target-price", "quantity", "packaging", "certification", "payment-terms", "trade-terms", "destination-port", "notes", "query"):
        parser.add_argument("--" + key, dest=key.replace("-", "_"))
    parser.add_argument("--tag", action="append")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trade-helper", description="Cross-client foreign trade assistant tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup").set_defaults(handler=command_setup)
    commands.add_parser("healthcheck").set_defaults(handler=command_healthcheck)
    configure = commands.add_parser("configure", help="配置外贸助手")
    configure_commands = configure.add_subparsers(dest="configure_command", required=True)
    configure_email_parser = configure_commands.add_parser("email", help="配置并测试发件邮箱")
    configure_email_parser.add_argument("--skip-test", action="store_true", help="只保存配置，不测试连接")
    configure.set_defaults(handler=command_configure)

    customer = commands.add_parser("customer")
    customer.add_argument("--db", type=Path)
    customer_commands = customer.add_subparsers(dest="customer_command", required=True)
    customer_commands.add_parser("init")
    upsert = customer_commands.add_parser("upsert")
    source = upsert.add_mutually_exclusive_group(required=True)
    source.add_argument("--data")
    source.add_argument("--file", type=Path)
    search = customer_commands.add_parser("search")
    _add_filters(search)
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--offset", type=int, default=0)
    show = customer_commands.add_parser("show")
    show.add_argument("--customer-id", type=int)
    _add_filters(show)
    event = customer_commands.add_parser("add-event")
    event.add_argument("--customer-id", type=int, required=True)
    event.add_argument("--type", required=True)
    event.add_argument("--content", required=True)
    event.add_argument("--event-at")
    event.add_argument("--next-follow-up-at")
    customer_commands.add_parser("list-tags")
    customer.set_defaults(handler=command_customer)

    email = commands.add_parser("email")
    email_commands = email.add_subparsers(dest="email_command", required=True)
    preview = email_commands.add_parser("preview")
    preview.add_argument("--sample-dir", type=Path, required=True)
    preview.add_argument("--out-dir", type=Path)
    preview.add_argument("--customer-db", type=Path)
    preview.add_argument("--customer-id", action="append")
    preview.add_argument("--include-all", action="store_true")
    subjects = preview.add_mutually_exclusive_group(required=True)
    subjects.add_argument("--subject-template")
    subjects.add_argument("--subject-template-file", type=Path)
    bodies = preview.add_mutually_exclusive_group(required=True)
    bodies.add_argument("--body-template")
    bodies.add_argument("--body-template-file", type=Path)
    _add_filters(preview)
    revise = email_commands.add_parser("revise")
    revise.add_argument("--plan-id", required=True)
    revise.add_argument("--customer-db", type=Path)
    revise.add_argument("--subject-template")
    revised_bodies = revise.add_mutually_exclusive_group(required=True)
    revised_bodies.add_argument("--body-template")
    revised_bodies.add_argument("--body-template-file", type=Path)
    send = email_commands.add_parser("send")
    send.add_argument("--plan-id", required=True)
    send.add_argument("--confirmation-token", required=True)
    send.add_argument("--smtp-config", type=Path)
    send.add_argument("--customer-db", type=Path)
    email.set_defaults(handler=command_email)
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        args.handler(args)
    except (CustomerError, EmailPlanError, ValueError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
