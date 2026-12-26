"""M0 contract validation tests: synthetic fixtures only, no detector."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.services.detector.contracts import (
    ABSOLUTE_ALERT_CEILING_SECONDS,
    DEDUP_TTL_SECONDS,
    DEFAULT_ALERT_VALIDITY_SECONDS,
    EVENT_RETENTION_SECONDS,
    DetectorEventV1,
    HeartbeatV2,
    SessionRegistrationV1,
    alert_valid_until,
    is_future_event,
    is_stale_expired,
    is_stale_found,
)

NOW = datetime(2026, 12, 23, 14, 0, 0, tzinfo=timezone.utc)
SESSION = "0123456789abcdef0123456789abcdef"


def found_event(**overrides):
    payload = {
        "schema_version": 1,
        "event_id": "match_found_1734512345678_3",
        "device_id": "device-1",
        "detector_session_id": SESSION,
        "sequence_number": 3,
        "event_type": "match_found",
        "occurred_at_utc": NOW.isoformat(),
        "monotonic_timestamp": 1234.5,
        "confidence": 0.93,
        "template_confidence": 0.88,
        "ocr_confidence": 0.91,
        "frame_size": [1920, 1080],
    }
    payload.update(overrides)
    return payload


def test_valid_match_found():
    event = DetectorEventV1.model_validate(found_event())
    assert event.event_type == "match_found"
    assert event.sequence_number == 3


def test_valid_match_expired_requires_reason():
    event = DetectorEventV1.model_validate(
        found_event(
            event_type="match_expired",
            expiry_reason="disappearance",
            confidence=0.93,
        )
    )
    assert event.expiry_reason == "disappearance"
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(event_type="match_expired"))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(expiry_reason="age"))


def test_contract_rejects_bad_fields():
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(confidence=1.5))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(detector_session_id="short"))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(sequence_number=0))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(occurred_at_utc="2026-12-23T14:00:00"))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(schema_version=2))
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(screenshot="/tmp/secret.png"))


def test_heartbeat_contract():
    beat = HeartbeatV2.model_validate(
        {
            "schema_version": 2,
            "detector_session_id": SESSION,
            "heartbeat_sequence": 1,
            "session_generation": 1,
            "state": "running",
            "detector_version": "0.2.0",
            "capture_backend": "wayland",
            "fps": 5.0,
            "active_event_id": "match_found_1",
        }
    )
    assert beat.state == "running"
    assert beat.heartbeat_sequence == 1
    assert beat.session_generation == 1
    # v1 heartbeats (no sequence/generation) are rejected.
    with pytest.raises(ValidationError):
        HeartbeatV2.model_validate(
            {
                "schema_version": 1,
                "detector_session_id": SESSION,
                "state": "running",
                "detector_version": "0.2.0",
                "capture_backend": "wayland",
                "fps": 5.0,
            }
        )
    with pytest.raises(ValidationError):
        HeartbeatV2.model_validate(
            {
                "schema_version": 2,
                "detector_session_id": SESSION,
                "heartbeat_sequence": 1,
                "session_generation": 1,
                "state": "running",
                "detector_version": "0.2.0",
                "capture_backend": "screen_scrape",
                "fps": 5.0,
            }
        )
    # Booleans are not valid sequence/generation numbers.
    with pytest.raises(ValidationError):
        HeartbeatV2.model_validate(
            {
                "schema_version": 2,
                "detector_session_id": SESSION,
                "heartbeat_sequence": True,
                "session_generation": 1,
                "state": "running",
                "detector_version": "0.2.0",
                "capture_backend": "wayland",
                "fps": 5.0,
            }
        )


def test_session_registration_contract():
    reg = SessionRegistrationV1.model_validate(
        {"schema_version": 1, "detector_session_id": SESSION}
    )
    assert reg.detector_session_id == SESSION
    with pytest.raises(ValidationError):
        SessionRegistrationV1.model_validate(
            {"schema_version": 1, "detector_session_id": "not-a-session"}
        )
    # Events may claim their session generation (optional, correlated).
    event = DetectorEventV1.model_validate(
        found_event(session_generation=3)
    )
    assert event.session_generation == 3
    with pytest.raises(ValidationError):
        DetectorEventV1.model_validate(found_event(session_generation=True))


def test_freshness_helpers():
    assert not is_stale_found(NOW, NOW + timedelta(seconds=299))
    assert is_stale_found(NOW, NOW + timedelta(seconds=301))
    assert not is_future_event(NOW + timedelta(seconds=30), NOW)
    assert is_future_event(NOW + timedelta(seconds=61), NOW)
    assert not is_stale_expired(NOW, NOW + timedelta(hours=23))
    assert is_stale_expired(NOW, NOW + timedelta(hours=25))


def test_three_clocks_are_separate():
    # 300 s is an absolute ceiling, not the default actionable lifetime.
    assert DEFAULT_ALERT_VALIDITY_SECONDS < ABSOLUTE_ALERT_CEILING_SECONDS
    assert DEDUP_TTL_SECONDS != EVENT_RETENTION_SECONDS
    assert DEDUP_TTL_SECONDS < EVENT_RETENTION_SECONDS
    assert alert_valid_until(NOW) == NOW + timedelta(
        seconds=DEFAULT_ALERT_VALIDITY_SECONDS
    )
