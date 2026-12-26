"""Phase 02-B M0: versioned detector transport contracts.

These schemas define the wire format for detector events and heartbeats.
Event envelopes are schema_version 1; heartbeats are schema_version 2
(added in the M2 targeted completion: an independent per-session
``heartbeat_sequence`` plus the server-issued ``session_generation``
from session registration, so retransmissions and delayed traffic are
distinguishable from genuine new beats/sessions using contract fields
alone). They are intentionally backend-independent: the same field
names and validation rules must be mirrored by the detector client
once PR #16 merges. No endpoint consumes them yet (M2); this module only
establishes and validates the contract so backend behaviour can be tested
against synthetic fixtures before any detector exists.

Freshness / validity clocks (kept separate by design):

- ``DETECTION_FRESHNESS_SECONDS`` / ``ABSOLUTE_ALERT_CEILING_SECONDS``:
  300 s is an absolute safety ceiling on how old a ``match_found`` may be
  when it arrives and how long an alert may ever be shown as live. It is
  NOT a default actionable lifetime and NOT an assumed CS2 countdown.
- ``DEFAULT_ALERT_VALIDITY_SECONDS``: the server policy default for how
  long a freshly accepted alert is actionable/displayed before it must be
  re-validated (heartbeat freshness + validity cap). The ceiling still
  bounds it from above; a future change of the default never relaxes the
  ceiling.
- ``HEARTBEAT_FRESHNESS_SECONDS``: a heartbeat is fresh for 90 s.
- ``NOTIFICATION_VALIDITY_SECONDS``: a dispatched notification is only
  valid for the remaining alert validity at dispatch time (never longer
  than the alert itself, never longer than the ceiling).
- ``DEDUP_TTL_SECONDS`` (30 d) and ``EVENT_RETENTION_SECONDS`` (90 d) are
  independent of the above; deduplication and retention never extend
  alert validity.
"""

import math
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1
HEARTBEAT_SCHEMA_VERSION = 2
DETECTION_FRESHNESS_SECONDS = 300
ABSOLUTE_ALERT_CEILING_SECONDS = 300
DEFAULT_ALERT_VALIDITY_SECONDS = 120
HEARTBEAT_INTERVAL_SECONDS = 30
HEARTBEAT_FRESHNESS_SECONDS = 90
NOTIFICATION_VALIDITY_SECONDS = DEFAULT_ALERT_VALIDITY_SECONDS
DEDUP_TTL_SECONDS = 30 * 24 * 60 * 60
EVENT_RETENTION_SECONDS = 90 * 24 * 60 * 60
CLOCK_SKEW_FUTURE_SECONDS = 60
EXPIRED_ACCEPTANCE_WINDOW_SECONDS = 24 * 60 * 60

EVENT_TYPES = ("match_found", "match_expired")
EXPIRY_REASONS = ("disappearance", "age", "shutdown", "invalidated")
PLATFORMS = ("windows", "linux", "macos")
CAPTURE_BACKENDS = ("mss", "wayland", "x11", "stub")


