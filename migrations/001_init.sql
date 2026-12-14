-- Idempotent: safe to run on every startup.

-- Append-only log of every *distinct* event we have accepted.
-- The primary key on event_id is what makes redelivered events a no-op.
CREATE TABLE IF NOT EXISTS call_events (
    event_id    TEXT PRIMARY KEY,
    call_id     TEXT        NOT NULL,
    status      TEXT        NOT NULL
                CHECK (status IN ('initiated', 'ringing', 'in-progress', 'completed', 'failed')),
    event_ts    TIMESTAMPTZ NOT NULL,              -- provider's timestamp
    metadata    JSONB       NOT NULL DEFAULT '{}'::jsonb,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now() -- our arrival time
);

CREATE INDEX IF NOT EXISTS ix_call_events_call_id_ts ON call_events (call_id, event_ts);

-- Current state per call: a projection of call_events that only moves forward.
-- status_rank/status_ts are the ordering key: (rank, ts) of the event that set the status.
CREATE TABLE IF NOT EXISTS calls (
    call_id         TEXT PRIMARY KEY,
    status          TEXT        NOT NULL,
    status_rank     SMALLINT    NOT NULL,
    status_ts       TIMESTAMPTZ NOT NULL,
    status_event_id TEXT        NOT NULL REFERENCES call_events (event_id),
    event_count     INTEGER     NOT NULL,
    first_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
