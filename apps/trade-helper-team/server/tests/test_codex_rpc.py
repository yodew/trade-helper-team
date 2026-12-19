"""Exercise the App Server WebSocket protocol with an independent peer."""

import json
from pathlib import Path

import anyio
import pytest
from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve

from trade_helper_team.assistant_models import Evidence, LeadResult, ProgressKind
from trade_helper_team.codex_rpc import discover_models, run_turn


@pytest.mark.parametrize("effort", [None, "high"])
def test_app_server_validates_context_and_observes_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, effort: str | None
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
            json.dumps({"id": thread["id"], "result": {"thread": {"id": "thread1"}, "model": "served-model"}})
        )

        turn = json.loads(await socket.recv())
        assert turn["params"]["permissions"] == "trade_helper_assistant"
        if effort is None:
            assert "effort" not in turn["params"]
        else:
            assert turn["params"]["effort"] == effort
        assert turn["params"]["input"] == [{"type": "text", "text": "search"}]
        source = turn["params"]["outputSchema"]["$defs"]["Evidence"]["properties"]
        for field in ("url", "checked_at"):
            assert source[field]["type"] == "string"
            assert "format" not in source[field]
        await socket.send(
            json.dumps({"id": turn["id"], "result": {"turn": {"id": "turn1"}}})
        )
        for method, fields in (
            ("item/started", {"item": {"type": "agentMessage", "id": "a", "phase": "commentary"}}),
            ("item/agentMessage/delta", {"itemId": "a", "delta": "private commentary"}),
            ("item/reasoning/textDelta", {"itemId": "b", "delta": "private reasoning"}),
            ("item/started", {"item": {"type": "agentMessage", "id": "c", "phase": "final_answer"}}),
            ("item/agentMessage/delta", {"itemId": "c", "turnId": "other", "delta": "other turn"}),
            ("item/agentMessage/delta", {"itemId": "c", "threadId": "other", "delta": "other thread"}),
            ("item/agentMessage/delta", {"itemId": "b", "delta": "other item"}),
            ("item/agentMessage/delta", {"itemId": "c", "delta": '{"candidates":'}),
        ):
            await socket.send(json.dumps({
                "method": method, "params": {"threadId": "thread1", "turnId": "turn1", **fields},
            }))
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
        events: list[tuple[ProgressKind, str | None]] = []

        fragments = []

        async def output(item, fragment):
            fragments.append((item, fragment))

        async def record(kind: ProgressKind, detail: str | None) -> None:
            events.append((kind, detail))

        async with serve(peer, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("TRADE_HELPER_CODEX_URL", f"ws://127.0.0.1:{port}")
            result = await run_turn(
                "search", LeadResult.model_json_schema(), cancelled, progress=record, effort=effort, output=output
            )
            assert fragments == [("c", '{"candidates":')]
            assert result.output == '{"candidates":[]}'
            assert result.model == "served-model"
            assert result.searched
            assert result.thread_id == "thread1"
            assert result.turn_id == "turn1"
        assert events == [
            ("started", None),
            ("processing", None),
            ("search_completed", "Japan fabric importers"),
            ("page_completed", "example.com"),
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


def test_model_catalog_filters_hidden_models_and_uses_configured_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRADE_HELPER_CODEX_TOKEN_FILE", raising=False)

    async def peer(socket: ServerConnection) -> None:
        async def respond(method: str, result: dict) -> dict:
            message = json.loads(await socket.recv())
            assert message["method"] == method
            await socket.send(json.dumps({"id": message["id"], "result": result}))
            return message["params"]

        await respond("initialize", {})
        assert json.loads(await socket.recv())["method"] == "initialized"
        params = await respond("model/list", {
            "data": [
                {"id": "first", "isDefault": True, "inputModalities": ["text"]},
                {"model": "secret", "hidden": True},
            ],
            "nextCursor": "next",
        })
        assert params["includeHidden"] is False
        params = await respond("model/list", {
            "data": [{"id": "alias", "model": "second", "inputModalities": ["text", "image"],
                      "defaultReasoningEffort": "low",
                      "supportedReasoningEfforts": [
                          {"reasoningEffort": "low"}, {"reasoningEffort": "ultra"},
                          {"reasoningEffort": "future-tier"}, {"reasoningEffort": "low"},
                          None, {"reasoningEffort": "bad name"},
                      ]}]
        })
        assert params["cursor"] == "next"
        await respond("config/read", {"config": {"model": "second", "model_reasoning_effort": "ultra", "private": "secret"}})

    async def verify() -> None:
        async with serve(peer, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("TRADE_HELPER_CODEX_URL", f"ws://127.0.0.1:{port}")
            catalog = await discover_models()
            assert catalog.default == "second"
            assert catalog.configured_effort == "ultra"
            assert catalog.models[0].efforts == ()
            assert catalog.models[1].efforts == ("low", "ultra", "future-tier")
            assert catalog.models[1].default_effort == "low"
            assert [(item.id, item.images) for item in catalog.models] == [
                ("first", False), ("second", True)
            ]
            assert "secret" not in catalog.model_dump_json()

    anyio.run(verify)


@pytest.mark.parametrize(("kind", "seconds"), [("leads", 900), ("mail", 300), ("connection_check", 45)])
def test_worker_turn_deadline_and_heartbeat(kind, seconds, monkeypatch):
    from uuid import uuid4

    from trade_helper_team import assistant_worker as worker

    work = worker.Work(id=uuid4(), account_id=uuid4(), kind=kind, payload={}, requested_effort="low")
    ticks = iter([0, 1, 30, 31, 61])
    refreshed = []

    def check_cancelled(current, refresh):
        assert current is work
        refreshed.append(refresh)
        return False

    async def fake_turn(prompt, schema, cancelled, *, timeout, **kwargs):
        assert timeout == seconds
        assert kwargs["effort"] == "low"
        assert seconds - 2 < anyio.current_effective_deadline() - anyio.current_time() <= seconds
        for _ in range(4):
            assert not await cancelled()
        return worker.RunResult("{}", "thread", "turn", kind == "leads")

    monkeypatch.setattr(worker, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(worker, "stopped", check_cancelled)
    monkeypatch.setattr(worker, "run_turn", fake_turn)
    monkeypatch.setattr(worker, "record_progress", lambda *_: None)
    monkeypatch.setattr(worker, "save_result", lambda *_: None)
    anyio.run(worker.execute, work)
    assert refreshed == [False, True, False, True]

def test_partial_draft_never_includes_protocol_or_notes():
    from trade_helper_team.assistant_worker import draft_preview

    assert draft_preview("plain text") is None
    assert draft_preview('{"attachment_note":"private"}') is None
    assert draft_preview('{"body":123}') is None
    fragment = '{"subject":"Samples","attachment_note":"private","body":"Hello\\n客户'
    preview = draft_preview(fragment)
    assert preview is not None
    assert preview.model_dump() == {"subject": "Samples", "body": "Hello\n客户"}
