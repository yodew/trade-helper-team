from __future__ import annotations

from pathlib import Path
from typing import Any

from .database import CustomerDatabase
from .email_service import create_send_plan, send_plan


def create_server() -> Any:
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("trade-helper")

    @server.tool()
    def customer_upsert(customer: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a foreign-trade customer using stable identifiers."""
        return CustomerDatabase().upsert(customer)

    @server.tool()
    def customer_search(filters: dict[str, Any], limit: int = 10, offset: int = 0) -> dict[str, Any]:
        """Search customers by identity, country, tags, stage, priority, source, product, or keyword."""
        return CustomerDatabase().search(filters, limit=limit, offset=offset)

    @server.tool()
    def customer_show(customer_id: int) -> dict[str, Any]:
        """Show one customer profile with tags and recent events."""
        return CustomerDatabase().get(customer_id)

    @server.tool()
    def customer_add_event(customer_id: int, event_type: str, content: str, event_at: str = "", next_follow_up_at: str = "") -> dict[str, Any]:
        """Record an inquiry, quotation, sample, follow-up, shipment, complaint, or other customer event."""
        return CustomerDatabase().add_event(customer_id, event_type, content, event_at or None, next_follow_up_at or None)

    @server.tool()
    def sample_email_preview(
        sample_dir: str,
        subject_template: str,
        body_template: str,
        customer_ids: list[int] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a safe ZIP and immutable personalized send plan without sending email."""
        return create_send_plan(
            sample_dir=Path(sample_dir),
            subject_template=subject_template,
            body_template=body_template,
            customer_ids=customer_ids,
            filters=filters,
        )

    @server.tool()
    def sample_email_send(plan_id: str, confirmation_token: str, smtp_config_path: str = "") -> dict[str, Any]:
        """Send a previously previewed plan after explicit user confirmation."""
        return send_plan(plan_id, confirmation_token, Path(smtp_config_path) if smtp_config_path else None)

    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
