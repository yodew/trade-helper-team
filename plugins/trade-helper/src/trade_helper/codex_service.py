"""Lazy assistant lifecycle and owned-thread workflows, separate from customer storage."""
from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import final

import anyio
from anyio.abc import TaskGroup
from anyio.to_thread import run_sync
from pydantic import ValidationError
from typing_extensions import assert_never

from . import __version__
from .codex_launch import PROFILE, AssistantPaths, CodexLaunch
from .codex_models import AccountResult, ApprovalDecision, AssistantState, AssistantView, CodexError, InitializeResult, PromptInput, ThreadResult, TurnResult
from .codex_rpc import CodexRpc, RpcHooks
from .codex_session import AssistantSession
from .codex_store import SessionStore


@final
class AssistantService:
    """Serialize user actions while the owned RPC reader projects concurrent events."""
    def __init__(self, launch: CodexLaunch) -> None:
        self.launch = launch
        self.session = AssistantSession(launch.installed)
        self.store = SessionStore(launch.paths)
        self.group: TaskGroup | None = None
        self.lock = anyio.Lock()

    @classmethod
    def current(cls, database: Path) -> AssistantService:
        return cls(CodexLaunch.discover(AssistantPaths.current(database)))

    @asynccontextmanager
    async def lifespan(self) -> AsyncGenerator[None]:
        async with anyio.create_task_group() as group:
            self.group = group
            try:
                yield
            finally:
                if self.session.rpc is not None:
                    await self.session.rpc.close()
                group.cancel_scope.cancel()
                self.group = None

    def view(self) -> AssistantView:
        candidate = self.launch if self.launch.prefix else CodexLaunch.discover(self.launch.paths)
        result = self.session.view().model_copy(update={"installed": candidate.installed})
        return result.model_copy(update={"login_directory": str(self.launch.paths.codex_home)}) if result.state == AssistantState.NEEDS_LOGIN else result

    async def _guard(self, action: Callable[[], Awaitable[None]]) -> AssistantView:
        async with self.lock:
            try:
                await action()
            except (ValidationError, OSError):
                failure = CodexError("CODEX_PROTOCOL_INVALID", "Codex 数据或助手私有文件不可用，已保留原资料。")
                await self._failed(failure)
                raise failure from None
            except CodexError as failure:
                if failure.code not in {"CODEX_BUSY", "CODEX_APPROVAL_EXPIRED", "CODEX_NOT_READY"}:
                    await self._failed(failure)
                raise
            return self.view()

    async def _failed(self, failure: CodexError) -> None:
        if self.session.rpc is not None:
            await self.session.rpc.close()
        state = AssistantState.INCOMPATIBLE if failure.code in {"CODEX_INCOMPATIBLE", "CODEX_PROTOCOL_INVALID"} else AssistantState.ERROR
        if failure.code == "CODEX_NOT_INSTALLED":
            state = AssistantState.UNAVAILABLE
        self.session.notice(state, str(failure))

    async def connect(self) -> AssistantView:
        return await self._guard(self._connect)

    async def _connect(self) -> None:
        if self.session.state in {AssistantState.RUNNING, AssistantState.APPROVAL, AssistantState.CANCELLING}:
            raise CodexError("CODEX_BUSY", "助手仍在处理当前任务，请先等待或取消。")
        if self.group is None:
            raise CodexError("CODEX_UNAVAILABLE", "助手服务尚未准备好。")
        if self.session.rpc is not None:
            await self.session.rpc.close()
        if not self.launch.prefix:
            self.launch = CodexLaunch.discover(self.launch.paths)
        self.session.version = await self.launch.version()
        rpc = CodexRpc(self.launch, RpcHooks(self.session.receive, self.session.disconnected))
        self.session.rpc = rpc
        await rpc.start(self.group)
        _ = InitializeResult.model_validate(await rpc.call("initialize", {"clientInfo": {"name": "trade_helper_workbench", "title": "Trade Helper", "version": __version__}, "capabilities": {"experimentalApi": True}}))
        await rpc.send({"method": "initialized"})
        account = AccountResult.model_validate(await rpc.call("account/read", {"refreshToken": False}))
        if account.requiresOpenaiAuth and account.account is None:
            self.session.notice(AssistantState.NEEDS_LOGIN, "请先为工作台专用 Codex 目录完成登录，再重新连接。客户与跟进功能仍可使用。")
        else:
            self.session.notice(AssistantState.READY, "已连接。仅处理你发送的内容，不会自动附加客户资料。")

    async def _thread(self) -> None:
        rpc = self.session.connection()
        binding = await run_sync(self.store.load)
        params = {"cwd": str(self.launch.paths.cwd), "permissions": PROFILE, "approvalPolicy": "on-request"}
        if binding is None:
            result = ThreadResult.model_validate(await rpc.call("thread/start", {**params, "serviceName": "trade_helper_workbench"}))
            if result.activePermissionProfile.id != PROFILE:
                raise CodexError("CODEX_INCOMPATIBLE", "Codex 未采用工作台只读权限，已停止助手连接。")
            await run_sync(self.store.bind, result.thread.id)
        else:
            result = ThreadResult.model_validate(await rpc.call("thread/resume", {**params, "threadId": binding.thread_id, "excludeTurns": True}))
            if result.thread.id != binding.thread_id or result.activePermissionProfile.id != PROFILE:
                raise CodexError("CODEX_SESSION_INVALID", "Codex 返回的会话或权限与工作台映射不一致。")
        if result.thread.status.type not in {"idle", "notLoaded"}:
            raise CodexError("CODEX_SESSION_BUSY", "已有对话尚未空闲，请稍后重新连接核实，未重发输入。")
        self.session.thread_id = result.thread.id

    async def send(self, prompt: PromptInput) -> AssistantView:
        async def action() -> None:
            if self.session.state != AssistantState.READY:
                raise CodexError("CODEX_NOT_READY", "请先连接并完成登录，或等待当前任务结束。")
            await self._thread()
            self.session.turn_id = ""
            self.session.item_ids.clear()
            _ = self.session.append("user", prompt.text)
            self.session.notice(AssistantState.RUNNING, "正在等待 Codex 回复…")
            result = TurnResult.model_validate(await self.session.connection().call("turn/start", {"threadId": self.session.thread_id, "input": [{"type": "text", "text": prompt.text}], "permissions": PROFILE, "approvalPolicy": "on-request"}))
            if self.session.turn_id and self.session.turn_id != result.turn.id:
                raise CodexError("CODEX_PROTOCOL_INVALID", "Codex 任务标识不一致，未自动重试。")
            self.session.turn_id = result.turn.id
            if result.turn.status != "inProgress":
                self.session.approvals.clear()
                self.session.notice(AssistantState.READY, "本次任务已结束，请核对回复。")
        return await self._guard(action)

    async def cancel(self) -> AssistantView:
        return await self._guard(self._cancel)

    async def _cancel(self) -> None:
        if self.session.state not in {AssistantState.RUNNING, AssistantState.APPROVAL} or not self.session.turn_id:
            raise CodexError("CODEX_NOT_READY", "当前没有可取消的已确认任务。")
        _ = await self.session.connection().call("turn/interrupt", {"threadId": self.session.thread_id, "turnId": self.session.turn_id})
        if self.session.state != AssistantState.READY:
            self.session.notice(AssistantState.CANCELLING, "已请求取消，正在等待 Codex 确认。")

    async def decide(self, decision: ApprovalDecision) -> AssistantView:
        async def action() -> None:
            pending = self.session.approvals.pop(decision.id, None)
            if pending is None:
                raise CodexError("CODEX_APPROVAL_EXPIRED", "该审批已失效，请刷新助手状态。")
            rpc = self.session.connection()
            match pending.kind:
                case "command" | "file":
                    await rpc.respond(pending.rpc_id, {"decision": "decline"})
                case "permissions":
                    await rpc.respond(pending.rpc_id, {"permissions": {}, "scope": "turn"})
                case unexpected:
                    assert_never(unexpected)
            if self.session.state != AssistantState.READY:
                self.session.notice(AssistantState.APPROVAL if self.session.approvals else AssistantState.RUNNING, "已拒绝额外操作。")
            match decision.decision:
                case "cancel":
                    if self.session.state != AssistantState.READY:
                        await self._cancel()
                case "reject":
                    return
                case unexpected:
                    assert_never(unexpected)
        return await self._guard(action)
