import json
import logging
from pathlib import Path

import asyncpg

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
# Arbitrary constant: serialises migrations if several app processes start at once.
_MIGRATION_LOCK_ID = 7_400_001


async def _init_connection(conn: asyncpg.Connection) -> None:
    # Let asyncpg take/return plain dicts for JSONB columns.
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def run_migrations(pool: asyncpg.Pool) -> None:
    """Apply every migrations/*.sql in name order. Files are written to be idempotent."""
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _MIGRATION_LOCK_ID)
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            logger.info("applying migration %s", path.name)
            await conn.execute(path.read_text(encoding="utf-8"))


async def create_pool(dsn: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10, init=_init_connection)
    await run_migrations(pool)
    return pool
