"""Session lifecycle, summary, and reliable-logging tests.

Covers: zero-event sessions still produce a summary, session counters,
elapsed duration, shutdown reasons (completed/stopped/signal/capture
failures), eager log-directory creation, session.log rotation, and
explicit handling of logging failures.
"""

from __future__ import annotations

import json
import os
import signal

import cv2

from detector.capture import StubCapture
from detector.config import DetectorConfig
from detector.detector_loop import MatchDetector
from tests.test_util import make_banner_frame, make_template_from_frame

BANNER_RECT = (760, 500, 1160, 600)


def _detector(tmp_path, frames, *, log_dir=None, **config_kwargs):
    """Build a MatchDetector backed by a StubCapture with a real template."""
    frame = make_banner_frame(present=True)
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(str(template_path), make_template_from_frame(frame, BANNER_RECT))
    capture = StubCapture(size=(1920, 1080))
    for f in frames:
        capture.push_frame(f)
    config = DetectorConfig(
        fps=5.0,
        confidence_min=0.50,
        dedup_window_seconds=30.0,
        disappearance_frames=2,
        match_threshold=0.60,
        template_path=str(template_path),
        capture_backend="stub",
        resource_report_interval_frames=2,
        event_log_dir=log_dir,
        **config_kwargs,
    )
    detector = MatchDetector(config)
    detector._capture = capture
    return detector


def _read_summary_json(log_dir, detector):
    path = os.path.join(str(log_dir), f"session-{detector._session_id}.json")
    assert os.path.exists(path), f"summary JSON missing: {path}"
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def test_zero_event_session_produces_summary(tmp_path, capsys):
    """A session with no detections must still emit and persist a summary."""
    log_dir = tmp_path / "detector_logs"
    detector = _detector(tmp_path, [make_banner_frame(present=False)] * 5, log_dir=log_dir)
    # Log directory is created eagerly, before any event occurs.
    assert log_dir.is_dir()
    detector.run_forever(fps=1000.0, max_frames=5)

    out = capsys.readouterr().out
    assert "[SUMMARY]" in out
    assert "processed=5" in out
    assert "events=0" in out
    assert "shutdown=completed" in out

    summary = _read_summary_json(log_dir, detector)
    assert summary["session_id"] == detector._session_id
    assert summary["frames_captured"] == 5
    assert summary["frames_processed"] == 5
    assert summary["events_emitted"] == 0
    assert summary["events_expired"] == 0
    assert summary["shutdown_reason"] == "completed"
    assert summary["capture_backend"] == "stub"
    assert summary["capture_class"] == "StubCapture"
    assert summary["configured_fps"] == 5.0
    assert summary["elapsed_seconds"] >= 0.0
    assert summary["template_size"] == [400, 100]  # JSON round-trip: tuple -> list
    assert summary["resource"]["samples"] >= 1
    # session.log records start and shutdown.
    log_text = (log_dir / "session.log").read_text(encoding="utf-8")
    assert "SESSION START" in log_text
    assert "SESSION END" in log_text


def test_session_counters_and_event_lifecycle(tmp_path):
    log_dir = tmp_path / "logs"
    frames = (
        [make_banner_frame(present=True)] * 3
        + [make_banner_frame(present=False)] * 4
    )
    detector = _detector(tmp_path, frames, log_dir=log_dir)
    detector.run_forever(fps=1000.0, max_frames=7)
    summary = _read_summary_json(log_dir, detector)
    assert summary["frames_processed"] == 7
    assert summary["template_matches"] >= 3
    assert summary["events_emitted"] == 1
    assert summary["events_expired"] == 1
    assert summary["capture_errors"] == 0
    assert summary["processing_errors"] == 0
    assert summary["resource"]["avg_cpu_percent"] is not None
    assert summary["resource"]["peak_rss_mb"] is not None
    assert summary["resource"]["peak_rss_mb"] >= summary["resource"]["avg_rss_mb"]


def test_capture_failures_counted_and_summary_emitted(tmp_path):
    log_dir = tmp_path / "logs"
    detector = _detector(tmp_path, [], log_dir=log_dir)

    class _DeadCapture:
        def capture(self, region=None):
            raise RuntimeError("display gone")

        def list_monitors(self):
            return []

        def close(self):
            pass

    detector._capture = _DeadCapture()
    assert detector.run_forever(fps=1000.0) == 0
    summary = _read_summary_json(log_dir, detector)
    assert summary["capture_errors"] == 10
    assert summary["frames_processed"] == 0
    assert summary["shutdown_reason"] == "capture_failures"


