"""Same-origin settings and backup endpoints, with explicit one-use restore confirmation."""

from __future__ import annotations

from anyio.to_thread import run_sync
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .workbench_backups import RestoreProposals, confirm_restore, list_backups, make_backup, prepare_restore
from .workbench_customer_api import _body, api_boundary
from .workbench_sender_settings import save_sender, sender_view
from .workbench_settings import SettingsService, preferences, save_preferences, settings_status
from .workbench_settings_models import PreferenceChange, RestoreConfirmation, RestoreSelection, SenderChange


def settings_routes(service: SettingsService) -> list[Route]:
    proposals = RestoreProposals()

    @api_boundary
    async def status(request: Request) -> Response:
        result = await run_sync(settings_status, service)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def get_preferences(request: Request) -> Response:
        result = await run_sync(preferences, service)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def set_preferences(request: Request) -> Response:
        change = PreferenceChange.model_validate_json(await _body(request))
        result = await run_sync(save_preferences, service, change)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def get_sender(request: Request) -> Response:
        result = await run_sync(sender_view, service)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def set_sender(request: Request) -> Response:
        change = SenderChange.model_validate_json(await _body(request))
        result = await run_sync(save_sender, service, change)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def backups(request: Request) -> Response:
        result = await run_sync(list_backups, service)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def backup(request: Request) -> Response:
        result = await run_sync(make_backup, service)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def preview(request: Request) -> Response:
        selected = RestoreSelection.model_validate_json(await _body(request))
        proposal = await run_sync(prepare_restore, service, selected.backup_id)
        return JSONResponse(proposals.issue(proposal).model_dump(mode="json"))

    @api_boundary
    async def restore(request: Request) -> Response:
        confirmation = RestoreConfirmation.model_validate_json(await _body(request))
        proposal = proposals.consume(confirmation)
        result = await run_sync(confirm_restore, service, proposal)
        return JSONResponse(result.model_dump(mode="json"))

    return [
        Route("/api/settings", status),
        Route("/api/preferences", get_preferences), Route("/api/preferences", set_preferences, methods=["PATCH"]),
        Route("/api/settings/sender", get_sender), Route("/api/settings/sender", set_sender, methods=["PUT"]),
        Route("/api/backups", backups), Route("/api/backups", backup, methods=["POST"]),
        Route("/api/backups/preview", preview, methods=["POST"]), Route("/api/backups/restore", restore, methods=["POST"]),
    ]
