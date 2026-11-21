from __future__ import annotations

from typing import Any

from .card_app import register_customer_card
from .customer_list_app import register_customer_list
from .database import CustomerDatabase
from .email_card_app import register_email_preview_card
from .lead_research import register_lead_research
from .workbench_mcp import register_workbench


def create_server() -> Any:
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("trade-helper")
    database = CustomerDatabase()
    register_customer_card(server, database)
    register_customer_list(server, database)
    register_email_preview_card(server, database)
    register_lead_research(server)
    register_workbench(server)

    @server.tool()
    def customer_upsert(customer: dict[str, Any]) -> dict[str, Any]:
        """Insert or update a foreign-trade customer using stable identifiers."""
        return database.upsert(customer)

    @server.tool()
    def customer_search(filters: dict[str, Any], limit: int = 10, offset: int = 0) -> dict[str, Any]:
        """Search customers by identity, country, tags, stage, priority, source, product, or keyword."""
        return database.search(filters, limit=limit, offset=offset)

    return server


def main() -> None:
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
