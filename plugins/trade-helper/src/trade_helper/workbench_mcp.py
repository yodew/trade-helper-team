"""MCP lifecycle entry points reuse the owned local service manager."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from anyio.to_thread import run_sync
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ValidationError
from typing_extensions import assert_never

from . import workbench_manager
from .workbench_models import FrozenModel, ServiceState, WorkbenchError, WorkbenchStatus


class LifecycleIssue(FrozenModel):
    code: str
    message: str


class LifecycleFailure(FrozenModel):
    status: Literal["failed"] = "failed"
    errors: tuple[LifecycleIssue, ...]


def _failure(code: str, message: str) -> CallToolResult:
    payload = LifecycleFailure(errors=(LifecycleIssue(code=code, message=message),))
    return CallToolResult(content=[TextContent(type="text", text=message)], structuredContent=payload.model_dump(mode="json"), isError=True)


async def _execute(action: Callable[[], WorkbenchStatus]) -> CallToolResult:
    try:
        result = await run_sync(action)
    except WorkbenchError as exc:
        return _failure(exc.code, str(exc))
    except (OSError, ValidationError):
        return _failure("WORKBENCH_OPERATION_FAILED", "工作台操作未完成，已保留原状态。")
    match result.status:
        case ServiceState.RUNNING:
            message = "工作台服务正在运行：" + result.url
            if result.launch_document and not result.opened:
                message += "\n请在本机浏览器打开[工作台入口](<" + result.launch_document + ">)。入口90秒内有效，过期请重新打开。"
        case ServiceState.STOPPED:
            message = "工作台已停止；客户资料和设置已保留。"
        case ServiceState.UNVERIFIED:
            message = "无法确认现有服务属于本插件，未发送停止指令。请保留原状态并检查运行环境。"
        case unexpected:
            assert_never(unexpected)
    return CallToolResult(content=[TextContent(type="text", text=message)], structuredContent=result.model_dump(mode="json"))


def register_workbench(server: FastMCP) -> None:
    """Add lifecycle tools without changing legacy customer, email or card tools."""

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False))
    async def workbench_open(launch_browser: bool = True) -> CallToolResult:
        """Open the local Trade Helper workbench; start it if needed, preserving customer data. Set launch_browser=false to return a private local entry file for manual opening. Does not initialize or migrate the customer database."""
        return await _execute(lambda: workbench_manager.open_workbench(launch_browser=launch_browser))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def workbench_status() -> CallToolResult:
        """Read the owned workbench service status without starting it or creating workspace files."""
        return await _execute(workbench_manager.status)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False))
    async def workbench_stop() -> CallToolResult:
        """Stop only a verified Trade Helper workbench service. Keep customer records, settings, backups and the MCP server."""
        return await _execute(workbench_manager.stop)
