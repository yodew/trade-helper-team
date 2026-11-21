"""Authenticated preview, confirmation and delivery history routes."""

from __future__ import annotations

from uuid import UUID

from anyio.to_thread import run_sync
from pydantic import BaseModel, StrictBool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .attachments import AttachmentError
from .email_values import EmailPlanError
from .workbench_customer_api import _body, api_boundary
from .workbench_mail import ComposeMail, WorkbenchMail


class MailConfirmation(BaseModel, extra="forbid", frozen=True):
    plan_id: UUID
    confirmed: StrictBool


def mail_routes(mail: WorkbenchMail) -> list[Route]:
    @api_boundary
    async def preview(request: Request) -> Response:
        input_data = ComposeMail.model_validate_json(await _body(request, 128 * 1024))
        try:
            result = await run_sync(mail.preview, input_data)
        except (AttachmentError, OSError):
            return JSONResponse({"error": {"code": "MAIL_ATTACHMENTS", "message": "样品目录或图片不可用，请检查目录、文件权限和附件大小。"}}, status_code=422)
        except ValueError:
            return JSONResponse({"error": {"code": "MAIL_PREVIEW_FAILED", "message": "无法生成预览。请检查所选客户、邮件模板及上一份预览状态。"}}, status_code=422)
        return JSONResponse(result.model_dump(mode="json"), status_code=201)

    @api_boundary
    async def confirm(request: Request) -> Response:
        decision = MailConfirmation.model_validate_json(await _body(request))
        if decision.confirmed is not True:
            return JSONResponse({"error": {"code": "MAIL_CONFIRM_REQUIRED", "message": "请从最新预览明确确认发送。"}}, status_code=422)
        try:
            value = await run_sync(mail.confirm, decision.plan_id)
        except (EmailPlanError, AttachmentError, OSError):
            return JSONResponse({"error": {"code": "MAIL_CONFIRM_FAILED", "message": "发送未能确认完成。请先查看投递历史，核实结果后再决定是否重新预览。"}}, status_code=409)
        return JSONResponse(value)

    @api_boundary
    async def history(_request: Request) -> Response:
        items = await run_sync(mail.history)
        return JSONResponse({"items": items})

    return [
        Route("/api/mail/preview", preview, methods=["POST"]),
        Route("/api/mail/confirm", confirm, methods=["POST"]),
        Route("/api/mail/history", history),
    ]
