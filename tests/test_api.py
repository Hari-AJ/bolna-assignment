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
    ],
)
async def test_invalid_payload_is_rejected(client, field, value):
    event = make_event("evt_1", "ringing", "2024-01-15T10:00:05Z")
    event[field] = value

    resp = await client.post("/webhooks/call-status", json=event)

    assert resp.status_code == 422


async def test_events_are_listed_in_timestamp_order_with_metadata(client):
    for i in (3, 1, 0, 2):
        await post_event(client, LIFECYCLE[i])
    await post_event(client, make_event("evt_5", "completed", "2024-01-15T10:06:00Z", duration=300))

    events = (await client.get("/calls/call_1/events")).json()

    assert [e["event_id"] for e in events] == ["evt_1", "evt_2", "evt_3", "evt_4", "evt_5"]
    assert events[-1]["metadata"] == {"duration": 300}


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
