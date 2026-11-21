"""Deterministic stdio peer for assistant protocol and failure tests."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class Packet(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int | str | None = None
    method: str | None = None
    params: dict[str, JsonValue] = Field(default_factory=dict)
    result: JsonValue = None


def emit(value: JsonValue) -> None:
    print(json.dumps(value), flush=True)


def main() -> None:
    mode, audit = sys.argv[1], Path(sys.argv[2])
    if sys.argv[-1] == "--version":
        print("codex-cli 0.168.0" if mode == "version" else "codex-cli 0.169.0")
        return
    selected_home = Path(os.environ["CODEX_HOME"])
    selected_home.mkdir(parents=True, exist_ok=True)
    (selected_home / "fake-process-started").write_text("ready")
    if os.environ.get("SMTP_PASSWORD"):
        audit.with_suffix(".environment-leak").write_text("SMTP environment was inherited")
    turn = "turn-1"
    thread = "owned-thread"

    def notice(method: str, params: JsonValue) -> None:
        emit({"method": method, "params": params})

    def complete(status: Literal["completed", "interrupted"] = "completed") -> None:
        notice("turn/completed", {"threadId": thread, "turn": {"id": turn, "status": status}})

    for line in sys.stdin:
        packet = Packet.model_validate_json(line)
        with audit.open("a") as stream:
            stream.write(line)
        if packet.method is None:
            if packet.id == "approval-1":
                notice("item/agentMessage/delta", {"threadId": thread, "turnId": turn, "itemId": "answer-1", "delta": "审批拒绝后继续。"})
                complete()
            continue
        match packet.method:  # noqa: MATCH_OK -- unsupported external RPC methods receive a protocol error.
            case "initialize":
                if mode == "timeout":
                    time.sleep(30)
                    return
                if mode == "protocol":
                    print("synthetic-private-raw-protocol", flush=True)
                    return
                if mode == "oversized":
                    print("x" * 1048600, flush=True)
                    return
                emit({"id": packet.id, "result": {"userAgent": "codex/0.169.0"}})
            case "initialized":
                continue
            case "account/read":
                emit({"id": packet.id, "result": {"requiresOpenaiAuth": True, "account": None if mode == "login" else {"type": "apikey", "private_token": "synthetic-account-secret"}}})
            case "thread/start" | "thread/resume":
                profile = "trade_helper" if packet.params.get("permissions") == "trade_helper" and mode != "profile" else ":danger-full-access"
                returned_thread = "other-thread" if mode == "mismatch" and packet.method == "thread/resume" else thread
                emit({"id": packet.id, "result": {"thread": {"id": returned_thread, "status": {"type": "idle"}}, "activePermissionProfile": {"id": profile}}})
            case "turn/start":
                if mode == "early":
                    notice("item/agentMessage/delta", {"threadId": thread, "turnId": turn, "itemId": "answer-1", "delta": "早到的回复。"})
                    complete()
                emit({"id": packet.id, "result": {"turn": {"id": turn, "status": "inProgress"}}})
                if mode in {"approval", "permissions", "file"}:
                    methods = {"approval": "item/commandExecution/requestApproval", "permissions": "item/permissions/requestApproval", "file": "item/fileChange/requestApproval"}
                    emit({"id": "approval-1", "method": methods[mode], "params": {"threadId": thread, "turnId": turn, "itemId": "item-1", "command": "synthetic-approval-secret"}})
                elif mode == "early":
                    continue
                elif mode == "final_only":
                    notice("item/completed", {"threadId": thread, "turnId": turn, "item": {"id": "answer-1", "type": "agentMessage", "text": "第一段。第二段。"}})
                    complete()
                else:
                    notice("item/agentMessage/delta", {"threadId": "foreign-thread", "turnId": turn, "itemId": "foreign-1", "delta": "foreign-private-text"})
                    notice("item/agentMessage/delta", {"threadId": thread, "turnId": turn, "itemId": "answer-1", "delta": "第一段。"})
                    if mode == "disconnect":
                        return
                    if mode not in {"running"}:
                        notice("item/agentMessage/delta", {"threadId": thread, "turnId": turn, "itemId": "answer-1", "delta": "第二段。"})
                        complete()
            case "turn/interrupt":
                emit({"id": packet.id, "result": {}})
                complete("interrupted")
            case _:
                emit({"id": packet.id, "error": {"code": -32601, "message": "synthetic-private-error"}})


if __name__ == "__main__":
    main()
