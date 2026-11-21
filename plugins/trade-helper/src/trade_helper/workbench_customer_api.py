"""Authenticated customer HTTP routes with bounded input and sanitized failures."""

from __future__ import annotations

import sqlite3
from functools import wraps
from typing import Awaitable, Callable

from anyio.to_thread import run_sync
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .customer_operations import CustomerConflictError
from .database import CustomerDatabase
from .database_schema import DatabaseCompatibilityError
from .database_values import CustomerError
from .maintenance_models import MaintenanceError
from .workbench_customer_models import CustomerPatch, CustomerQuery, EventInput, FollowUpParameters, HistoryQuery
from .workbench_customers import customer_history, edit_customer, get_customer, list_customers, list_followups, record_followup
from .workbench_models import WorkbenchError

Endpoint = Callable[[Request], Awaitable[Response]]


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def api_boundary(endpoint: Endpoint) -> Endpoint:
    """Convert expected data/input failures without echoing customer values."""
    @wraps(endpoint)
    async def guarded(request: Request) -> Response:
        try:
            return await endpoint(request)
        except ValidationError:
            return _error("INPUT_INVALID", "输入格式不正确，请检查字段后重试。", 422)
        except CustomerConflictError:
            return _error("CUSTOMER_CONFLICT", "客户资料已被其他入口更新。请重新加载后再编辑，当前修改尚未保存。", 409)
        except DatabaseCompatibilityError as exc:
            return _error(exc.code, str(exc), 409)
        except MaintenanceError as exc:
            return _error(exc.code, str(exc), 409)
        except CustomerError:
            return _error("CUSTOMER_OPERATION_INVALID", "客户操作无法完成，请检查所选客户和输入内容。", 422)
        except WorkbenchError as exc:
            return _error(exc.code, str(exc), 413)
        except (sqlite3.DatabaseError, OSError):
            return _error("DATABASE_UNAVAILABLE", "数据库暂时不可用，请保留原文件并稍后重试。", 503)
    return guarded


async def _body(request: Request, limit: int = 65536) -> bytes:
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > limit:
            raise WorkbenchError("REQUEST_TOO_LARGE", "提交内容超出限制，请缩短后重试。")
        content.extend(chunk)
    return bytes(content)


def customer_routes(database: CustomerDatabase) -> list[Route]:
    @api_boundary
    async def customers(request: Request) -> Response:
        query = CustomerQuery.model_validate(dict(request.query_params))
        page = await run_sync(list_customers, database, query)
        return JSONResponse(page.model_dump(mode="json"))

    @api_boundary
    async def customer(request: Request) -> Response:
        result = await run_sync(get_customer, database, request.path_params["customer_id"])
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def edit(request: Request) -> Response:
        patch = CustomerPatch.model_validate_json(await _body(request))
        result = await run_sync(edit_customer, database, request.path_params["customer_id"], patch)
        return JSONResponse(result.model_dump(mode="json"))

    @api_boundary
    async def followups(request: Request) -> Response:
        parameters = FollowUpParameters.model_validate(dict(request.query_params))
        page = await run_sync(list_followups, database, parameters)
        return JSONResponse(page.model_dump(mode="json"))

    @api_boundary
    async def events(request: Request) -> Response:
        query = HistoryQuery.model_validate(dict(request.query_params))
        page = await run_sync(customer_history, database, request.path_params["customer_id"], query)
        return JSONResponse(page.model_dump(mode="json"))

    @api_boundary
    async def add_event(request: Request) -> Response:
        event = EventInput.model_validate_json(await _body(request))
        result = await run_sync(record_followup, database, request.path_params["customer_id"], event)
        return JSONResponse(result.model_dump(mode="json"))

    return [
        Route("/api/customers", customers),
        Route("/api/customers/{customer_id:int}", customer),
        Route("/api/customers/{customer_id:int}", edit, methods=["PATCH"]),
        Route("/api/customers/{customer_id:int}/events", events),
        Route("/api/customers/{customer_id:int}/events", add_event, methods=["POST"]),
        Route("/api/followups", followups),
    ]
