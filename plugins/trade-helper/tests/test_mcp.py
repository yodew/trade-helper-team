from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]


class MCPServerTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_server_starts_and_lists_trade_tools(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.list_tools()
        names = {tool.name for tool in result.tools}
        self.assertEqual(
            {
                "customer_upsert",
                "customer_search",
                "customer_show",
                "customer_add_event",
                "sample_email_preview",
                "sample_email_send",
            },
            names,
        )
