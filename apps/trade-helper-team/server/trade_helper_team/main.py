"""HTTP entry point for Trade Helper Team."""

import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from . import __version__
from .accounts import router as accounts_router
from .assistant import router as assistant_router
from .customer_imports import router as customer_files_router
from .customers import router as customers_router
from .inbox import router as inbox_router
from .leads import router as leads_router
from .mail_drafts import router as mail_drafts_router
from .mail_queue import router as mail_queue_router
from .mailboxes import router as mailboxes_router
from .operations import router as operations_router
from .password_reset import router as password_reset_router
from .resources import router as resources_router


class HealthResponse(BaseModel):
    """Process liveness response."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"] = "ok"


app = FastAPI(title="Trade Helper Team", version=__version__)
app.include_router(accounts_router)
app.include_router(customers_router)
app.include_router(customer_files_router)
app.include_router(password_reset_router)
app.include_router(resources_router)
app.include_router(mailboxes_router)
app.include_router(inbox_router)
app.include_router(assistant_router)
app.include_router(leads_router)
app.include_router(operations_router)
app.include_router(mail_queue_router)
app.include_router(mail_drafts_router)


@app.exception_handler(RequestValidationError)
async def invalid_request(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    """Report invalid fields without echoing password or token inputs."""
    errors = [
        {"location": item["loc"], "type": item["type"]} for item in error.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/api/v1/health/live")
def liveness() -> HealthResponse:
    """Report that the API process can serve requests."""
    return HealthResponse()


frontend = os.environ.get("TRADE_HELPER_FRONTEND_DIR")
if frontend:
    frontend_path = Path(frontend).resolve(strict=True)
    app.mount(
        "/assets", StaticFiles(directory=frontend_path / "assets"), name="web-assets"
    )

    @app.get("/", include_in_schema=False)
    @app.get("/login", include_in_schema=False)
    @app.get("/profile", include_in_schema=False)
    @app.get("/help", include_in_schema=False)
    @app.get("/setup", include_in_schema=False)
    @app.get("/reset", include_in_schema=False)
    @app.get("/employees", include_in_schema=False)
    @app.get("/customers", include_in_schema=False)
    @app.get("/follow-ups", include_in_schema=False)
    @app.get("/resources/public", include_in_schema=False)
    @app.get("/resources/private", include_in_schema=False)
    @app.get("/mail", include_in_schema=False)
    @app.get("/leads", include_in_schema=False)
    @app.get("/system", include_in_schema=False)
    @app.get("/ai-connection", include_in_schema=False)
    def frontend_entry() -> FileResponse:
        """Serve the same-origin browser app at supported routes."""
        return FileResponse(
            frontend_path / "index.html",
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )
