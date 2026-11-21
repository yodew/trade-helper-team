"""Authenticated customer-import preview routes."""

from __future__ import annotations

from uuid import UUID

from anyio.to_thread import run_sync
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .import_batch import commit_import, import_history, undo_import
from .import_batch_models import ImportSubmission, ImportUndo
from .import_export import export_customers
from .import_files import MAX_UPLOAD, ImportFileError, read_import_file
from .import_preview import ImportMapping, ImportPreviews
from .workbench_customer_api import _body, api_boundary


def _error(exc: ImportFileError) -> JSONResponse:
    status = 409 if exc.code in {"IMPORT_PREVIEW_EXPIRED", "IMPORT_ALREADY_COMMITTED", "IMPORT_STALE", "IMPORT_UNDO_CONFLICT"} else 422
    return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=status)


def customer_import_routes(previews: ImportPreviews) -> list[Route]:
    @api_boundary
    async def stage(request: Request) -> Response:
        file_format = request.path_params["format"]
        if file_format not in {"csv", "xlsx"}:
            return JSONResponse({"error": {"code": "IMPORT_FORMAT_UNSUPPORTED", "message": "请选择 CSV 或 XLSX。"}}, status_code=415)
        content = await _body(request, MAX_UPLOAD)
        try:
            sheet = await run_sync(read_import_file, content, file_format)
            result = await run_sync(previews.stage, sheet)
        except ImportFileError as exc:
            return _error(exc)
        return JSONResponse(result.model_dump(mode="json"), status_code=201)

    @api_boundary
    async def mapping(request: Request) -> Response:
        selection = ImportMapping.model_validate_json(await _body(request))
        identity: UUID = request.path_params["preview_id"]
        try:
            result = await run_sync(previews.inspect, identity, selection)
        except ImportFileError as exc:
            return _error(exc)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def commit(request: Request) -> Response:
        selection = ImportSubmission.model_validate_json(await _body(request, 3 * 1024 * 1024))
        try:
            receipt = await run_sync(commit_import, previews, request.path_params["preview_id"], selection)
        except ImportFileError as exc:
            return _error(exc)
        return JSONResponse(receipt.model_dump(mode="json"), status_code=201)

    @api_boundary
    async def history(_request: Request) -> Response:
        try:
            items = await run_sync(import_history, previews)
        except ImportFileError as exc:
            return _error(exc)
        return JSONResponse({"items": [item.model_dump(mode="json") for item in items]})

    @api_boundary
    async def export(_request: Request) -> Response:
        try:
            content = await run_sync(export_customers, previews.database)
        except ImportFileError as exc:
            return _error(exc)
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="trade-helper-customers.xlsx"'})

    @api_boundary
    async def undo(request: Request) -> Response:
        decision = ImportUndo.model_validate_json(await _body(request))
        if decision.confirmed is not True:
            return _error(ImportFileError("请先确认撤销。"))
        try:
            receipt = await run_sync(undo_import, previews, request.path_params["preview_id"])
        except ImportFileError as exc:
            return _error(exc)
        return JSONResponse(receipt.model_dump(mode="json"))

    return [
        Route("/api/customer-import/history", history),
        Route("/api/customer-import/export", export),
        Route("/api/customer-import/{preview_id:uuid}/commit", commit, methods=["POST"]),
        Route("/api/customer-import/{preview_id:uuid}/undo", undo, methods=["POST"]),
        Route("/api/customer-import/preview/{format}", stage, methods=["POST"]),
        Route("/api/customer-import/{preview_id:uuid}/mapping", mapping, methods=["POST"]),
    ]
