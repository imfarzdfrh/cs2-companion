"""Regression tests for conservative persistent-black-frame diagnostics (P0-B / D4).

Requirements exercised here:

- ordinary dark gameplay is **never** classified as a capture failure,
- a persistently black ``mss`` stream produces exactly one warning per
  incident (further frames are suppressed, not spammed),
- recovery after an outage is reported once with counts,
- capture behaviour, backend selection and the event lifecycle are
  unchanged: frames are still returned, nothing raises, and synthetic
  frames are never substituted,
- the reviewed thresholds are shared with the Wayland backend, so the two
  cannot drift apart.

No display is required: the ``mss`` module is replaced with a fake that
returns frames this file controls.
"""

from __future__ import annotations

import numpy as np
import pytest

import detector.capture as capture_module
from detector.blackframe import (
    PERSISTENT_BLACK_FRAME_LIMIT,
    BlackFrameMonitor,
    detect_black_frame,
)
from detector.capture import MSSCapture, StubCapture
from detector.config import DetectorConfig
from detector.detector_loop import MatchDetector
from detector.wayland import WaylandCapture, detect_black_frame as wayland_detect_black_frame


def _black(size=(48, 64)):
    return np.zeros((size[0], size[1], 3), dtype=np.uint8)


def _dark_gameplay(size=(64, 64)):
    """Dark scene with HUD text: low mean, but real bright UI pixels."""
    frame = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    frame[:, :] = 4  # dim, but above the near-zero mean threshold
    return frame


def _dark_scene_with_single_ui_pixel(size=(64, 64)):
    """A single bright pixel (cursor/text edge) is enough to rule out failure."""
    frame = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    frame[0, 0] = 255
    return frame


def _monitor(**kwargs):
    messages: list[str] = []
    monitor = BlackFrameMonitor(reporter=messages.append, **kwargs)
    return monitor, messages


# ------------------------------------------------------- heuristic (no false positives)
def test_dark_gameplay_is_not_a_capture_failure():
    assert not detect_black_frame(_dark_gameplay())
    assert not detect_black_frame(_dark_scene_with_single_ui_pixel())
    # Only empty frames count.
    assert detect_black_frame(_black())
    assert detect_black_frame(np.zeros((0, 0, 3), dtype=np.uint8))


def test_dark_gameplay_never_raises_a_warning():
    monitor, messages = _monitor(limit=3)
    for _ in range(40):
        assert monitor.observe(_dark_gameplay()) is None
        assert monitor.observe(_dark_scene_with_single_ui_pixel()) is None

    assert messages == []
    diagnostics = monitor.diagnostics()
    assert diagnostics.black_frames == 0
    assert diagnostics.incidents == 0
    assert diagnostics.persistent is False


# --------------------------------------------------------- warning + suppression
def test_persistent_black_frames_warn_once_and_suppress_the_rest():
    monitor, messages = _monitor(limit=6)

    events = [monitor.observe(_black()) for _ in range(30)]

    assert events[:5] == [None] * 5
    assert events[5] == "warning"
    assert events[6:] == [None] * 24
    assert len(messages) == 1
    assert "6 consecutive black frames" in messages[0]
    assert "capture failure" in messages[0]
    assert "no synthetic frames are substituted" in messages[0]

    diagnostics = monitor.diagnostics()
    assert diagnostics.black_frames == 30
    assert diagnostics.incidents == 1
    assert diagnostics.warnings_emitted == 1
    assert diagnostics.suppressed_warnings == 24
    assert diagnostics.persistent is True


def test_recovery_is_reported_once_with_counts():
    monitor, messages = _monitor(limit=4)
    for _ in range(12):
        monitor.observe(_black())

    assert monitor.observe(_dark_gameplay()) == "recovery"

    assert len(messages) == 2
    assert "RECOVERED" in messages[1]
    assert "after 12 black frame(s)" in messages[1]
    assert monitor.observe(_dark_gameplay()) is None  # only one recovery report
    diagnostics = monitor.diagnostics()
    assert diagnostics.recoveries == 1
    assert diagnostics.consecutive_black_frames == 0
    assert diagnostics.persistent is False


def test_second_incident_warns_again():
    monitor, messages = _monitor(limit=3)
    for _ in range(3):
        monitor.observe(_black())
    monitor.observe(_dark_gameplay())
    for _ in range(5):
        monitor.observe(_black())

    warnings = [m for m in messages if "consecutive black frames" in m]
    assert len(warnings) == 2
    assert monitor.diagnostics().incidents == 2


def test_short_dark_dip_below_threshold_is_silent():
    monitor, messages = _monitor(limit=10)
    for _ in range(9):
        monitor.observe(_black())
    monitor.observe(_dark_gameplay())

    assert messages == []
    assert monitor.diagnostics().black_frames == 9
    assert monitor.diagnostics().incidents == 0


def test_reporter_failure_never_propagates():
    def boom(_message):
        raise RuntimeError("stderr closed")

    monitor = BlackFrameMonitor(limit=1, reporter=boom)
    assert monitor.observe(_black()) == "warning"  # no exception
    assert monitor.diagnostics().warnings_emitted == 1


def test_invalid_limit_is_rejected():
    with pytest.raises(ValueError):
        BlackFrameMonitor(limit=0)


# ------------------------------------------------------------------- mss backend
class _FakeGrab:
    def __init__(self, image):
        self.width = image.shape[1]
        self.height = image.shape[0]
        self.rgb = np.ascontiguousarray(image).tobytes()


