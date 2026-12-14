import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

MAX_METADATA_BYTES = 16 * 1024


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

    @field_validator("event_id", "call_id")
    @classmethod
    def _no_control_characters(cls, value: str) -> str:
        # Postgres TEXT rejects NUL (would surface as a 500), and newlines etc. would
        # let a caller forge log lines. Real provider IDs never contain these.
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("must not contain control characters")
        return value

    @field_validator("metadata", mode="before")
    @classmethod
    def _null_metadata_is_empty(cls, value: Any) -> Any:
        return {} if value is None else value

    @field_validator("metadata")
    @classmethod
    def _metadata_storable(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            # allow_nan=False: NaN/Infinity parse as JSON in Python but JSONB rejects them.
            encoded = json.dumps(value, allow_nan=False)
        except ValueError:
            raise ValueError("must not contain NaN or Infinity") from None
        if len(encoded.encode()) > MAX_METADATA_BYTES:
            raise ValueError(f"must be at most {MAX_METADATA_BYTES} bytes as JSON")
        if "\\u0000" in encoded:  # JSONB cannot store NUL characters
            raise ValueError("must not contain NUL characters")
        return value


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
