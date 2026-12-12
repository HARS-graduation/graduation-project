"""Request/response models. These are the executable version of the API contract.

Field names match the agreed event contract exactly (see docs/api-contract.md).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

EventType = Literal[
    "fight",
    "smoking",
    "camera_disconnected",
    "camera_frozen",
    "person_handoff",
]

AlertStatus = Literal["new", "confirmed", "dismissed"]

CameraStatus = Literal["online", "offline", "frozen", "unknown"]

FightSeverity = Literal["low", "medium", "high", "critical"]

FightStatus = Literal["active", "confirmed", "dismissed", "resolved"]

FightReviewStatus = Literal["confirmed", "dismissed", "resolved"]

FightAlertType = Literal["fight_alert", "fight_update"]

# AI services may miss the clock by a small amount; anything further ahead is a bug.
MAX_CLOCK_SKEW = timedelta(minutes=5)


class AlertCreate(BaseModel):
    """Payload posted by an AI service or the health monitor."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID = Field(
        description="Client-generated UUIDv4/v7. Used as an idempotency key."
    )
    event_type: EventType
    camera_id: str = Field(min_length=1, max_length=64)
    timestamp: AwareDatetime = Field(
        description="When the event happened, ISO-8601 with offset (UTC preferred)."
    )
    confidence: float = Field(ge=0.0, le=1.0)
    track_id: str | None = Field(default=None, max_length=64)
    global_id: str | None = Field(default=None, max_length=64)
    clip_uri: str | None = Field(default=None, max_length=1024)
    snapshot_uri: str | None = Field(default=None, max_length=1024)
    reason: str | None = Field(default=None, max_length=500)
    status: AlertStatus = Field(
        default="new",
        description="Only 'new' is accepted on creation; operators change it later.",
    )

    @field_validator("timestamp")
    @classmethod
    def _normalise_timestamp(cls, value: datetime) -> datetime:
        value = value.astimezone(timezone.utc)
        if value > datetime.now(timezone.utc) + MAX_CLOCK_SKEW:
            raise ValueError("timestamp is more than 5 minutes in the future")
        return value

    @field_validator("status")
    @classmethod
    def _only_new_is_creatable(cls, value: str) -> str:
        if value != "new":
            raise ValueError("a new alert must be created with status 'new'")
        return value

    @field_validator("camera_id")
    @classmethod
    def _strip_camera_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("camera_id cannot be empty or whitespace")
        return stripped

    @field_validator(
        "track_id", "global_id", "clip_uri", "snapshot_uri", "reason", mode="before"
    )
    @classmethod
    def _strip_optional_strings(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value


class AlertStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmed", "dismissed"]
    note: str | None = Field(default=None, max_length=500)


class AlertAccepted(BaseModel):
    event_id: UUID
    status: AlertStatus
    duplicate: bool = Field(
        description="True when this event_id had already been stored; the request was ignored."
    )
    received_at: datetime


class AlertOut(BaseModel):
    event_id: UUID
    event_type: EventType
    camera_id: str
    camera_name: str | None = None
    zone: str | None = None
    timestamp: datetime
    confidence: float
    track_id: str | None = None
    global_id: str | None = None
    clip_uri: str | None = None
    snapshot_uri: str | None = None
    reason: str | None = None
    status: AlertStatus
    status_by: str | None = None
    status_at: datetime | None = None
    received_at: datetime


class AlertPage(BaseModel):
    items: list[AlertOut]
    total: int
    limit: int
    offset: int


class CameraCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    zone: str = Field(min_length=1, max_length=120)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    stream_path: str = Field(min_length=1, max_length=120)
    fps_target: float = Field(default=25.0, gt=0, le=120)
    is_active: bool = True

    @field_validator("camera_id", "name", "zone", "stream_path", mode="before")
    @classmethod
    def _strip_required_strings(cls, value):
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("cannot be empty or whitespace")
            return stripped
        return value


class CameraOut(BaseModel):
    camera_id: str
    name: str
    zone: str
    latitude: float
    longitude: float
    stream_path: str
    fps_target: float
    status: CameraStatus
    is_active: bool
    last_seen_at: datetime | None = None
    created_at: datetime


class TrackedPerson(BaseModel):
    """One person in a tracking frame: appearance only, no face data."""

    model_config = ConfigDict(extra="forbid")

    track_id: int | str
    global_id: str | None = Field(default=None, max_length=64)
    bbox: list[float] = Field(
        min_length=4,
        max_length=4,
        description=(
            "Bounding box [x1, y1, x2, y2] in pixels. Requires x1, y1 >= 0, "
            "x2 > x1, y2 > y1, and coordinates inside frame_width/frame_height "
            "when those are provided."
        ),
    )
    confidence: float = Field(ge=0.0, le=1.0)
    class_name: str = Field(default="person", min_length=1, max_length=64)

    @field_validator("track_id", mode="before")
    @classmethod
    def _normalise_track_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("track_id must be an integer or a string")
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("track_id cannot be empty or whitespace")
            return stripped
        return value

    @field_validator("global_id", mode="before")
    @classmethod
    def _strip_global_id(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value

    @field_validator("class_name", mode="before")
    @classmethod
    def _strip_class_name(cls, value):
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("class_name cannot be empty or whitespace")
            return stripped
        return value

    @field_validator("bbox")
    @classmethod
    def _check_bbox(cls, value: list[float]) -> list[float]:
        if not all(math.isfinite(item) for item in value):
            raise ValueError("bbox values must be finite numbers")
        x1, y1, x2, y2 = value
        if x1 < 0 or y1 < 0:
            raise ValueError("bbox coordinates cannot be negative")
        if x2 <= x1 or y2 <= y1:
            raise ValueError("bbox must satisfy x2 > x1 and y2 > y1")
        return value


class TrackingFrameIngest(BaseModel):
    """One frame of tracking output posted by the AI pipeline."""

    model_config = ConfigDict(extra="forbid")

    camera_id: str = Field(min_length=1, max_length=64)
    timestamp: AwareDatetime = Field(
        description="Frame time, ISO-8601 with offset; stored as UTC."
    )
    frame_id: int | None = Field(default=None, ge=0)
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    tracks: list[TrackedPerson] = Field(default_factory=list)

    @field_validator("camera_id")
    @classmethod
    def _strip_camera_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("camera_id cannot be empty or whitespace")
        return stripped

    @field_validator("timestamp")
    @classmethod
    def _normalise_timestamp(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _bbox_within_frame(self):
        if self.frame_width is not None:
            for track in self.tracks:
                if track.bbox[2] > self.frame_width:
                    raise ValueError("bbox x2 exceeds frame_width")
        if self.frame_height is not None:
            for track in self.tracks:
                if track.bbox[3] > self.frame_height:
                    raise ValueError("bbox y2 exceeds frame_height")
        return self


class TrackingIngestResponse(BaseModel):
    status: str = "accepted"
    camera_id: str
    timestamp: datetime
    tracks_received: int


class TrackingFrameOut(BaseModel):
    camera_id: str
    timestamp: datetime
    frame_id: int | None = None
    frame_width: int | None = None
    frame_height: int | None = None
    tracks: list[TrackedPerson] = Field(default_factory=list)
    received_at: datetime


class FightBoundingBox(BaseModel):
    """One fight evidence box in pixel coordinates."""

    model_config = ConfigDict(extra="forbid")

    x1: float = Field(ge=0)
    y1: float = Field(ge=0)
    x2: float = Field(ge=0)
    y2: float = Field(ge=0)
    track_id: int | str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("x1", "y1", "x2", "y2")
    @classmethod
    def _finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("bounding box coordinates must be finite numbers")
        return value

    @field_validator("track_id", mode="before")
    @classmethod
    def _normalise_track_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("track_id must be an integer or a string")
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("track_id cannot be empty or whitespace")
            return stripped
        return value

    @field_validator("x2")
    @classmethod
    def _x2_after_x1(cls, value: float, info) -> float:
        x1 = info.data.get("x1")
        if x1 is not None and value <= x1:
            raise ValueError("bounding box must satisfy x2 > x1")
        return value

    @field_validator("y2")
    @classmethod
    def _y2_after_y1(cls, value: float, info) -> float:
        y1 = info.data.get("y1")
        if y1 is not None and value <= y1:
            raise ValueError("bounding box must satisfy y2 > y1")
        return value


class FightMetadata(BaseModel):
    """Optional model diagnostics; unknown keys are kept for forward compatibility."""

    model_config = ConfigDict(extra="allow")

    model_name: str | None = Field(default=None, max_length=120)
    fps: float | None = Field(default=None, gt=0)
    duration_sec: float | None = Field(default=None, ge=0)
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class FightEventCreate(BaseModel):
    """One fight detection event posted by the AI pipeline."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(pattern=r"^\d+\.\d+$")
    event_id: str = Field(min_length=1, max_length=128)
    camera_id: str = Field(
        min_length=1, max_length=64, pattern=r"^CAM-[A-Za-z0-9_-]+$"
    )
    timestamp: AwareDatetime = Field(
        description="Detection time, ISO-8601 with offset; stored as UTC."
    )
    start_time: AwareDatetime | None = None
    end_time: AwareDatetime | None = None
    frame_id: int | None = Field(default=None, ge=0)
    confidence: float = Field(ge=0.0, le=1.0)
    severity: FightSeverity
    status: FightStatus = "active"
    involved_track_ids: list[int | str] = Field(default_factory=list)
    bounding_boxes: list[FightBoundingBox] = Field(default_factory=list)
    clip_url: str | None = Field(default=None, max_length=1024)
    snapshot_url: str | None = Field(default=None, max_length=1024)
    metadata: FightMetadata | None = None

    @field_validator("event_id")
    @classmethod
    def _strip_event_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("event_id cannot be empty or whitespace")
        return stripped

    @field_validator("timestamp", "start_time", "end_time")
    @classmethod
    def _normalise_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.astimezone(timezone.utc)

    @field_validator("involved_track_ids")
    @classmethod
    def _check_involved_track_ids(cls, value: list[int | str]) -> list[int | str]:
        normalised: list[int | str] = []
        for item in value:
            if isinstance(item, bool):
                raise ValueError("involved_track_ids must be integers or strings")
            if isinstance(item, str):
                stripped = item.strip()
                if not stripped:
                    raise ValueError("involved_track_ids cannot contain blanks")
                if len(stripped) > 64:
                    raise ValueError("each involved track ID is at most 64 characters")
                normalised.append(stripped)
            else:
                normalised.append(item)
        if len(set(normalised)) != len(normalised):
            raise ValueError("involved_track_ids must be unique")
        return normalised

    @model_validator(mode="after")
    def _check_time_window(self):
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.end_time < self.start_time
        ):
            raise ValueError("end_time cannot be earlier than start_time")
        return self


class FightEventOut(FightEventCreate):
    received_at: datetime
    reviewed_by: str | None = Field(default=None, max_length=64)
    reviewed_at: datetime | None = None


class FightIngestResponse(BaseModel):
    status: str = "accepted"
    event_id: str
    camera_id: str
    duplicate: bool = False
    received_at: datetime


class FightListResponse(BaseModel):
    items: list[FightEventOut]
    total: int
    limit: int
    offset: int


class FightReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: FightReviewStatus
    note: str | None = Field(default=None, max_length=500)


class FightAlertEnvelope(BaseModel):
    type: FightAlertType
    event: FightEventOut
    timestamp: AwareDatetime
