import pytest

from tests.conftest import LIFECYCLE, make_event, post_event


async def test_unknown_call_returns_404(client):
    assert (await client.get("/calls/nope")).status_code == 404
    assert (await client.get("/calls/nope/events")).status_code == 404


@pytest.mark.parametrize(
    "field, value",
    [
        ("status", "answered"),  # not a known status
        ("timestamp", "2024-01-15T10:30:00"),  # no timezone: can't be ordered safely
        ("timestamp", "not-a-date"),
        ("event_id", ""),
        ("event_id", "evt\x00null"),  # Postgres TEXT can't store NUL: must be a 422, not a 500
        ("call_id", "call\nFAKE LOG LINE"),  # log forging
        ("metadata", {"note": "a\x00b"}),  # JSONB can't store NUL
        ("metadata", {"blob": "x" * 20_000}),  # over the metadata limit
        ("metadata", ["not", "an", "object"]),
    ],
)
async def test_invalid_payload_is_rejected(client, field, value):
    event = make_event("evt_1", "ringing", "2024-01-15T10:00:05Z")
    event[field] = value

    resp = await client.post("/webhooks/call-status", json=event)

    assert resp.status_code == 422


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
async def test_non_finite_numbers_in_metadata_are_rejected(client, literal):
    # Python's JSON parser accepts these, JSONB does not: must be a 422, not a 500.
    body = (
        '{"event_id":"evt_1","call_id":"call_1","status":"ringing",'
        f'"timestamp":"2024-01-15T10:00:05Z","metadata":{{"x":{literal}}}}}'
    )
    resp = await client.post(
        "/webhooks/call-status", content=body, headers={"content-type": "application/json"}
    )
    assert resp.status_code == 422


async def test_null_metadata_is_treated_as_empty(client):
    event = make_event("evt_1", "ringing", "2024-01-15T10:00:05Z")
    event["metadata"] = None
    await post_event(client, event)

    assert (await client.get("/calls/call_1/events")).json()[0]["metadata"] == {}


async def test_oversized_body_is_rejected_by_content_length(client):
    resp = await client.post(
        "/webhooks/call-status",
        content=b"{" + b" " * 100_000 + b"}",
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 413


async def test_oversized_chunked_body_is_rejected(client):
    # No Content-Length: the limit must still apply while the body streams in.
    async def chunks():
        for _ in range(100):
            yield b" " * 1024

    resp = await client.post(
        "/webhooks/call-status", content=chunks(), headers={"content-type": "application/json"}
    )
    assert resp.status_code == 413


async def test_health_reports_503_when_database_is_down(client, pool):
    await pool.close()
    resp = await client.get("/health")
    assert resp.status_code == 503


async def test_events_are_listed_in_timestamp_order_with_metadata(client):
    for i in (3, 1, 0, 2):
        await post_event(client, LIFECYCLE[i])
    await post_event(client, make_event("evt_5", "completed", "2024-01-15T10:06:00Z", duration=300))

    events = (await client.get("/calls/call_1/events")).json()

    assert [e["event_id"] for e in events] == ["evt_1", "evt_2", "evt_3", "evt_4", "evt_5"]
    assert events[-1]["metadata"] == {"duration": 300}


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
