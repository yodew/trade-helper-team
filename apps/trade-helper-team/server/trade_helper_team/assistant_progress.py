"""Job-scoped progress snapshots and PostgreSQL-backed server sent events."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from threading import BoundedSemaphore
from uuid import UUID

import anyio
import psycopg
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from .accounts import current_account, require_admin
from .assistant_models import DraftPreview, JobProgress, ProgressEvent
from .database import database

# Dedicated listeners must not exhaust the ordinary request pool. Further
# viewers use the same authenticated snapshot endpoint with short polling.
_listeners = BoundedSemaphore(12)
MAX_EVENTS = 100


def record_progress(
    job_id: UUID, event: ProgressEvent | None, output_chars: int = 0, preview: DraftPreview | None = None
) -> None:
    """Update a running task only. A cancellation wins over any late deltas."""
    with database().begin() as connection:
        row = connection.execute(text("""
            SELECT kind,activity FROM assistant_jobs
            WHERE id=:id AND status='running' AND kind IN ('mail','leads') FOR UPDATE
        """), {"id": job_id}).one_or_none()
        if row is None:
            return
        activity = row.activity
        if event:
            events = activity.setdefault("events", [])
            if len(events) >= MAX_EVENTS:
                events.pop(0)
                activity["omitted"] = activity.get("omitted", 0) + 1
            events.append(event.model_dump(mode="json"))
            if event.kind == "search_completed":
                activity["searches"] = activity.get("searches", 0) + 1
            if event.kind == "page_completed" and event.detail:
                domains = activity.setdefault("domains", [])
                if event.detail not in domains:
                    domains.append(event.detail)
                activity["sites"] = len(domains)
            if event.kind not in ("preparing", "attachments_ready", "connecting", "validating"):
                activity["ai_at"] = event.at.isoformat()
        if output_chars:
            activity["output_chars"] = output_chars
        if event is None or output_chars:
            activity["ai_at"] = datetime.now(UTC).isoformat()
        if preview is not None and row.kind == "mail":
            activity["preview"] = preview.model_dump()
        connection.execute(text("""
            UPDATE assistant_jobs SET activity=CAST(:activity AS jsonb) WHERE id=:id
        """), {"id": job_id, "activity": json.dumps(activity, ensure_ascii=False)})


def snapshot(job_id: UUID, session: str | None, leads_only: bool = False) -> JobProgress:
    """Check the active session, role and ownership again for every delivery."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        if leads_only:
            require_admin(actor)
        kind = "leads" if actor.role == "admin" else "mail"
        row = connection.execute(text("""
            SELECT id,kind,status,reason,created_at,actual_model,requested_effort,activity,
                now() AS server_at, (SELECT last_seen FROM worker_health WHERE name='assistant') AS worker_at,
                (kind='leads' AND status='failed' AND lead_criteria IS NOT NULL) AS can_retry,
                CASE WHEN kind='mail' THEN result->>'attachment_note' END AS attachment_note,
                CASE WHEN kind='leads' AND jsonb_typeof(result)='array' THEN result END AS legacy
            FROM assistant_jobs WHERE id=:id AND account_id=:actor AND kind=:kind
        """), {"id": job_id, "actor": actor.id, "kind": kind}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Assistant job not found")
    activity = row["activity"]
    if row["legacy"] and not activity.get("events"):
        activity["events"] = row["legacy"]
    if kind != "mail" or row["status"] != "running":
        activity.pop("preview", None)
    return JobProgress.model_validate({**activity, **row})


def stream(job_id: UUID, session: str | None) -> StreamingResponse:
    initial = snapshot(job_id, session)

    async def updates() -> AsyncIterator[str]:
        if initial.status not in ("queued", "running"):
            yield f"data: {initial.model_dump_json()}\n\n"
            return
        if not _listeners.acquire(blocking=False):
            yield "event: fallback\ndata: {}\n\n"
            return
        try:
            url = database().url.set(drivername="postgresql").render_as_string(hide_password=False)
            async with await psycopg.AsyncConnection.connect(url, autocommit=True, connect_timeout=4) as listener:
                # job_id is a parsed UUID, so this identifier is strictly hexadecimal.
                await listener.execute(f"LISTEN assistant_{job_id.hex}")
                while True:
                    # Subscribe first, then read: transitions while connecting cannot be lost.
                    state = await anyio.to_thread.run_sync(snapshot, job_id, session)
                    yield f"data: {state.model_dump_json()}\n\n"
                    if state.status not in ("queued", "running"):
                        return
                    # Also send a fresh heartbeat snapshot on otherwise silent turns.
                    async for _ in listener.notifies(timeout=10, stop_after=1):
                        pass
        except HTTPException:
            yield "event: revoked\ndata: {}\n\n"
        except psycopg.Error:
            yield "event: fallback\ndata: {}\n\n"
        finally:
            _listeners.release()

    return StreamingResponse(updates(), media_type="text/event-stream", headers={
        "Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no",
    })