def test_stop_marks_shutdown_reason_stopped(tmp_path, capsys):
    detector = _detector(tmp_path, [make_banner_frame(present=False)] * 10)
    detector.stop()
    detector.run_forever(fps=1000.0, max_frames=10)
    assert detector._shutdown_reason == "stopped"
    assert "shutdown=stopped" in capsys.readouterr().out


def test_signal_handler_installed_restored_and_reason(tmp_path, monkeypatch):
    """The SIGINT handler stops the loop with reason 'signal'; handlers restore.

    Signal handlers are only installed on the main thread, so the capture
    itself fires the recorded handler mid-frame to simulate Ctrl+C.
    """
    installed = {}
    fired = {"done": False}
    real_signal = signal.signal

    def recording_signal(sig, handler):
        # Record only the first (install) call per signal; the finally-block
        # restores the previous handlers through the same wrapper.
        if sig not in installed:
            installed[sig] = handler
        return real_signal(sig, handler)

    monkeypatch.setattr(signal, "signal", recording_signal)
    detector = _detector(tmp_path, [make_banner_frame(present=False)] * 10)

    class _SignallingCapture:
        def capture(self, region=None):
            if not fired["done"] and signal.SIGINT in installed:
                fired["done"] = True
                installed[signal.SIGINT](signal.SIGINT, None)  # simulate Ctrl+C
            return StubCapture(size=(1920, 1080)).capture()

        def list_monitors(self):
            return []

        def close(self):
            pass

    detector._capture = _SignallingCapture()
    previous_int = signal.getsignal(signal.SIGINT)
    detector.run_forever(fps=1000.0, max_frames=100)
    assert signal.SIGINT in installed and signal.SIGTERM in installed
    assert fired["done"], "handler was never fired by the capture"
    assert detector._shutdown_reason == "signal"
    assert signal.getsignal(signal.SIGINT) == previous_int


def test_summary_is_emitted_once_on_double_close(tmp_path):
    log_dir = tmp_path / "logs"
    detector = _detector(tmp_path, [make_banner_frame(present=False)] * 2, log_dir=log_dir)
    detector.run_frames(2, fps=1000.0)
    detector.close()
    detector.close()  # must not write a second summary
    json_files = list(log_dir.glob("session-*.json"))
    assert len(json_files) == 1


def test_no_summary_for_list_monitors_use(tmp_path, capsys):
    """Constructing and closing without capturing must stay quiet."""
    detector = _detector(tmp_path, [])
    detector.close()
    assert "[SUMMARY]" not in capsys.readouterr().out


def test_log_directory_failure_does_not_break_detection(tmp_path, capsys):
    """A log dir under a regular file cannot be created; detection continues."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    bad_log_dir = blocker / "logs"
    detector = _detector(
        tmp_path, [make_banner_frame(present=False)] * 2, log_dir=bad_log_dir
    )
    detector.run_frames(2, fps=1000.0)  # must not raise
    detector.close()
    captured = capsys.readouterr()
    assert "cannot create log directory" in captured.err
    assert "[SUMMARY]" in captured.out


def test_session_log_rotation_when_oversized(tmp_path, monkeypatch):
    import detector.detector_loop as detector_loop_module

    monkeypatch.setattr(detector_loop_module, "SESSION_LOG_MAX_BYTES", 10)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "session.log").write_text("x" * 20, encoding="utf-8")
    _detector(tmp_path, [], log_dir=log_dir)
    rotated = list(log_dir.glob("session.*.log"))
    assert len(rotated) == 1
    assert rotated[0].read_text(encoding="utf-8") == "x" * 20
    assert "SESSION START" in (log_dir / "session.log").read_text(encoding="utf-8")


def test_status_includes_session_identity(tmp_path):
    detector = _detector(tmp_path, [])
    status = detector.status()
    assert status["session_id"] == detector._session_id
    assert status["shutdown_reason"] == "closed"
    assert status["template_size"] == (400, 100)
