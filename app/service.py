"""Event ingestion and state queries.

Correctness lives in the SQL, not in application locks:

* Duplicates: the INSERT into call_events uses ON CONFLICT (event_id) DO NOTHING. Under
  concurrent redelivery the unique index makes exactly one insert win; the others see
  "nothing inserted" and are reported as duplicates without touching state.

* Ordering: the upsert into calls only replaces the status when the incoming event's
  (status_rank, timestamp) is greater than the stored one. Postgres holds a row lock
  during ON CONFLICT DO UPDATE, so concurrent events for one call are applied one at a
  time and the highest key always wins, whatever order they arrive in.

Both statements run in one transaction, so the log and the state never disagree.
"""

import logging

import asyncpg

from app.schemas import STATUS_RANK, CallEvent, CallState, IngestResult, WebhookEvent

logger = logging.getLogger(__name__)

_INSERT_EVENT = """
INSERT INTO call_events (event_id, call_id, status, event_ts, metadata)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# Row-value comparison: rank first, timestamp only breaks ties within a rank.
_IS_NEWER = "(EXCLUDED.status_rank, EXCLUDED.status_ts) > (c.status_rank, c.status_ts)"

_UPSERT_CALL = f"""
INSERT INTO calls AS c (call_id, status, status_rank, status_ts, status_event_id, event_count)
VALUES ($1, $2, $3, $4, $5, 1)
ON CONFLICT (call_id) DO UPDATE SET
    status          = CASE WHEN {_IS_NEWER} THEN EXCLUDED.status          ELSE c.status          END,
    status_rank     = CASE WHEN {_IS_NEWER} THEN EXCLUDED.status_rank     ELSE c.status_rank     END,
    status_ts       = CASE WHEN {_IS_NEWER} THEN EXCLUDED.status_ts       ELSE c.status_ts       END,
    status_event_id = CASE WHEN {_IS_NEWER} THEN EXCLUDED.status_event_id ELSE c.status_event_id END,
    event_count     = c.event_count + 1,
    updated_at      = now()
RETURNING status, status_event_id = $5 AS applied
"""

_DUPLICATE_LOOKUP = """
SELECT e.call_id, e.status, e.event_ts, c.status AS current_status
FROM call_events e
JOIN calls c USING (call_id)
WHERE e.event_id = $1
"""


async def ingest_event(pool: asyncpg.Pool, event: WebhookEvent) -> IngestResult:
    async with pool.acquire() as conn, conn.transaction():
        inserted = await conn.fetchval(
            _INSERT_EVENT,
            event.event_id,
            event.call_id,
            event.status.value,
            event.timestamp,
            event.metadata,
        )
        if inserted is None:
            return await _duplicate_result(conn, event)

        row = await conn.fetchrow(
            _UPSERT_CALL,
            event.call_id,
            event.status.value,
            STATUS_RANK[event.status],
            event.timestamp,
            event.event_id,
        )
        if not row["applied"]:
            logger.info(
                "event %s (%s) for call %s arrived out of order; state stays %s",
                event.event_id, event.status, event.call_id, row["status"],
            )
        return IngestResult(
            event_id=event.event_id,
            call_id=event.call_id,
            duplicate=False,
            applied=row["applied"],
            current_status=row["status"],
        )


async def _duplicate_result(conn: asyncpg.Connection, event: WebhookEvent) -> IngestResult:
    row = await conn.fetchrow(_DUPLICATE_LOOKUP, event.event_id)
    stored = (row["call_id"], row["status"], row["event_ts"])
    if stored != (event.call_id, event.status.value, event.timestamp):
        # Same event_id, different content: the provider broke its contract. Keep the
        # first version (the log is immutable) but make it visible.
        logger.warning(
            "event_id %s redelivered with a different payload; keeping the original %s",
            event.event_id, stored,
        )
    logger.info("duplicate event %s ignored", event.event_id)
    return IngestResult(
        event_id=event.event_id,
        call_id=row["call_id"],
        duplicate=True,
        applied=False,
        current_status=row["current_status"],
    )


async def get_call(pool: asyncpg.Pool, call_id: str) -> CallState | None:
    row = await pool.fetchrow(
        """
        SELECT call_id, status, status_ts, status_event_id, event_count, first_seen_at, updated_at
        FROM calls WHERE call_id = $1
        """,
        call_id,
    )
    if row is None:
        return None
    return CallState(
        call_id=row["call_id"],
        status=row["status"],
        status_timestamp=row["status_ts"],
        status_event_id=row["status_event_id"],
        event_count=row["event_count"],
        first_seen_at=row["first_seen_at"],
        updated_at=row["updated_at"],
    )


async def list_call_events(pool: asyncpg.Pool, call_id: str) -> list[CallEvent]:
    rows = await pool.fetch(
        """
        SELECT event_id, status, event_ts, metadata, received_at
        FROM call_events WHERE call_id = $1
        ORDER BY event_ts, received_at
        """,
        call_id,
    )
    return [
        CallEvent(
            event_id=r["event_id"],
            status=r["status"],
            timestamp=r["event_ts"],
            metadata=r["metadata"],
            received_at=r["received_at"],
        )
        for r in rows
    ]
