"""Required MCP installation contracts, including legacy card bindings."""

from __future__ import annotations

from typing import Final

from .card_app import CARD_URI
from .customer_list_app import CUSTOMER_LIST_URI
from .email_card_app import EMAIL_PREVIEW_URI


EXPECTED_TOOLS: Final = frozenset({
    "customer_upsert",
    "customer_search",
    "customer_show",
    "customer_update",
    "customer_add_event",
    "show_customer_card",
    "refresh_customer_card",
    "show_customer_list",
    "refresh_customer_list",
    "sample_email_preview",
    "sample_email_revise",
    "sample_email_get_preview",
    "sample_email_send",
    "lead_rank_candidates",
    "workbench_open",
    "workbench_status",
    "workbench_stop",
})
TOOL_RESOURCES: Final = {
    "customer_show": CARD_URI,
    "show_customer_card": CARD_URI,
    "refresh_customer_card": CARD_URI,
    "show_customer_list": CUSTOMER_LIST_URI,
    "refresh_customer_list": CUSTOMER_LIST_URI,
    "sample_email_preview": EMAIL_PREVIEW_URI,
    "sample_email_revise": EMAIL_PREVIEW_URI,
    "sample_email_get_preview": EMAIL_PREVIEW_URI,
    "sample_email_send": EMAIL_PREVIEW_URI,
}
APP_CALLABLE_TOOLS: Final = frozenset({
    "customer_update",
    "customer_add_event",
    "show_customer_card",
    "refresh_customer_card",
    "show_customer_list",
    "refresh_customer_list",
    "sample_email_revise",
    "sample_email_get_preview",
    "sample_email_send",
})