class _FakeMss:
    monitoring = False

    def __init__(self, image):
        self._image = image
        self.monitors = [
            {"width": image.shape[1], "height": image.shape[0], "mon": 0},
        ]

    def grab(self, spec):
        return _FakeGrab(self._image)

    def close(self):
        pass


def _fake_mss(monkeypatch, image):
    monkeypatch.setattr(capture_module, "_mss", lambda: _FakeMss(image))


def test_mss_reports_persistent_black_without_changing_behaviour(monkeypatch):
    _fake_mss(monkeypatch, _black((120, 160)))
    messages: list[str] = []
    capture = MSSCapture(
        monitor=0,
        black_frame_monitor=BlackFrameMonitor(
            limit=3, label="capture:mss", reporter=messages.append
        ),
    )

    frames = [capture.capture() for _ in range(6)]

    # Frames are still returned, unchanged, and nothing raises.
    assert len(frames) == 6
    assert all(frame.image.shape == (120, 160, 3) for frame in frames)
    assert all(int(frame.image.max()) == 0 for frame in frames)  # not synthetic

    assert len(messages) == 1
    assert "capture:mss" in messages[0]
    assert "monitor 0, 160x120" in messages[0]

    diagnostics = capture.diagnostics()
    assert diagnostics["backend"] == "mss"
    assert diagnostics["black_frames"] == 6
    assert diagnostics["incidents"] == 1
    assert diagnostics["threshold_frames"] == 3
    capture.close()


def test_mss_stays_the_backend_and_never_switches_to_stub(monkeypatch):
    _fake_mss(monkeypatch, _black((40, 40)))
    capture = MSSCapture(monitor=0, black_frame_monitor=BlackFrameMonitor(limit=1, reporter=lambda _m: None))

    for _ in range(5):
        capture.capture()

    assert type(capture) is MSSCapture
    assert not isinstance(capture, StubCapture)
    capture.close()


def test_mss_dark_gameplay_produces_no_warning(monkeypatch, capsys):
    _fake_mss(monkeypatch, _dark_gameplay())
    capture = MSSCapture(monitor=0)

    for _ in range(20):
        capture.capture()

    captured = capsys.readouterr()
    assert "black frames" not in captured.err
    assert capture.diagnostics()["black_frames"] == 0
    capture.close()


def test_mss_warning_is_written_to_stderr_when_no_reporter_is_injected(
    monkeypatch, capsys
):
    _fake_mss(monkeypatch, _black((40, 40)))
    capture = MSSCapture(monitor=0)

    # A single warning per incident even on a long outage.
    for _ in range(PERSISTENT_BLACK_FRAME_LIMIT * 3):
        capture.capture()

    err = capsys.readouterr().err
    assert err.count("consecutive black frames") == 1
    assert capture.diagnostics()["suppressed_warnings"] > 0
    capture.close()


# ------------------------------------------------------- shared, unchanged limits
def test_wayland_and_mss_share_one_heuristic():
    for frame in (_black(), _dark_gameplay(), _dark_scene_with_single_ui_pixel()):
        assert detect_black_frame(frame) == wayland_detect_black_frame(frame)


def test_reviewed_black_frame_limits_are_unchanged():
    assert PERSISTENT_BLACK_FRAME_LIMIT == 10
    assert WaylandCapture.DEFAULT_BLACK_FRAME_LIMIT == PERSISTENT_BLACK_FRAME_LIMIT


# ------------------------------------------------------------- session reporting
def test_session_summary_includes_capture_diagnostics():
    detector = MatchDetector(
        DetectorConfig(capture_backend="stub", resource_report_interval_frames=0)
    )

    class _DiagnosticCapture:
        def diagnostics(self):
            return {"backend": "mss", "black_frames": 42, "incidents": 2, "recoveries": 1}

    detector._capture = _DiagnosticCapture()
    summary = detector._build_summary()

    assert summary["capture_diagnostics"]["black_frames"] == 42
    assert summary["capture_diagnostics"]["incidents"] == 2
    detector.close()


def test_session_summary_tolerates_backends_without_diagnostics():
    detector = MatchDetector(DetectorConfig(capture_backend="stub"))
    assert detector._capture.diagnostics() is None

    summary = detector._build_summary()
    assert summary["capture_diagnostics"] is None
    detector.close()


def test_broken_diagnostics_never_break_the_summary():
    detector = MatchDetector(DetectorConfig(capture_backend="stub"))

    class _BrokenCapture:
        def diagnostics(self):
            raise RuntimeError("diagnostics exploded")

    detector._capture = _BrokenCapture()
    assert detector._capture_diagnostics() is None
    assert detector._build_summary()["capture_diagnostics"] is None
    detector.close()


def test_capture_incident_is_recorded_in_session_log(tmp_path, capsys):
    detector = MatchDetector(
        DetectorConfig(
            capture_backend="stub",
            event_log_dir=str(tmp_path / "logs"),
            resource_report_interval_frames=0,
        )
    )
    detector._session_active = True

    class _DiagnosticCapture:
        def diagnostics(self):
            return {
                "backend": "mss",
                "black_frames": 30,
                "incidents": 1,
                "recoveries": 0,
                "suppressed_warnings": 20,
                "persistent": True,
            }

    detector._capture = _DiagnosticCapture()
    detector.close()

    log = (tmp_path / "logs" / "session.log").read_text(encoding="utf-8")
    assert "WARNING capture black frames" in log
    assert "black_frames=30" in log
    assert "incidents=1" in log
    # The console summary carries the counters too.
    assert "black_frames=30" in capsys.readouterr().out
