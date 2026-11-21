"""Argument registration for the existing customer and email commands."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Literal


def _add_filters(parser: argparse.ArgumentParser) -> None:
    for key in ("name", "company", "email", "phone", "whatsapp", "country", "region", "city", "source", "stage", "priority", "product", "target-price", "quantity", "packaging", "certification", "payment-terms", "trade-terms", "destination-port", "notes", "query"):
        parser.add_argument("--" + key, dest=key.replace("-", "_"))
    parser.add_argument("--tag", action="append")


def register_business_commands(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    handlers: Mapping[Literal["customer", "email"], Callable[[argparse.Namespace], None]],
) -> None:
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
    event.add_argument("--expected-updated-at", default="")
    customer_commands.add_parser("list-tags")
    followups = customer_commands.add_parser("follow-ups")
    followups.add_argument("--view", choices=("all", "overdue", "today", "next7", "invalid"), default="all")
    followups.add_argument("--timezone")
    followups.add_argument("--limit", type=int, default=50)
    followups.add_argument("--offset", type=int, default=0)
    followups.add_argument("--json", action="store_true")
    customer.set_defaults(handler=handlers["customer"])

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
    email.set_defaults(handler=handlers["email"])
