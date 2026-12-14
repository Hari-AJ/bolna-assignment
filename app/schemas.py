from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class CallStatus(StrEnum):
    INITIATED = "initiated"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    FAILED = "failed"


# Lifecycle position. A call's state may only move to a higher rank; completed and
# failed are both terminal (same rank), so the later timestamp decides between them.
STATUS_RANK: dict[CallStatus, int] = {
    CallStatus.INITIATED: 0,
    CallStatus.RINGING: 1,
    CallStatus.IN_PROGRESS: 2,
    CallStatus.COMPLETED: 3,
    CallStatus.FAILED: 3,
}


class WebhookEvent(BaseModel):
    # Providers add fields over time; unknown fields are ignored rather than rejected.
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=1, max_length=255)
    call_id: str = Field(min_length=1, max_length=255)
    status: CallStatus
    # Must carry a timezone: a naive timestamp can't be ordered reliably.
    timestamp: AwareDatetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class IngestResult(BaseModel):
    event_id: str
    call_id: str
    duplicate: bool = Field(description="True if this event_id was already received; nothing changed.")
    applied: bool = Field(description="True if this event changed the call's current status.")
    current_status: CallStatus


class CallState(BaseModel):
    call_id: str
    status: CallStatus
    status_timestamp: datetime = Field(description="Provider timestamp of the event that set the status.")
    status_event_id: str
    event_count: int = Field(description="Distinct events received for this call.")
    first_seen_at: datetime
    updated_at: datetime


class CallEvent(BaseModel):
    event_id: str
    status: CallStatus
    timestamp: datetime
    metadata: dict[str, Any]
    received_at: datetime
