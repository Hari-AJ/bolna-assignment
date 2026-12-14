import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request

from app import service
from app.schemas import CallEvent, CallState, IngestResult, WebhookEvent

router = APIRouter()


def get_pool(request: Request) -> asyncpg.Pool:
    return request.app.state.pool


@router.post(
    "/webhooks/call-status",
    response_model=IngestResult,
    summary="Receive a call status webhook",
    description=(
        "Idempotent. A redelivered event_id returns 200 with duplicate=true "
        "(a non-2xx would make the provider retry forever). An event older than the "
        "call's current state is stored but returns applied=false."
    ),
)
async def receive_call_status(event: WebhookEvent, pool: asyncpg.Pool = Depends(get_pool)) -> IngestResult:
    return await service.ingest_event(pool, event)


@router.get("/calls/{call_id}", response_model=CallState, summary="Current state of a call")
async def get_call(call_id: str, pool: asyncpg.Pool = Depends(get_pool)) -> CallState:
    call = await service.get_call(pool, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail=f"call {call_id!r} not found")
    return call


@router.get(
    "/calls/{call_id}/events",
    response_model=list[CallEvent],
    summary="Every distinct event received for a call, ordered by provider timestamp",
)
async def get_call_events(call_id: str, pool: asyncpg.Pool = Depends(get_pool)) -> list[CallEvent]:
    events = await service.list_call_events(pool, call_id)
    if not events:
        raise HTTPException(status_code=404, detail=f"call {call_id!r} not found")
    return events


@router.get("/health", summary="Liveness and database check")
async def health(pool: asyncpg.Pool = Depends(get_pool)) -> dict[str, str]:
    try:
        await pool.fetchval("SELECT 1", timeout=2)
    except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ok"}
