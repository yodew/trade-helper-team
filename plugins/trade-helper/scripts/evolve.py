#!/usr/bin/env python3
"""Generate user-confirmed evolution proposals for Trade Helper."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from trade_helper_config import ensure_workspace


def classify_request(text: str) -> tuple[str, str]:
    lowered = text.lower()
    if any(word in lowered for word in ["api", "smtp", "database", "sqlite", "csv", "excel", "send", "import", "export", "zip"]):
        return "tool", "The request needs deterministic file, database, email, or integration behavior."
    if any(word in lowered for word in ["template", "email wording", "话术", "邮件", "流程", "规则", "判断"]):
        return "skill", "The request mainly changes workflow guidance, templates, or domain reasoning."
    if any(word in lowered for word in ["gmail", "outlook", "crm", "whatsapp", "drive", "google", "mcp"]):
        return "plugin", "The request likely needs external integration, authentication, or a new plugin capability."
    return "review", "The request needs review before choosing Skill, script tool, or plugin-level integration."


def propose(request: str) -> str:
    config = ensure_workspace()
    kind, reason = classify_request(request)
    lines = [
        "# Trade Helper Evolution Proposal",
        "",
        f"Created at: {datetime.now().replace(microsecond=0).isoformat(sep=' ')}",
        f"Request: {request}",
        "",
        f"Recommended integration type: {kind}",
        f"Reason: {reason}",
        "",
        "User confirmation required before implementation.",
        "",
        "Pre-implementation checklist:",
        "- List files to modify.",
        "- State whether customer data or SMTP config is affected.",
        "- Back up the customer database before schema changes.",
        "- Run healthcheck and targeted tests after implementation.",
        "- Summarize rollback steps.",
        "",
        "Suggested next action:",
        "Ask the user to approve, reject, or revise this proposal.",
    ]
    proposals_dir = Path(config["workspace_dir"]).expanduser() / "proposals"
    proposals_dir.mkdir(parents=True, exist_ok=True)
    output = proposals_dir / f"proposal-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"Evolution proposal written: {output}\n\n" + "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Trade Helper evolution proposal.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    propose_parser = subparsers.add_parser("propose")
    propose_parser.add_argument("--request", required=True)
    args = parser.parse_args()

    if args.command == "propose":
        print(propose(args.request))


if __name__ == "__main__":
    main()
