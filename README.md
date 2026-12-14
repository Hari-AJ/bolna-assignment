# Call Status Service

Receives call-status webhooks from telephony providers and reports the current state of
any call correctly, even when events arrive **duplicated** or **out of order**.

Python 3.12 · FastAPI · PostgreSQL 16 · asyncpg

---

## Run it

Pick one. Neither requires PostgreSQL installed on your machine.

### Option A: Docker (recommended)

```bash
docker compose up --build
```

API on http://localhost:8000, with interactive docs at http://localhost:8000/docs.

```bash
docker compose run --rm app pytest     # run the tests (uses a separate calls_test DB)
docker compose down -v                 # stop and delete the data volume
```

### Option B: No Docker (embedded Postgres)

Requires Python 3.12+. [`pgserver`](https://pypi.org/project/pgserver/) ships real
PostgreSQL binaries inside a pip wheel (Windows, macOS, Linux), so nothing else needs to be installed.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-local.txt
python run.py                      # starts Postgres in ./.pgdata, then the API on :8000
pytest                             # tests use their own embedded instance in ./.pgdata-test
```

`run.py` is the single entry point for both options: if `DATABASE_URL` is set (Docker
does this) it uses that database, otherwise it starts the embedded one. To use your own
Postgres instead, set `DATABASE_URL=postgresql://user:pass@host:5432/db`.

---

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/webhooks/call-status` | Receive an event. Always `200` for valid payloads, including duplicates. `422` for invalid ones, `413` for bodies over 64 KiB. |
| `GET` | `/calls/{call_id}` | Current state of a call. `404` if the call is unknown. |
| `GET` | `/calls/{call_id}/events` | Every distinct event for the call, ordered by provider timestamp. |
| `GET` | `/health` | Liveness check, including the database. |

```bash
curl -X POST localhost:8000/webhooks/call-status -H 'content-type: application/json' \
  -d '{"event_id":"evt_2","call_id":"call_xyz","status":"completed","timestamp":"2024-01-15T10:30:00Z","metadata":{}}'
# {"event_id":"evt_2","call_id":"call_xyz","duplicate":false,"applied":true,"current_status":"completed"}

curl -X POST localhost:8000/webhooks/call-status -H 'content-type: application/json' \
  -d '{"event_id":"evt_1","call_id":"call_xyz","status":"in-progress","timestamp":"2024-01-15T10:29:00Z","metadata":{}}'
# {"event_id":"evt_1","call_id":"call_xyz","duplicate":false,"applied":false,"current_status":"completed"}

curl localhost:8000/calls/call_xyz
# {"call_id":"call_xyz","status":"completed","status_timestamp":"2024-01-15T10:30:00Z",
#  "status_event_id":"evt_2","event_count":2,"first_seen_at":"...","updated_at":"..."}
```

The webhook response says what happened. `duplicate` means this `event_id` was already
received. `applied` means the event changed the call's state; it's `false` for a late,
out-of-order event.

---

## Key decisions

### Data model

Two tables (`migrations/001_init.sql`):

- **`call_events`**: an append-only log of every distinct event, with `event_id` as the
  primary key. It's the source of truth and the audit trail. The current state can always
  be rebuilt from it.
- **`calls`**: one row per call holding the current state, plus the key used to order
  events (`status_rank`, `status_ts`) and the event that set it (`status_event_id`).

Both are written in **one transaction**, so the log and the state can't disagree.

### How duplicates are handled

```sql
INSERT INTO call_events (...) VALUES (...) ON CONFLICT (event_id) DO NOTHING RETURNING event_id
```

If no row comes back, the event was already seen. The service skips the state update and
returns `200` with `duplicate: true`.

- **Concurrency-safe:** if the same event is delivered twice at the same moment, the
  unique index lets exactly one insert succeed. There are no check-then-insert races and
  no application locks. Tested with 20 concurrent copies of one event.
- **A duplicate still gets `200`, not `409`.** Providers retry anything that isn't 2xx,
  and redelivery is normal, so an error response would only cause more retries.
- **Same `event_id` with a different payload:** the first version is kept, because the
  log is immutable, and a warning is logged. The provider has broken its own contract,
  and silently overwriting history would be worse.

### How ordering is handled

Each status has a **rank** in the call lifecycle:

| initiated | ringing | in-progress | completed | failed |
|---|---|---|---|---|
| 0 | 1 | 2 | 3 | 3 |

The state update is one conditional upsert. The stored status changes only if the
incoming event's `(rank, timestamp)` is greater than the stored one:

```sql
INSERT INTO calls AS c (...) VALUES (...)
ON CONFLICT (call_id) DO UPDATE SET
  status = CASE WHEN (EXCLUDED.status_rank, EXCLUDED.status_ts) > (c.status_rank, c.status_ts)
                THEN EXCLUDED.status ELSE c.status END, ...
```

- **Rank beats timestamp.** The lifecycle only moves forward, but provider clocks can
  drift. If `in-progress` arrives with a later timestamp than `completed`, the call stays
  `completed`. It never goes back to an earlier status.
- **The timestamp breaks ties within a rank.** The only real case is `completed` vs
  `failed`, both final. The one with the later timestamp wins, whatever order they arrive
  in. If they have identical timestamps, the first to arrive is kept.
- **Late events are not discarded.** They are stored in the log and visible at
  `/calls/{id}/events`, and returned with `applied: false`.
- **Skipped statuses are fine**, e.g. `initiated` going straight to `failed`. Ranks only
  need to increase, not go up one step at a time.
- **Concurrency-safe:** Postgres locks the `calls` row during `ON CONFLICT DO UPDATE`, so
  concurrent events for one call are applied one at a time. The comparison makes the
  result independent of order. Tested with all 24 arrival orders of a full lifecycle, and
  with concurrent delivery.

### Other choices

- **Timestamps must include a timezone** (`422` otherwise). Without one, events can't
  be ordered reliably.
- **Unknown extra fields are ignored**, so providers can add fields without breaking us.
  Unknown *statuses* are rejected with `422`. A status we don't understand can't be
  ranked, and storing it would mean guessing.
- **Every input is checked before it reaches the database**, so bad input gets a `422`
  and never a `500`. That covers control characters in IDs (Postgres can't store NUL;
  newlines would let a caller forge log lines), NUL, `NaN` and `Infinity` in metadata
  (JSONB rejects them), and metadata over 16 KiB. `metadata: null` is treated as `{}`.
  Validation errors say where and why, but don't echo the payload back.
- **Request bodies are capped at 64 KiB** (`413`), including chunked uploads, so a single
  request can't exhaust memory.
- **asyncpg with plain SQL, no ORM.** The correctness lives in two SQL statements, and
  writing them out in full keeps them easy to review.
- **Tests run against real Postgres**, never SQLite or mocks, because the guarantees come
  from Postgres's behaviour. `pgserver` makes that cheap even without Docker.

---

## Project layout

```
app/
  main.py         FastAPI app and lifespan (connection pool)
  api.py          routes
  schemas.py      request/response models, status ranks
  service.py      ingest logic: dedupe and ordering SQL
  db.py           pool and migration runner
  embedded_pg.py  pgserver wrapper for running without Docker
  limits.py       request body size limit (413)
migrations/       idempotent SQL, applied at startup
tests/            duplicates, ordering, concurrency, validation
run.py            single entry point (Docker and local)
```

---

## Known gaps

- **No webhook authentication.** Real providers sign their payloads (HMAC), and anyone
  who can reach the port could post events. To limit that, Docker publishes the API on
  `127.0.0.1` only.
- **Local-only credentials.** The Compose database password (`calls`) and the embedded
  Postgres (passwordless, on `127.0.0.1`) are for local development. The Compose
  database port isn't published at all.
- **No rate limiting.** Each request costs at most one small transaction, but a flood
  would still reach the database. In production that belongs in the gateway or load
  balancer.
- **Migrations are idempotent SQL files, not a migration tool.** That's fine for one
  schema version. Changing the schema later needs Alembic or a similar tool.
- **No pagination** on `/calls/{id}/events`. That's fine for a call's handful of events,
  but not for anything unbounded.
- **Statuses outside the five known ones are rejected.** If a provider adds one (e.g.
  `busy`, `no-answer`), it must be added to the rank table first.
- **The `completed` vs `failed` tie-break is a policy choice.** I chose "later timestamp
  wins". If a provider's semantics say otherwise, e.g. `failed` should always override,
  it's a one-line change to the ranks.

## With more time

**Acknowledge fast, process asynchronously.** Right now the webhook does the full write
(log insert and state upsert) before replying. With more time I'd have the endpoint only
write the raw payload to an inbox table (or a queue) and return `200` straight away. A
worker would then apply the dedupe and ordering logic. That separates our processing
time and database health from the provider's retry timeouts. It would also let us accept
and keep events we can't parse yet, instead of rejecting them with `422`.

Also:
- Verify webhook signatures.
- Add metrics on duplicate and out-of-order rates per provider.
- Alert on calls stuck in a non-final state.
- Use Alembic for migrations.
