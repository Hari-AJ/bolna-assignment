import asyncio

from tests.conftest import LIFECYCLE, make_event, post_event


async def test_same_event_twice_is_stored_once(client):
    event = make_event("evt_1", "ringing", "2024-01-15T10:00:05Z")

    first = await post_event(client, event)
    second = await post_event(client, event)

    assert first["duplicate"] is False and first["applied"] is True
    assert second["duplicate"] is True and second["applied"] is False
    assert second["current_status"] == "ringing"

    call = (await client.get("/calls/call_1")).json()
    assert call["event_count"] == 1
    assert len((await client.get("/calls/call_1/events")).json()) == 1


async def test_redelivered_old_event_does_not_regress_state(client):
    for event in LIFECYCLE:
        await post_event(client, event)

    # The provider retries "ringing" long after the call finished.
    result = await post_event(client, LIFECYCLE[1])

    assert result["duplicate"] is True
    assert result["current_status"] == "completed"
    call = (await client.get("/calls/call_1")).json()
    assert call["status"] == "completed"
    assert call["event_count"] == 4


async def test_concurrent_duplicates_are_stored_exactly_once(client):
    event = make_event("evt_1", "in-progress", "2024-01-15T10:00:15Z")

    results = await asyncio.gather(*(post_event(client, event) for _ in range(20)))

    assert sum(not r["duplicate"] for r in results) == 1
    assert (await client.get("/calls/call_1")).json()["event_count"] == 1


async def test_same_event_id_with_different_payload_keeps_original(client):
    await post_event(client, make_event("evt_1", "ringing", "2024-01-15T10:00:05Z"))

    result = await post_event(client, make_event("evt_1", "completed", "2024-01-15T10:05:00Z"))

    assert result["duplicate"] is True
    assert (await client.get("/calls/call_1")).json()["status"] == "ringing"
