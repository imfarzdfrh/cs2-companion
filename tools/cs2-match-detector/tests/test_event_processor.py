"""Unit tests for EventProcessor: timestamps, dedup, disappearance, expiry."""

import time

from detector.events import EventProcessor


def _now():
    return time.monotonic()


def test_event_id_uniqueness():
    proc = EventProcessor(dedup_window_seconds=30.0, disappearance_frames=3)
    ids = set()
    for _ in range(5):
        proc.process(
            detected=True, confidence=0.9, template_confidence=0.9,
            ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
            now=_now(),
        )
        active = proc.get_active()
        ids.add(active.event_id)
    assert len(ids) == 1  # dedup: same prompt -> same event


def test_new_event_after_dedup_window():
    proc = EventProcessor(dedup_window_seconds=0.1, disappearance_frames=3)
    now = _now()
    proc.process(
        detected=True, confidence=0.9, template_confidence=0.9,
        ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
        now=now,
    )
    first_id = proc.get_active().event_id
    # Advance past the dedup window.
    proc.process(
        detected=False, confidence=0.0, template_confidence=0.0,
        ocr_confidence=None, location=None, frame_size=(1920, 1080),
        now=now + 1.0,
    )
    # Prompt absent long enough to expire (disappearance_frames=3, but we call
    # process 3 times with now advancing).
    for i in range(3):
        proc.process(
            detected=False, confidence=0.0, template_confidence=0.0,
            ocr_confidence=None, location=None, frame_size=(1920, 1080),
            now=now + 1.0 + i * 0.5,
        )
    assert proc.get_active() is None
    # New prompt after expiry.
    proc.process(
        detected=True, confidence=0.9, template_confidence=0.9,
        ocr_confidence=None, location=(200, 200), frame_size=(1920, 1080),
        now=now + 10.0,
    )
    assert proc.get_active() is not None
    assert proc.get_active().event_id != first_id


def test_disappearance_invalidates():
    proc = EventProcessor(dedup_window_seconds=30.0, disappearance_frames=2)
    now = _now()
    proc.process(
        detected=True, confidence=0.9, template_confidence=0.9,
        ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
        now=now,
    )
    assert proc.get_active() is not None
    # Two consecutive absent frames -> invalidated.
    proc.process(
        detected=False, confidence=0.0, template_confidence=0.0,
        ocr_confidence=None, location=None, frame_size=(1920, 1080),
        now=now + 0.5,
    )
    assert proc.get_active() is not None  # not yet (need 2)
    proc.process(
        detected=False, confidence=0.0, template_confidence=0.0,
        ocr_confidence=None, location=None, frame_size=(1920, 1080),
        now=now + 1.0,
    )
    assert proc.get_active() is None


def test_event_timestamps_monotonic():
    proc = EventProcessor(disappearance_frames=3)
    now = _now()
    proc.process(
        detected=True, confidence=0.8, template_confidence=0.8,
        ocr_confidence=None, location=(10, 10), frame_size=(1920, 1080),
        now=now,
    )
    event = proc.get_active()
    assert event.started_at <= event.last_seen_at
    assert event.status == "active"
    assert event.expired_at is None


def test_max_event_age_expires():
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=100,
        max_event_age_seconds=1.0,
    )
    now = _now()
    proc.process(
        detected=True, confidence=0.9, template_confidence=0.9,
        ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
        now=now,
    )
    assert proc.get_active() is not None
    # Advance beyond max age with prompt no longer present -> event cleared.
    proc.process(
        detected=False, confidence=0.0, template_confidence=0.0,
        ocr_confidence=None, location=None, frame_size=(1920, 1080),
        now=now + 2.0,
    )
    assert proc.get_active() is None  # expired by age


def test_confidence_update_on_redetection():
    proc = EventProcessor(disappearance_frames=100)
    now = _now()
    proc.process(
        detected=True, confidence=0.5, template_confidence=0.5,
        ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
        now=now,
    )
    first_conf = proc.get_active().confidence
    proc.process(
        detected=True, confidence=0.9, template_confidence=0.9,
        ocr_confidence=None, location=(100, 100), frame_size=(1920, 1080),
        now=now + 0.2,
    )
    assert proc.get_active().confidence >= first_conf


def _feed(proc, detections, step=0.2, start=0.0):
    for i, detected in enumerate(detections):
        proc.process(
            detected=detected,
            confidence=0.9 if detected else 0.0,
            template_confidence=0.9 if detected else 0.0,
            ocr_confidence=None,
            location=(100, 100) if detected else None,
            frame_size=(1920, 1080),
            now=start + i * step,
        )


def test_suppressed_detections_counter_counts_cooldown_suppression():
    """A re-detection inside the dedup cooldown must be counted, not silent."""
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=3, max_event_age_seconds=300.0
    )
    _feed(proc, [True, False, False, False, True])
    assert len(proc.get_history()) == 1
    assert proc.get_active() is None  # expired by disappearance
    assert proc.status_summary()["suppressed_detections"] == 1


def test_suppressed_detections_counter_counts_max_age_suppression():
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=3, max_event_age_seconds=1.0
    )
    _feed(proc, [True, True, True, True], step=0.6)  # ages past 1.0s while visible
    assert len(proc.get_history()) == 1
    assert proc.status_summary()["suppressed_detections"] >= 1


def test_genuinely_new_prompt_after_cooldown_emits_new_event():
    proc = EventProcessor(
        dedup_window_seconds=3.0, disappearance_frames=2, max_event_age_seconds=300.0
    )
    _feed(proc, [True, False, False], step=1.0)  # expiry at t=2.0, cooldown until 5.0
    assert proc.get_active() is None
    _feed(proc, [True], step=1.0, start=6.0)  # after cooldown: a genuinely new prompt
    assert proc.get_active() is not None
    assert len(proc.get_history()) == 2
