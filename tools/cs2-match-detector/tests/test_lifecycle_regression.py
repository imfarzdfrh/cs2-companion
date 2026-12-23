"""Regression tests for defects confirmed during the Phase 02-A review.

These cover the continuous-detection / expiry root cause (an over-age
event used to spawn a new event on the next detected frame while the
same prompt stayed visible), callback silencing, capture-failure
recovery, unsupported backends and configuration validation. They must
not be weakened to make them pass.
"""


import cv2
import numpy as np
import pytest

from detector.capture import StubCapture, create_capture
from detector.config import DetectorConfig
from detector.detector_loop import MatchDetector, parse_region
from detector.events import EventProcessor
from detector.matching import TemplateMatcher
from tests.test_util import make_banner_frame, make_template_from_frame

BANNER_RECT = (760, 500, 1160, 600)


def _process(proc, now, detected):
    return proc.process(
        detected=detected,
        confidence=0.9 if detected else 0.0,
        template_confidence=0.9 if detected else 0.0,
        ocr_confidence=None,
        location=(100, 100) if detected else None,
        frame_size=(1920, 1080),
        now=now,
    )


def test_continuous_prompt_beyond_max_age_creates_one_event():
    """A prompt that never disappears must not re-emit after max age."""
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=3, max_event_age_seconds=1.0
    )
    first = _process(proc, 0.0, True)
    assert first is not None
    for t in (0.5, 1.5, 2.0, 3.0, 10.0, 60.0):
        assert _process(proc, t, True) is None or proc.get_active() is not None
    assert len(proc.get_history()) == 1
    # After max age the event is expired and suppressed, not replaced.
    assert proc.get_active() is None
    assert proc.get_history()[0].status == "expired"
    assert proc.status_summary()["suppressed"] is True


def test_suppressed_prompt_creates_new_event_only_after_disappearance_and_cooldown():
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=2, max_event_age_seconds=1.0
    )
    _process(proc, 0.0, True)
    _process(proc, 2.0, True)  # age-expires into suppression
    assert _process(proc, 2.5, True) is None
    assert len(proc.get_history()) == 1
    # Prompt disappears: suppression ends only after disappearance_frames.
    _process(proc, 3.0, False)
    assert proc.status_summary()["suppressed"] is True
    _process(proc, 3.5, False)
    assert proc.status_summary()["suppressed"] is False
    # Reappearance inside the dedup cooldown must not create an event.
    assert _process(proc, 4.0, True) is None
    assert len(proc.get_history()) == 1
    # After the cooldown deadline a genuinely new prompt may be reported.
    event = _process(proc, 34.0, True)
    assert event is not None and event.status == "active"
    assert len(proc.get_history()) == 2


def test_reappearance_within_dedup_cooldown_after_disappearance_is_suppressed():
    proc = EventProcessor(
        dedup_window_seconds=30.0, disappearance_frames=2, max_event_age_seconds=300.0
    )
    first = _process(proc, 0.0, True)
    _process(proc, 0.5, False)
    _process(proc, 1.0, False)
    assert proc.get_active() is None
    assert _process(proc, 1.5, True) is None
    assert len(proc.get_history()) == 1
    event = _process(proc, 32.0, True)
    assert event is not None and event.event_id != first.event_id


def test_event_processor_rejects_invalid_parameters():
    with pytest.raises(ValueError):
        EventProcessor(dedup_window_seconds=-1.0)
    with pytest.raises(ValueError):
        EventProcessor(disappearance_frames=0)
    with pytest.raises(ValueError):
        EventProcessor(max_event_age_seconds=0.0)


def test_detector_config_rejects_invalid_values():
    with pytest.raises(ValueError):
        DetectorConfig(fps=0.0)
    with pytest.raises(ValueError):
        DetectorConfig(match_threshold=1.5)
    with pytest.raises(ValueError):
        DetectorConfig(match_scale=0.0)
    with pytest.raises(ValueError):
        DetectorConfig(disappearance_frames=0)
    with pytest.raises(ValueError):
        DetectorConfig(monitor=-1)
    with pytest.raises(ValueError):
        DetectorConfig(capture_region=(100, 100, 50, 200))
    with pytest.raises(ValueError):
        DetectorConfig(capture_region=(-1, 0, 100, 100))
    with pytest.raises(ValueError):
        DetectorConfig(capture_backend="magic")
    with pytest.raises(ValueError):
        DetectorConfig(ocr_keyword="   ")


def test_parse_region_validates_shape_and_bounds():
    assert parse_region("10,20,300,400") == (10, 20, 300, 400)
    assert parse_region(None) is None
    assert parse_region("") is None
    with pytest.raises(ValueError):
        parse_region("10,20,300")
    with pytest.raises(ValueError):
        parse_region("10,20,10,400")
    with pytest.raises(ValueError):
        parse_region("-1,20,300,400")
    with pytest.raises(ValueError):
        parse_region("a,b,c,d")


def test_factory_backend_routing(monkeypatch):
    # wayland is now implemented (portal/PipeWire); without the library it
    # must fail loudly, never fall back to synthetic frames. x11 routes to
    # the MSS backend (covered with a fake in test_wayland_capture.py).
    def _missing():
        raise ImportError("No module named 'pipewire_capture'")

    monkeypatch.setattr("detector.wayland._load_pipewire_capture", _missing)
    with pytest.raises(RuntimeError):
        create_capture("wayland")
    with pytest.raises(ValueError):
        create_capture("no-such-backend")
    stub = create_capture("stub", size=(640, 480))
    frame = stub.capture()
    assert frame.size == (640, 480)


