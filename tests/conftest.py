"""Tests run against real PostgreSQL: the correctness relies on Postgres semantics
(ON CONFLICT, row locks), so SQLite or mocks would prove nothing.

* TEST_DATABASE_URL set (Docker Compose sets it): use that database.
* Otherwise: start an embedded Postgres (pgserver) in ./.pgdata-test.

DATABASE_URL is deliberately NOT used, so tests never truncate real data.
"""

import os
from pathlib import Path

import httpx
import pytest

from app.db import create_pool
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    from app.embedded_pg import start_embedded_postgres, stop_embedded_postgres

    data_dir = ROOT / ".pgdata-test"
    yield start_embedded_postgres(data_dir)
    stop_embedded_postgres(data_dir)


@pytest.fixture
async def pool(database_url):
    pool = await create_pool(database_url)
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE calls, call_events")
    yield pool
    await pool.close()


@pytest.fixture
async def client(pool):
    app = create_app()
    app.state.pool = pool  # httpx's ASGITransport doesn't run lifespan; inject directly
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def make_event(event_id: str, status: str, ts: str, call_id: str = "call_1", **metadata) -> dict:
    return {
        "event_id": event_id,
        "call_id": call_id,
        "status": status,
        "timestamp": ts,
        "metadata": metadata,
    }


# A complete, well-ordered lifecycle for call_1.
LIFECYCLE = [
    make_event("evt_1", "initiated", "2024-01-15T10:00:00Z"),
    make_event("evt_2", "ringing", "2024-01-15T10:00:05Z"),
    make_event("evt_3", "in-progress", "2024-01-15T10:00:15Z"),
    make_event("evt_4", "completed", "2024-01-15T10:05:00Z"),
]


async def post_event(client: httpx.AsyncClient, event: dict) -> dict:
    resp = await client.post("/webhooks/call-status", json=event)
    assert resp.status_code == 200, resp.text
    return resp.json()
