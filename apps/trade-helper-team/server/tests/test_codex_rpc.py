"""Exercise the App Server WebSocket protocol with an independent peer."""

import json
from pathlib import Path

import anyio
import pytest
from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve

from trade_helper_team.assistant_models import Evidence, LeadProgressKind, LeadResult
from trade_helper_team.codex_rpc import run_turn


def test_app_server_validates_context_and_observes_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Authenticate, constrain the server thread and accept only its final reply."""
    token = tmp_path / "token"
    token.write_text("isolated-test-token\n")
    monkeypatch.setenv("TRADE_HELPER_CODEX_TOKEN_FILE", str(token))
    monkeypatch.setenv("TRADE_HELPER_CODEX_MODEL", "test-model")

    async def cancelled() -> bool:
        return False

    async def peer(socket: ServerConnection) -> None:
        assert socket.request is not None
        assert socket.request.headers["Authorization"] == "Bearer isolated-test-token"
        initialize = json.loads(await socket.recv())
        assert initialize["method"] == "initialize"
        assert initialize["params"]["capabilities"]["experimentalApi"]
        await socket.send(json.dumps({"id": initialize["id"], "result": {}}))
        assert json.loads(await socket.recv())["method"] == "initialized"

        thread = json.loads(await socket.recv())
        assert thread["params"]["approvalPolicy"] == "never"
        assert thread["params"]["permissions"] == "trade_helper_assistant"
        assert thread["params"]["model"] == "test-model"
        assert "cwd" not in thread["params"]
        await socket.send(
            json.dumps({"id": thread["id"], "result": {"thread": {"id": "thread1"}}})
        )

        turn = json.loads(await socket.recv())
        assert turn["params"]["permissions"] == "trade_helper_assistant"
        assert turn["params"]["input"] == [{"type": "text", "text": "search"}]
        source = turn["params"]["outputSchema"]["$defs"]["Evidence"]["properties"]
        for field in ("url", "checked_at"):
            assert source[field]["type"] == "string"
            assert "format" not in source[field]
        await socket.send(
            json.dumps({"id": turn["id"], "result": {"turn": {"id": "turn1"}}})
        )
        for item in (
            {"type": "agentMessage", "text": "ignore", "phase": "commentary"},
            {"type": "webSearch", "action": {"type": "search", "queries": ["Japan fabric importers"]}},
            {"type": "webSearch", "action": {"type": "openPage", "url": "https://example.com/private?value=opaque"}},
            {
                "type": "agentMessage",
                "text": '{"candidates":[]}',
                "phase": "final_answer",
            },
        ):
            await socket.send(
                json.dumps(
                    {
                        "method": "item/completed",
                        "params": {
                            "threadId": "thread1",
                            "turnId": "turn1",
                            "item": item,
                        },
                    }
                )
            )
        await socket.send(
            json.dumps(
                {
                    "method": "turn/completed",
                    "params": {
                        "threadId": "thread1",
                        "turn": {"id": "turn1", "status": "completed"},
                    },
                }
            )
        )

    async def verify() -> None:
        events: list[tuple[LeadProgressKind, str | None]] = []

        async def record(kind: LeadProgressKind, detail: str | None) -> None:
            events.append((kind, detail))

        async with serve(peer, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("TRADE_HELPER_CODEX_URL", f"ws://127.0.0.1:{port}")
            result = await run_turn("search", LeadResult.model_json_schema(), cancelled, progress=record)
            assert result.output == '{"candidates":[]}'
            assert result.searched
            assert result.thread_id == "thread1"
            assert result.turn_id == "turn1"
        assert events == [
            ("started", None),
            ("search_completed", "Japan fabric importers"),
            ("search_completed", "example.com"),
        ]

    with pytest.MonkeyPatch.context() as isolated:
        isolated.delenv("TRADE_HELPER_CODEX_BINARY", raising=False)
        isolated.delenv("TRADE_HELPER_CODEX_HOME", raising=False)
        isolated.delenv("TRADE_HELPER_CODEX_WORK_DIR", raising=False)
        anyio.run(verify)


@pytest.mark.parametrize(
    ("url", "checked_at"),
    [("ftp://example.com", "2026-11-25"), ("https://example.com", "2026-13-02")],
)
def test_lead_evidence_rejects_invalid_values_after_generation(
    url: str, checked_at: str
) -> None:
    with pytest.raises(ValidationError):
        Evidence.model_validate(
            {"url": url, "checked_at": checked_at, "explanation": "Example"}
        )