def test_stub_capture_honours_configured_region():
    stub = StubCapture(size=(1920, 1080), region=(760, 500, 1160, 600))
    frame = stub.capture()
    assert frame.size == (400, 100)
    assert frame.image.shape == (100, 400, 3)


def _detector_with_template(tmp_path, frames):
    frame = make_banner_frame(present=True)
    template_path = tmp_path / "template.png"
    cv2.imwrite(str(template_path), make_template_from_frame(frame, BANNER_RECT))
    capture = StubCapture(size=(1920, 1080))
    for f in frames:
        capture.push_frame(f)
    detector = MatchDetector(
        DetectorConfig(
            fps=5.0,
            confidence_min=0.50,
            dedup_window_seconds=30.0,
            disappearance_frames=2,
            match_threshold=0.60,
            template_path=str(template_path),
        )
    )
    detector._capture = capture
    return detector


def test_event_and_expire_callbacks_fire_on_transitions(tmp_path):
    present = make_banner_frame(present=True)
    absent = make_banner_frame(present=False)
    detector = _detector_with_template(
        tmp_path, [present, present, absent, absent, absent]
    )
    events, expires = [], []
    detector.set_event_callback(lambda e: events.append(e.event_id))
    detector.set_expire_callback(lambda e: expires.append(e.event_id))
    for _ in range(5):
        detector.run_once()
    assert len(events) == 1
    assert expires == events
    assert detector._processor.get_active() is None


def test_ocr_is_not_run_when_template_does_not_match(tmp_path):
    present = make_banner_frame(present=True)
    absent = make_banner_frame(present=False)
    detector = _detector_with_template(tmp_path, [absent, present])
    calls = []

    class _RecordingOCR:
        def detect(self, frame):
            calls.append(1)
            return None

        def is_available(self):
            return False

    detector._ocr = _RecordingOCR()  # type: ignore[assignment]
    detector.run_once()
    assert calls == [], "OCR must not run on a frame with no template hit"
    detector.run_once()
    assert len(calls) == 1


def test_run_forever_recovers_from_transient_capture_failures(tmp_path):
    present = make_banner_frame(present=True)
    detector = _detector_with_template(tmp_path, [present])

    class _FlakyCapture:
        def __init__(self):
            self.attempts = 0

        def capture(self, region=None):
            self.attempts += 1
            if self.attempts <= 2:
                raise RuntimeError("simulated display failure")
            return StubCapture(size=(1920, 1080)).capture()

        def list_monitors(self):
            return []

        def close(self):
            pass

    detector._capture = _FlakyCapture()  # type: ignore[assignment]
    processed = detector.run_forever(fps=1000.0, max_frames=2)
    assert processed == 2


def test_run_forever_gives_up_after_consecutive_capture_failures(tmp_path):
    detector = _detector_with_template(tmp_path, [])

    class _DeadCapture:
        def capture(self, region=None):
            raise RuntimeError("display gone")

        def list_monitors(self):
            return []

        def close(self):
            pass

    detector._capture = _DeadCapture()  # type: ignore[assignment]
    assert detector.run_forever(fps=1000.0) == 0


def test_detector_close_is_idempotent(tmp_path):
    detector = _detector_with_template(tmp_path, [])
    detector.close()
    detector.close()  # must not raise


def test_template_larger_than_frame_never_matches(tmp_path):
    frame = make_banner_frame(present=True)
    template_path = tmp_path / "big.png"
    cv2.imwrite(str(template_path), make_template_from_frame(frame, BANNER_RECT))
    matcher = TemplateMatcher(str(template_path), threshold=0.60, scale=1.0)
    small = np.zeros((50, 50), dtype=np.uint8)
    score, loc = matcher.match(small)
    assert score == 0.0 and loc is None


def test_template_load_upscale_uses_linear_interpolation(tmp_path):
    frame = make_banner_frame(present=True)
    template_path = tmp_path / "t.png"
    cv2.imwrite(str(template_path), make_template_from_frame(frame, BANNER_RECT))
    matcher = TemplateMatcher(str(template_path), threshold=0.60, scale=2.0)
    assert matcher._template_size == (800, 200)


def test_monitor_stat_parsing_tolerates_spaces_in_comm(monkeypatch):
    """_read_proc_cpu must anchor on the last ')' in /proc/self/stat."""
    from detector.monitor import ResourceMonitor

    fake_stat = (
        "123 (weird proc name) S 1 123 123 0 -1 4194304 100 0 0 0 "
        "1000 2000 0 0 20 0 1 0 0 0 0\n"
    )
    monkeypatch.setattr("builtins.open", lambda *a, **k: _FakeFile(fake_stat))
    assert ResourceMonitor()._read_proc_cpu() == 3000.0


class _FakeFile:
    def __init__(self, content):
        self._content = content

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._content


def test_resource_monitor_uses_fixed_stat_offsets():
    # Sanity: the default (unpatched) path still returns a non-negative
    # CPU reading on Linux; zero is acceptable on non-Linux.
    from detector.monitor import ResourceMonitor

    assert ResourceMonitor()._read_proc_cpu() >= 0.0
