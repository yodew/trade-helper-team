"""Authenticated HTTP access to staged leads and explicit promotion."""

from __future__ import annotations

from functools import wraps

from anyio.to_thread import run_sync
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .lead_workflow import LeadWorkflow
from .lead_workflow_models import LeadBatchSelection, LeadConfirmation, LeadError, LeadSelection, ResearchBatchInput
from .workbench_customer_api import Endpoint, _body, api_boundary


def lead_boundary(endpoint: Endpoint) -> Endpoint:
    @api_boundary
    @wraps(endpoint)
    async def guarded(request: Request) -> Response:
        try:
            return await endpoint(request)
        except LeadError as exc:
            status = {"LEAD_NOT_FOUND": 404, "LEAD_DATE_INVALID": 422}.get(exc.code, 409)
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=status)
    return guarded


def lead_routes(workflow: LeadWorkflow) -> list[Route]:
    @lead_boundary
    async def batches(_request: Request) -> Response:
        return JSONResponse({"batches": await run_sync(workflow.batches)})

    @lead_boundary
    async def batch(request: Request) -> Response:
        selected = LeadBatchSelection.model_validate(request.path_params)
        value = await run_sync(workflow.load, selected.batch_id)
        return JSONResponse(value.model_dump(mode="json"))

    @lead_boundary
    async def stage(request: Request) -> Response:
        staged = ResearchBatchInput.model_validate_json(await _body(request, 1024 * 1024))
        value = await run_sync(workflow.stage, staged)
        return JSONResponse(value.model_dump(mode="json"), status_code=201)

    @lead_boundary
    async def preview(request: Request) -> Response:
        selection = LeadSelection.model_validate(dict(request.query_params))
        value = await run_sync(workflow.preview, selection)
        return JSONResponse(value.model_dump(mode="json"))

    @lead_boundary
    async def confirm(request: Request) -> Response:
        selection = LeadConfirmation.model_validate_json(await _body(request))
        customer_id = await run_sync(workflow.confirm, selection)
        return JSONResponse({"customer_id": customer_id}, status_code=201)

    return [
        Route("/api/leads", batches),
        Route("/api/leads", stage, methods=["POST"]),
        Route("/api/leads/preview", preview),
        Route("/api/leads/confirm", confirm, methods=["POST"]),
        Route("/api/leads/{batch_id}", batch),
    ]
