import asyncio
import itertools

import pytest

from tests.conftest import LIFECYCLE, make_event, post_event


async def test_completed_before_in_progress_stays_completed(client):
    completed = make_event("evt_4", "completed", "2024-01-15T10:05:00Z")
    in_progress = make_event("evt_3", "in-progress", "2024-01-15T10:00:15Z")

    await post_event(client, completed)
    late = await post_event(client, in_progress)

    assert late["duplicate"] is False  # it's a new event: stored in the log...
    assert late["applied"] is False  # ...but doesn't move the state backwards
    call = (await client.get("/calls/call_1")).json()
    assert call["status"] == "completed"
    assert call["status_event_id"] == "evt_4"
    assert call["event_count"] == 2


@pytest.mark.parametrize(
    "order", list(itertools.permutations(range(4))), ids=lambda o: "-".join(map(str, o))
)
async def test_any_arrival_order_ends_completed(client, order):
    for i in order:
        await post_event(client, LIFECYCLE[i])

    call = (await client.get("/calls/call_1")).json()
    assert call["status"] == "completed"
    assert call["event_count"] == 4


async def test_concurrent_out_of_order_events_end_completed(client):
    shuffled = [LIFECYCLE[3], LIFECYCLE[0], LIFECYCLE[2], LIFECYCLE[1]]
    await asyncio.gather(*(post_event(client, e) for e in shuffled))

    call = (await client.get("/calls/call_1")).json()
    assert call["status"] == "completed"
    assert call["event_count"] == 4


async def test_status_rank_beats_skewed_timestamp(client):
    # Provider clock skew: "in-progress" carries a LATER timestamp than "completed".
    # Lifecycle position wins; a finished call never goes back to in-progress.
    await post_event(client, make_event("evt_4", "completed", "2024-01-15T10:05:00Z"))
    await post_event(client, make_event("evt_3", "in-progress", "2024-01-15T10:06:00Z"))

    assert (await client.get("/calls/call_1")).json()["status"] == "completed"


@pytest.mark.parametrize("failed_first", [True, False])
async def test_conflicting_terminal_statuses_latest_timestamp_wins(client, failed_first):
    completed = make_event("evt_c", "completed", "2024-01-15T10:05:00Z")
    failed = make_event("evt_f", "failed", "2024-01-15T10:05:30Z")
    events = [failed, completed] if failed_first else [completed, failed]

    for event in events:
        await post_event(client, event)

    assert (await client.get("/calls/call_1")).json()["status"] == "failed"


async def test_identical_rank_and_timestamp_keeps_first_arrival(client):
    await post_event(client, make_event("evt_c", "completed", "2024-01-15T10:05:00Z"))
    result = await post_event(client, make_event("evt_f", "failed", "2024-01-15T10:05:00Z"))

    assert result["applied"] is False
    assert (await client.get("/calls/call_1")).json()["status"] == "completed"


async def test_skipped_states_are_allowed(client):
    await post_event(client, make_event("evt_1", "initiated", "2024-01-15T10:00:00Z"))
    result = await post_event(client, make_event("evt_2", "failed", "2024-01-15T10:00:30Z"))

    assert result["applied"] is True
    assert (await client.get("/calls/call_1")).json()["status"] == "failed"


async def test_calls_are_independent(client):
    await post_event(client, make_event("a1", "completed", "2024-01-15T10:05:00Z", call_id="call_a"))
    await post_event(client, make_event("b1", "ringing", "2024-01-15T10:00:05Z", call_id="call_b"))

    assert (await client.get("/calls/call_a")).json()["status"] == "completed"
    assert (await client.get("/calls/call_b")).json()["status"] == "ringing"
