"""Bounded, correlated JSON-line RPC over one owned Codex process."""
from __future__ import annotations

import json
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, final

import anyio
from anyio.abc import Process, TaskGroup, TaskStatus
from anyio.streams.buffered import BufferedByteReceiveStream
from pydantic import JsonValue, ValidationError

from .codex_launch import CodexLaunch
from .codex_models import CodexError, WireMessage

RpcMethod = Literal["initialize", "account/read", "thread/start", "thread/resume", "turn/start", "turn/interrupt"]


@dataclass(frozen=True, slots=True)
class RpcHooks:
    packet: Callable[[WireMessage], Awaitable[None]]
    disconnected: Callable[[CodexError], None]


@final
class Pending:
    """Mutable rendezvous for a single response or connection failure."""
    def __init__(self) -> None:
        self.ready = anyio.Event()
        self.result: JsonValue = None
        self.error: CodexError | None = None


@final
class CodexRpc:
    """Own mutable in-flight requests and the lifetime of exactly one child process."""
    def __init__(self, launch: CodexLaunch, hooks: RpcHooks) -> None:
        self.launch = launch
        self.hooks = hooks
        self.process: Process | None = None
        self.scope: anyio.CancelScope | None = None
        self.closed = anyio.Event()
        self.write_lock = anyio.Lock()
        self.pending: dict[int | str, Pending] = {}
        self.next_id = 0

    async def start(self, group: TaskGroup) -> None:
        try:
            await group.start(self._run)
        except OSError:
            raise CodexError("CODEX_UNAVAILABLE", "无法启动 Codex，请检查本机安装。") from None

    async def _run(self, *, task_status: TaskStatus[None] = anyio.TASK_STATUS_IGNORED) -> None:
        async with await anyio.open_process(self.launch.arguments(), cwd=self.launch.paths.cwd, env=self.launch.paths.environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            self.process = process
            failure = CodexError("CODEX_DISCONNECTED", "Codex 连接已断开，未自动重发输入；请重新连接后核实。")
            with anyio.CancelScope() as scope:
                self.scope = scope
                task_status.started()
                try:
                    if process.stdout is None:
                        raise CodexError("CODEX_PROTOCOL_INVALID", "Codex 输出通道不可用。")
                    stream = BufferedByteReceiveStream(process.stdout)
                    while True:
                        line = await stream.receive_until(b"\n", 1048576)
                        message = WireMessage.model_validate_json(line)
                        if message.method is not None:
                            await self.hooks.packet(message)
                        elif message.id is not None:
                            request = self.pending.pop(message.id, None)
                            if request is not None:
                                if message.error is not None:
                                    code = "CODEX_INCOMPATIBLE" if message.error.code == -32601 else "CODEX_REQUEST_FAILED"
                                    request.error = CodexError(code, "Codex 未完成请求，请核对版本、登录和连接状态。")
                                elif "result" in message.model_fields_set:
                                    request.result = message.result
                                else:
                                    request.error = CodexError("CODEX_PROTOCOL_INVALID", "Codex 返回了不兼容的数据。")
                                request.ready.set()
                        else:
                            raise CodexError("CODEX_PROTOCOL_INVALID", "Codex 返回了不兼容的数据。")
                except (ValidationError, UnicodeError, anyio.DelimiterNotFound):
                    failure = CodexError("CODEX_PROTOCOL_INVALID", "Codex 返回的数据不兼容或超出限制。")
                except CodexError as exc:
                    failure = exc
                except (OSError, anyio.EndOfStream, anyio.IncompleteRead, anyio.BrokenResourceError, anyio.ClosedResourceError):
                    failure = CodexError("CODEX_DISCONNECTED", "Codex 连接已断开，未自动重发输入；请重新连接后核实。")
                finally:
                    with anyio.CancelScope(shield=True):
                        if process.returncode is None:
                            if process.stdin is not None:
                                await process.stdin.aclose()
                            process.terminate()
                            with anyio.move_on_after(2) as stopping:
                                _ = await process.wait()
                            if stopping.cancel_called:
                                process.kill()
                                _ = await process.wait()
                        for request in self.pending.values():
                            request.error = failure
                            request.ready.set()
                        self.pending.clear()
                        self.hooks.disconnected(failure)
                        self.closed.set()

    async def close(self) -> None:
        if self.scope is not None:
            self.scope.cancel()
            await self.closed.wait()

    async def send(self, payload: JsonValue) -> None:
        process = self.process
        if process is None or process.stdin is None or self.closed.is_set():
            raise CodexError("CODEX_DISCONNECTED", "Codex 尚未连接，请重新连接。")
        try:
            async with self.write_lock:
                await process.stdin.send((json.dumps(payload, ensure_ascii=False) + "\n").encode())
        except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError):
            raise CodexError("CODEX_DISCONNECTED", "Codex 连接已断开，未自动重发输入。") from None

    async def call(self, method: RpcMethod, params: JsonValue) -> JsonValue:
        if len(self.pending) >= 16:
            raise CodexError("CODEX_BUSY", "Codex 正在处理其他请求，请稍后重试。")
        self.next_id += 1
        request_id, request = self.next_id, Pending()
        self.pending[request_id] = request
        try:
            await self.send({"id": request_id, "method": method, "params": params})
            with anyio.fail_after(8):
                await request.ready.wait()
            if request.error is not None:
                raise request.error
            return request.result
        except TimeoutError:
            await self.close()
            raise CodexError("CODEX_TIMEOUT", "Codex 响应超时，未自动重发输入；请重新连接后核实。") from None
        finally:
            _ = self.pending.pop(request_id, None)

    async def respond(self, request_id: int | str, result: JsonValue) -> None:
        await self.send({"id": request_id, "result": result})

    async def unsupported(self, request_id: int | str) -> None:
        await self.send({"id": request_id, "error": {"code": -32601, "message": "Unsupported client request"}})