class DetectorEventV1(BaseModel):
    """One detector transition (schema_version 1).

    ``event_id`` is detector-assigned and opaque; identity is the tuple
    (device_id, detector_session_id, event_id). ``occurred_at_utc`` is the
    wall clock; ``monotonic_timestamp`` is detector-local and used only
    for ordering within a session — never compared with server time.

    ``session_generation`` is optional: when present it must equal the
    server-issued generation assigned at session registration (a
    mismatch is ``409 stale_session``). Absent means "not claimed";
    event first sight never assigns a generation (registration-only).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = Field(default=1)
    event_id: str = Field(min_length=1, max_length=128)
    device_id: str = Field(min_length=1, max_length=36)
    detector_session_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    sequence_number: int = Field(ge=1, le=2147483647)
    event_type: Literal["match_found", "match_expired"]
    occurred_at_utc: datetime
    monotonic_timestamp: float = Field(ge=0)

    @field_validator(
        "sequence_number",
        "monotonic_timestamp",
        "confidence",
        "template_confidence",
        "ocr_confidence",
        "session_generation",
        mode="before",
    )
    @classmethod
    def _reject_bool_numbers(cls, value):
        if isinstance(value, bool):
            raise ValueError("boolean is not a valid number")
        return value

    @field_validator("monotonic_timestamp")
    @classmethod
    def _require_finite_monotonic(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("monotonic_timestamp must be finite")
        return value
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    template_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    frame_size: list[int] | None = None
    expiry_reason: Literal["disappearance", "age", "shutdown", "invalidated"] | None = (
        None
    )
    detector_version: str | None = Field(default=None, max_length=32)
    capture_backend: str | None = Field(default=None, max_length=20)
    session_generation: int | None = Field(default=None, ge=1, le=2147483647)

    @field_validator("occurred_at_utc")
    @classmethod
    def _require_aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("occurred_at_utc must be timezone-aware (UTC)")
        return value

    @field_validator("frame_size", mode="before")
    @classmethod
    def _reject_bool_frame_size(cls, value):
        if isinstance(value, (list, tuple)) and any(isinstance(v, bool) for v in value):
            raise ValueError("frame_size values must be integers, not booleans")
        return value

    @field_validator("frame_size")
    @classmethod
    def _validate_frame_size(cls, value: list[int] | None) -> list[int] | None:
        if value is not None and (len(value) != 2 or any(v <= 0 for v in value)):
            raise ValueError("frame_size must be [width, height] with positive values")
        return value

    @model_validator(mode="after")
    def _validate_by_type(self):
        if self.event_type == "match_found":
            if self.confidence is None:
                raise ValueError("match_found requires confidence")
            if self.expiry_reason is not None:
                raise ValueError("match_found must not carry expiry_reason")
        else:  # match_expired
            if self.expiry_reason is None:
                raise ValueError("match_expired requires expiry_reason")
        return self


class HeartbeatV2(BaseModel):
    """Detector liveness heartbeat (schema_version 2).

    ``heartbeat_sequence`` is a strictly increasing per-session sequence
    assigned by the detector to every beat it sends (starting at 1).
    The server orders beats solely by it: a beat whose sequence is not
    greater than the last accepted sequence is a retransmission or
    out-of-order delivery and changes nothing (no freshness extension,
    no snapshot overwrite) — for running *and* paused beats alike.
    ``session_generation`` is the server-issued generation returned by
    session registration; only the device's current (highest)
    generation can establish/supersede sessions.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[2] = Field(default=2)
    detector_session_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    heartbeat_sequence: int = Field(ge=1, le=2147483647)
    session_generation: int = Field(ge=1, le=2147483647)
    state: Literal["running", "paused"]
    detector_version: str = Field(min_length=1, max_length=32)
    capture_backend: Literal["mss", "wayland", "x11", "stub"]
    fps: float = Field(gt=0, le=60)
    active_event_id: str | None = Field(default=None, max_length=128)
    frames_processed: int | None = Field(default=None, ge=0, le=2147483647)

    @field_validator(
        "fps", "frames_processed", "heartbeat_sequence", "session_generation",
        mode="before",
    )
    @classmethod
    def _reject_bool_heartbeat_numbers(cls, value):
        if isinstance(value, bool):
            raise ValueError("boolean is not a valid number")
        return value

    @field_validator("fps")
    @classmethod
    def _require_finite_fps(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("fps must be finite")
        return value


# Backwards-compatible alias is intentionally NOT provided: schema v1
# heartbeats carry no sequence/generation and cannot prove freshness;
# the API only accepts v2 (422 otherwise).


class SessionRegistrationV1(BaseModel):
    """Register a detector session and obtain its generation (v1).

    Sent once at detector startup, before the session's first heartbeat
    or event flush. Idempotent per ``(device, detector_session_id)``:
    re-registering returns the already-assigned generation; registering
    an ended session is ``409`` (ended sessions cannot regain control —
    use a fresh session id per detector run).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = Field(default=1)
    detector_session_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def is_future_event(occurred_at_utc: datetime, now: datetime) -> bool:
    """True when the event claims to be from the future beyond skew."""
    return (occurred_at_utc - now).total_seconds() > CLOCK_SKEW_FUTURE_SECONDS


def is_stale_found(occurred_at_utc: datetime, now: datetime) -> bool:
    """True when a match_found is older than the detection freshness bound.

    Such events must be rejected on ingestion (M2) rather than resurrecting
    an alert from an offline queue.
    """
    return (now - occurred_at_utc).total_seconds() > DETECTION_FRESHNESS_SECONDS


def is_stale_expired(occurred_at_utc: datetime, now: datetime) -> bool:
    """True when a match_expired is older than the acceptance window."""
    return (now - occurred_at_utc).total_seconds() > EXPIRED_ACCEPTANCE_WINDOW_SECONDS


def alert_valid_until(occurred_at_utc: datetime) -> datetime:
    """The absolute ceiling for an alert's live display.

    ``DEFAULT_ALERT_VALIDITY_SECONDS`` is the server-policy default for
    actionability; this ceiling is a hard upper bound regardless of policy
    changes. Never an assumed CS2 countdown.
    """
    from datetime import timedelta

    return occurred_at_utc + timedelta(
        seconds=min(DEFAULT_ALERT_VALIDITY_SECONDS, ABSOLUTE_ALERT_CEILING_SECONDS)
    )
