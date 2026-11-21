"""Loopback HTTP application with owner bootstrap and authenticated business routes."""

from __future__ import annotations

import json
import logging
import secrets
from dataclasses import dataclass
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, AsyncIterator
from urllib.parse import parse_qs

from anyio.to_thread import run_sync
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp

from . import __version__
from .database import CustomerDatabase
from .import_api import customer_import_routes
from .import_preview import ImportPreviews
from .lead_workflow import LeadWorkflow
from .lead_workflow_api import lead_routes
from .codex_service import AssistantService
from .codex_api import assistant_routes
from .workbench_auth import ControlAuthorization, SessionRegistry
from .workbench_customer_api import customer_routes
from .workbench_mail import WorkbenchMail
from .workbench_mail_api import mail_routes
from .workbench_models import ControlAction, ServiceRecord, WorkbenchError
from .maintenance_models import MaintenanceError
from .workbench_settings import SettingsService, preferences
from .workbench_settings_api import settings_routes


_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AppContext:
    record: ServiceRecord
    sessions: SessionRegistry
    shutdown: Callable[[], None]
    timezone_name: str = "Asia/Shanghai"
    assistant: AssistantService | None = None


def _secure_headers(response: Response) -> None:
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


def error_response(code: str, message: str, status: int) -> JSONResponse:
    response = JSONResponse({"error": {"code": code, "message": message}}, status_code=status)
    _secure_headers(response)
    return response


class LocalSecurity(BaseHTTPMiddleware):
    """Protect every business route before request bodies reach the application."""

    def __init__(self, app: ASGIApp, context: AppContext) -> None:
        super().__init__(app)
        self.context = context

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        expected_host = f"127.0.0.1:{self.context.record.port}"
        if request.headers.get("host") != expected_host:
            return error_response("INVALID_HOST", "仅支持本机工作台地址。", 400)
        origin = request.headers.get("origin")
        if request.url.path.startswith("/api/"):
            if origin is not None and origin != self.context.record.origin:
                return error_response("ORIGIN_FORBIDDEN", "请求来源不受支持。", 403)
            if request.method not in {"GET", "HEAD", "OPTIONS"} and origin != self.context.record.origin:
                return error_response("ORIGIN_REQUIRED", "操作需要来自工作台页面。", 403)
            try:
                self.context.sessions.authorize_browser(
                    request.cookies.get(self.context.sessions.cookie_name, ""),
                    request.headers.get("x-trade-session", ""),
                )
            except WorkbenchError as exc:
                return error_response(exc.code, str(exc), 401)
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: never log paths, request data, or dependency exceptions.
            _LOG.error("WORKBENCH_REQUEST_FAILED")
            return error_response("WORKBENCH_REQUEST_FAILED", "本机工作台暂时无法完成请求，请稍后重试。", 500)
        _secure_headers(response)
        return response


async def _bounded_body(request: Request, limit: int = 4096) -> bytes:
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > limit:
            raise WorkbenchError("REQUEST_TOO_LARGE", "请求内容超出限制。")
        content.extend(chunk)
    return bytes(content)


def create_workbench_app(context: AppContext) -> Starlette:
    assistant = context.assistant or AssistantService.current(context.record.customer_db)

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with assistant.lifespan():
            yield

    async def identity(request: Request) -> JSONResponse:
        try:
            proof = context.sessions.proof(request.headers.get("x-trade-challenge", ""))
        except WorkbenchError as exc:
            return error_response(exc.code, str(exc), 400)
        return JSONResponse(proof.model_dump(mode="json"))

    def require_control(request: Request, action: ControlAction) -> JSONResponse | None:
        try:
            context.sessions.authorize_control(ControlAuthorization(action, request.headers.get("x-trade-control-nonce", ""), request.headers.get("x-trade-control-proof", "")), request.headers.get("origin"))
        except WorkbenchError as exc:
            return error_response(exc.code, str(exc), 403)
        return None

    async def open_browser(request: Request) -> JSONResponse:
        error = require_control(request, ControlAction.OPEN)
        if error is not None:
            return error
        grant = context.sessions.issue_bootstrap()
        return JSONResponse({"nonce": grant.nonce.get_secret_value()})

    async def stop_service(request: Request) -> JSONResponse:
        error = require_control(request, ControlAction.STOP)
        if error is not None:
            return error
        context.shutdown()
        return JSONResponse({"status": "stopping"})

    async def bootstrap(request: Request) -> Response:
        if request.headers.get("origin") not in {None, "null", context.record.origin}:
            return error_response("ORIGIN_FORBIDDEN", "打开请求来源不受支持。", 403)
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/x-www-form-urlencoded":
            return error_response("CONTENT_TYPE_UNSUPPORTED", "打开请求格式不受支持。", 415)
        try:
            fields = parse_qs((await _bounded_body(request)).decode("utf-8"), max_num_fields=2)
            values = fields.get("nonce", [])
            if len(values) != 1:
                raise WorkbenchError("BOOTSTRAP_INVALID", "打开凭证无效，请通过插件重新打开。")
            grant = context.sessions.consume_bootstrap(values[0])
        except ValueError:
            return error_response("BOOTSTRAP_INVALID", "打开请求无法识别。", 400)
        except WorkbenchError as exc:
            return error_response(exc.code, str(exc), 413 if exc.code == "REQUEST_TOO_LARGE" else 401)
        nonce = secrets.token_urlsafe(18)
        script = f'sessionStorage.setItem("trade-helper.session",{json.dumps(grant.header.get_secret_value())});location.replace("/");'
        response = HTMLResponse(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>打开工作台</title><script nonce="{nonce}">{script}</script></html>')
        response.set_cookie(context.sessions.cookie_name, grant.cookie.get_secret_value(), max_age=8 * 60 * 60, httponly=True, samesite="strict")
        response.headers["Content-Security-Policy"] = f"default-src 'none'; script-src 'nonce-{nonce}'; base-uri 'none'; frame-ancestors 'none'"
        return response

    async def status(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ready", "version": __version__})

    static = Path(__file__).with_name("workbench_static")
    settings = SettingsService.current(context.record, context.timezone_name)

    async def index(request: Request) -> Response:
        document = static / "index.html"
        if not document.is_file():
            return error_response("WORKBENCH_BUILD_MISSING", "工作台界面文件不完整，请通过插件修复安装。", 503)
        try:
            selected = await run_sync(preferences, settings)
            theme = selected.theme
        except MaintenanceError:
            theme = "light"  # Keep malformed preferences intact; authenticated settings explain the error.
        markup = await run_sync(document.read_text, "utf-8")
        return HTMLResponse(markup.replace('data-theme="light"', f'data-theme="{theme}"', 1))

    app = Starlette(lifespan=lifespan, routes=[
        Route("/", index), Route("/_identity", identity),
        Route("/_control/open", open_browser, methods=["POST"]), Route("/_control/stop", stop_service, methods=["POST"]),
        Route("/_session", bootstrap, methods=["POST"]), Route("/api/status", status),
        Mount("/assets", StaticFiles(directory=static / "assets", check_dir=False)),
    ])
    database = CustomerDatabase(context.record.customer_db, context.timezone_name)
    app.routes.extend(customer_routes(database))
    app.routes.extend(lead_routes(LeadWorkflow(database)))
    app.routes.extend(mail_routes(WorkbenchMail(database)))
    app.routes.extend(customer_import_routes(ImportPreviews(database)))
    app.routes.extend(settings_routes(settings))
    app.routes.extend(assistant_routes(assistant))
    app.add_middleware(LocalSecurity, context=context)
    return app
