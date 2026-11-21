"""Authenticated assistant actions; no generic RPC or credential endpoint."""
from __future__ import annotations

from functools import wraps

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .codex_models import ApprovalDecision, CodexError, PromptInput
from .codex_service import AssistantService
from .workbench_customer_api import Endpoint, _body, api_boundary


def assistant_boundary(endpoint: Endpoint) -> Endpoint:
    @wraps(endpoint)
    @api_boundary
    async def guarded(request: Request) -> Response:
        try:
            return await endpoint(request)
        except CodexError as failure:
            return JSONResponse({"error": {"code": failure.code, "message": str(failure)}}, status_code=409)
    return guarded


def assistant_routes(service: AssistantService) -> list[Route]:
    @assistant_boundary
    async def status(_request: Request) -> Response:
        return JSONResponse(service.view().model_dump(mode="json"))

    @assistant_boundary
    async def connect(_request: Request) -> Response:
        result = await service.connect()
        return JSONResponse(result.model_dump(mode="json"))

    @assistant_boundary
    async def turn(request: Request) -> Response:
        prompt = PromptInput.model_validate_json(await _body(request))
        result = await service.send(prompt)
        return JSONResponse(result.model_dump(mode="json"))

    @assistant_boundary
    async def cancel(_request: Request) -> Response:
        result = await service.cancel()
        return JSONResponse(result.model_dump(mode="json"))

    @assistant_boundary
    async def approval(request: Request) -> Response:
        decision = ApprovalDecision.model_validate_json(await _body(request))
        result = await service.decide(decision)
        return JSONResponse(result.model_dump(mode="json"))

    return [Route("/api/assistant/status", status), Route("/api/assistant/events", status), Route("/api/assistant/connect", connect, methods=["POST"]), Route("/api/assistant/turn", turn, methods=["POST"]), Route("/api/assistant/cancel", cancel, methods=["POST"]), Route("/api/assistant/approval", approval, methods=["POST"])]
