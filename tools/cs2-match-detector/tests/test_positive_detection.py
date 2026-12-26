"""Positive detection tests: the detector must find a genuine Match Found prompt.

These tests use synthetic frames (stub capture) — no real CS2 required.
Owner testing against real CS2 prompts is documented in docs/manual_verification.md.
"""


import cv2

from detector.config import DetectorConfig
from detector.capture import StubCapture
from detector.detector_loop import MatchDetector
from detector.matching import TemplateMatcher
from tests.test_util import make_banner_frame, make_template_from_frame

BANNER_RECT = (760, 500, 1160, 600)


def _build_detector_with_template(template_path=None, **config_kwargs):
    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.50,  # lower threshold for synthetic test
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.60,
        template_path=template_path,
        **config_kwargs,
    )
    return MatchDetector(config)


def test_detects_present_banner(tmp_path):
    """A frame containing the banner must produce a detection."""
    frame = make_banner_frame(present=True)
    gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)

    # Save a template from the banner region and match against the full frame.
    template = make_template_from_frame(frame, BANNER_RECT)
    template_path = tmp_path / "template.png"
    cv2.imwrite(str(template_path), template)

    matcher = TemplateMatcher(str(template_path), threshold=0.60, scale=1.0)
    detected, conf, loc = matcher.detect(gray)
    assert detected is True
    assert conf >= 0.60
    assert loc is not None


def test_stub_capture_emits_event_on_match_present(tmp_path):
    """End-to-end: StubCapture with banner frames -> active MatchFound event."""
    present_frame = make_banner_frame(present=True)
    # Grayscale template extracted from the banner region.
    template_gray = make_template_from_frame(present_frame, BANNER_RECT)
    template_path = tmp_path / "template.png"
    # Verify the template file was actually written before the detector
    # loads it (a failed write must fail here, not as a confusing match miss).
    assert cv2.imwrite(str(template_path), template_gray)
    assert template_path.exists()

    capture = StubCapture(size=(1920, 1080))
    capture.push_frame(present_frame)
    capture.push_frame(present_frame)
    capture.push_frame(present_frame)

    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.50,
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.60,
        template_path=str(template_path),
    )
    detector = MatchDetector(config)
    # Override capture with the stub.
    detector._capture = capture

    event = detector.run_once()
    assert event is not None
    assert event.status == "active"
    assert event.confidence >= config.confidence_min
    assert event.type == "match_found"


def test_one_event_per_pending_prompt(tmp_path):
    """Repeated detections of the same prompt produce a single event within dedup window."""
    present_frame = make_banner_frame(present=True)
    template_gray = make_template_from_frame(present_frame, BANNER_RECT)
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(str(template_path), template_gray)
    assert template_path.exists()

    capture = StubCapture(size=(1920, 1080))
    for _ in range(10):
        capture.push_frame(present_frame)

    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.50,
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.60,
        template_path=str(template_path),
    )
    detector = MatchDetector(config)
    detector._capture = capture

    event_ids = set()
    for _ in range(10):
        event = detector.run_once()
        if event is not None and event.status == "active":
            event_ids.add(event.event_id)

    assert len(event_ids) == 1, f"Expected one event, got {len(event_ids)}: {event_ids}"


def test_prompt_disappearance_invalidates_event(tmp_path):
    """When the banner disappears, the active event must be invalidated."""
    present_frame = make_banner_frame(present=True)
    absent_frame = make_banner_frame(present=False)
    template_gray = make_template_from_frame(present_frame, BANNER_RECT)
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(str(template_path), template_gray)
    assert template_path.exists()

    capture = StubCapture(size=(1920, 1080))
    # 3 present frames -> event active.
    for _ in range(3):
        capture.push_frame(present_frame)
    # 5 absent frames -> disappearance threshold (3) exceeded -> expired.
    for _ in range(5):
        capture.push_frame(absent_frame)

    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.50,
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.60,
        template_path=str(template_path),
    )
    detector = MatchDetector(config)
    detector._capture = capture

    active = None
    for _ in range(8):
        event = detector.run_once()
        if event is not None and event.status == "active":
            active = event

    assert active is not None, "Event should have become active"
    # After processing all frames, no active event should remain.
    detector.run_once()
    # Push one more absent to ensure invalidation processed.
    capture.push_frame(absent_frame)
    detector.run_once()
    assert detector._processor.get_active() is None, "Prompt disappearance should invalidate event"


def test_confidence_scoring_range(tmp_path):
    """Confidence must always be within [0, 1]."""
    present_frame = make_banner_frame(present=True)
    absent_frame = make_banner_frame(present=False)
    template_gray = make_template_from_frame(present_frame, BANNER_RECT)
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(str(template_path), template_gray)
    assert template_path.exists()

    capture = StubCapture(size=(1920, 1080))
    capture.push_frame(present_frame)
    capture.push_frame(absent_frame)

    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.0,
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.60,
        template_path=str(template_path),
    )
    detector = MatchDetector(config)
    detector._capture = capture

    for _ in range(2):
        event = detector.run_once()
        if event is not None:
            assert 0.0 <= event.confidence <= 1.0
            assert 0.0 <= event.template_confidence <= 1.0
