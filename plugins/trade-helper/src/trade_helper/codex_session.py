"""Project only owned text events and deny-only approvals to the workbench."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal, final
from uuid import uuid4

from pydantic import ValidationError

from .codex_models import ApprovalRequest, ApprovalView, AssistantState, AssistantView, ChatMessage, CodexError, Completed, Delta, ItemCompleted, WireMessage
from .codex_rpc import CodexRpc

ApprovalKind = Literal["command", "file", "permissions"]


@dataclass(frozen=True, slots=True)
class PendingApproval:
    rpc_id: int | str
    kind: ApprovalKind


@final
class AssistantSession:
    """Mutable, bounded transcript and protocol state for one owned thread."""
    def __init__(self, installed: bool) -> None:
        self.installed = installed
        self.state = AssistantState.DISCONNECTED if installed else AssistantState.UNAVAILABLE
        self.message = "点击连接以检查 Codex 与工作台专用登录。" if installed else "未找到 Codex，客户与跟进功能仍可使用。"
        self.version = ""
        self.rpc: CodexRpc | None = None
        self.thread_id = ""
        self.turn_id = ""
        self.revision = 0
        self.messages: deque[ChatMessage] = deque(maxlen=20)
        self.item_ids: dict[str, str] = {}
        self.approvals: dict[str, PendingApproval] = {}

    def view(self) -> AssistantView:
        return AssistantView(state=self.state, installed=self.installed, cli_version=self.version, message=self.message, revision=self.revision, messages=tuple(self.messages), approvals=tuple(ApprovalView(id=key, kind=value.kind) for key, value in self.approvals.items()))

    def connection(self) -> CodexRpc:
        if self.rpc is None or self.rpc.closed.is_set():
            raise CodexError("CODEX_DISCONNECTED", "请先连接 Codex。")
        return self.rpc

    def notice(self, state: AssistantState, message: str) -> None:
        self.state, self.message = state, message
        self.revision += 1

    def disconnected(self, failure: CodexError) -> None:
        if self.state in {AssistantState.RUNNING, AssistantState.APPROVAL, AssistantState.CANCELLING}:
            _ = self.append("notice", "上次任务的连接已断开，结果待核实；不会自动重发输入。")
        self.approvals.clear()
        self.notice(AssistantState.ERROR, str(failure))

    def append(self, role: Literal["user", "assistant", "notice"], text: str) -> str:
        identity = uuid4().hex
        self.messages.append(ChatMessage(id=identity, role=role, text=text[:16000]))
        visible = {item.id for item in self.messages}
        self.item_ids = {key: value for key, value in self.item_ids.items() if value in visible}
        self.revision += 1
        return identity

    def _owned(self, thread_id: str, turn_id: str) -> bool:
        if thread_id != self.thread_id or not self.thread_id:
            return False
        if self.turn_id and self.turn_id != turn_id:
            return False
        if not self.turn_id and self.state not in {AssistantState.RUNNING, AssistantState.APPROVAL}:
            return False
        self.turn_id = turn_id
        return True

    async def receive(self, packet: WireMessage) -> None:
        try:
            if packet.id is not None:
                await self._request(packet)
                return
            match packet.method:  # noqa: MATCH_OK -- external notification names are an open protocol namespace.
                case "item/agentMessage/delta":
                    delta = Delta.model_validate(packet.params)
                    if self._owned(delta.threadId, delta.turnId):
                        identity = self.item_ids.get(delta.itemId)
                        if identity is None:
                            identity = self.append("assistant", "")
                            self.item_ids[delta.itemId] = identity
                        self.messages = deque((item.model_copy(update={"text": (item.text + delta.delta)[:16000]}) if item.id == identity else item for item in self.messages), maxlen=20)
                        self.revision += 1
                case "item/completed":
                    completed_item = ItemCompleted.model_validate(packet.params)
                    if completed_item.item.type == "agentMessage" and self._owned(completed_item.threadId, completed_item.turnId):
                        identity = self.item_ids.get(completed_item.item.id)
                        if identity is None:
                            identity = self.append("assistant", completed_item.item.text)
                            self.item_ids[completed_item.item.id] = identity
                        else:
                            self.messages = deque((item.model_copy(update={"text": completed_item.item.text[:16000]}) if item.id == identity else item for item in self.messages), maxlen=20)
                            self.revision += 1
                case "turn/completed":
                    completed = Completed.model_validate(packet.params)
                    if self._owned(completed.threadId, completed.turn.id):
                        self.approvals.clear()
                        self.notice(AssistantState.READY, "本次任务已结束。" if completed.turn.status == "completed" else "本次任务已取消或未完成，请核对回复。")
                case _:
                    # Unrelated notifications (including auth/account payloads) are never projected.
                    return
        except ValidationError:
            raise CodexError("CODEX_PROTOCOL_INVALID", "Codex 事件格式不兼容，未展示原始数据。") from None

    async def _request(self, packet: WireMessage) -> None:
        if packet.id is None:
            raise CodexError("CODEX_PROTOCOL_INVALID", "Codex 审批缺少请求标识。")
        kinds: dict[str, ApprovalKind] = {"item/commandExecution/requestApproval": "command", "item/fileChange/requestApproval": "file", "item/permissions/requestApproval": "permissions"}
        kind = kinds.get(packet.method or "")
        if kind is None:
            await self.connection().unsupported(packet.id)
            return
        request = ApprovalRequest.model_validate(packet.params)
        if not self._owned(request.threadId, request.turnId) or len(self.approvals) >= 8:
            await self.connection().unsupported(packet.id)
            return
        self.approvals[uuid4().hex] = PendingApproval(packet.id, kind)
        self.notice(AssistantState.APPROVAL, "Codex 请求额外操作。当前只读助手仅支持拒绝或取消，不会批准执行、写入或扩展权限。")
