"""Tests for the native Wayland capture backend.

These tests exercise the portal lifecycle, frame conversion, black-frame
detection, and factory routing against *fake* pipewire-capture modules.
They do not validate a real GNOME/Wayland session — that requires the
owner's desktop and the standalone ``capture_screen.py`` diagnostic.
"""

from __future__ import annotations

import numpy as np
import pytest

from detector.capture import (
    MSSCapture,
    StubCapture,
    create_capture,
    detect_session_type,
)
from detector.wayland import (
    WaylandCapture,
    WaylandCaptureError,
    bgra_to_rgb,
    detect_black_frame,
)


# --------------------------------------------------------------------- fakes
_UNSET = object()


class FakeSession:
    def __init__(self, fd=42, node_id=7, width=3840, height=2160):
        self.fd = fd
        self.node_id = node_id
        self.width = width
        self.height = height
        self.is_open = True
        self.close_calls = 0

    def close(self):
        self.close_calls += 1
        self.is_open = False


class FakeStream:
    def __init__(self, frames, *, invalid_after=None, error=None, start_error=None):
        self._frames = list(frames)
        self._index = 0
        self._invalid_after = invalid_after
        self._error = error
        self._start_error = start_error
        self.started = False
        self.stop_calls = 0
        self.kwargs = None

    def start(self):
        if self._start_error is not None:
            raise self._start_error
        self.started = True

    def get_frame(self):
        if self._index < len(self._frames):
            frame = self._frames[self._index]
            self._index += 1
            return frame
        return None

    @property
    def window_invalid(self):
        return self._invalid_after is not None and self._index >= self._invalid_after

    @property
    def error(self):
        return self._error

    def stop(self):
        self.stop_calls += 1


class FakeModule:
    """Stands in for the ``pipewire-capture`` package."""

    def __init__(self, *, available=True, session=_UNSET, stream_factory=None,
                 select_error=None):
        self._available = available
        self._session = FakeSession() if session is _UNSET else session
        self._stream_factory = stream_factory
        self._select_error = select_error
        self.portal_instances = []
        self.streams = []

    def is_available(self):
        return self._available

    def PortalCapture(self):
        module = self

        class _Portal:
            def select_window(self):
                if module._select_error is not None:
                    raise module._select_error
                return module._session

        self.portal_instances.append(_Portal())
        return _Portal()

    def CaptureStream(self, fd, node_id, width, height, capture_interval=0.25):
        if self._stream_factory is not None:
            stream = self._stream_factory()
        else:
            stream = FakeStream([])
        stream.kwargs = {
            "fd": fd,
            "node_id": node_id,
            "width": width,
            "height": height,
            "capture_interval": capture_interval,
        }
        self.streams.append(stream)
        return stream


def _bgra_gradient(width=64, height=48):
    """BGRA frame with distinct channels so order errors are visible."""
    frame = np.zeros((height, width, 4), dtype=np.uint8)
    frame[:, :, 0] = np.arange(width, dtype=np.uint8)[None, :]  # B
    frame[:, :, 1] = 100  # G
    frame[:, :, 2] = 200  # R
    frame[:, :, 3] = 255  # A
    return frame


def _nonblack_bgra(width=64, height=48):
    return _bgra_gradient(width, height)


# ------------------------------------------------------------- pure helpers
def test_bgra_to_rgb_reverses_channels_and_drops_alpha():
    rgb = bgra_to_rgb(_bgra_gradient(4, 3))
    assert rgb.shape == (3, 4, 3)
    assert rgb.dtype == np.uint8
    assert (rgb[:, :, 0] == 200).all()  # R from channel 2
    assert (rgb[:, :, 1] == 100).all()  # G
    assert (rgb[:, :, 2] == np.arange(4, dtype=np.uint8)[None, :]).all()  # B
    assert rgb.flags["C_CONTIGUOUS"]


def test_bgra_to_rgb_rejects_bad_shapes():
    with pytest.raises(WaylandCaptureError):
        bgra_to_rgb(np.zeros((10, 10, 3), dtype=np.uint8))
    with pytest.raises(WaylandCaptureError):
        bgra_to_rgb(np.zeros((10, 10, 4), dtype=np.float32))


def test_detect_black_frame_flags_pure_black_only():
    assert detect_black_frame(np.zeros((1080, 1920, 3), dtype=np.uint8))
    # Dark but non-zero mean (dim menu / vignette) is not a failure.
    assert not detect_black_frame(np.full((108, 192, 3), 3, dtype=np.uint8))
    # A frame with a small amount of bright UI content is not black.
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    frame[40:50, 40:50] = 255
    assert not detect_black_frame(frame)
    # Mostly black with only a couple of stray bright pixels still counts.
    frame = np.zeros((1000, 1000, 3), dtype=np.uint8)
    frame[0, 0] = 255
    assert detect_black_frame(frame)


# ------------------------------------------------------------- lifecycle
def test_wayland_capture_happy_path_4k():
    stream = FakeStream([_nonblack_bgra(3840, 2160)])
    module = FakeModule(stream_factory=lambda: stream)
    capture = WaylandCapture(fps=5.0, library=module)
    try:
        assert capture.list_monitors() == [{"width": 3840, "height": 2160, "mon": 0}]
        frame = capture.capture()
        assert frame.size == (3840, 2160)
        assert frame.image.shape == (2160, 3840, 3)
        assert (frame.image[:, :, 0] == 200).all()
        assert stream.kwargs["capture_interval"] == pytest.approx(0.2)
        assert stream.kwargs["fd"] == 42 and stream.kwargs["node_id"] == 7
    finally:
        capture.close()
    assert stream.stop_calls == 1
    assert module._session.close_calls == 1


def test_wayland_capture_cancelled_picker_raises():
    module = FakeModule(session=None)
    with pytest.raises(WaylandCaptureError, match="cancelled"):
        WaylandCapture(library=module)
    assert module.streams == []


def test_wayland_capture_denied_permission_raises():
    module = FakeModule(select_error=RuntimeError("Access denied"))
    with pytest.raises(WaylandCaptureError, match="portal"):
        WaylandCapture(library=module)


def test_wayland_capture_portal_unavailable_raises_without_picker():
    module = FakeModule(available=False)
    with pytest.raises(WaylandCaptureError, match="not available"):
        WaylandCapture(library=module)
    assert module.portal_instances == []


def test_wayland_capture_missing_dependency_raises_actionable_error(monkeypatch):
    def _missing():
        raise ImportError("libpipewire-0.3.so.0: cannot open shared object file")

    monkeypatch.setattr("detector.wayland._load_pipewire_capture", _missing)
    with pytest.raises(WaylandCaptureError, match="pip install pipewire-capture"):
        WaylandCapture()


def test_wayland_capture_stream_start_failure_closes_session():
    stream = FakeStream([], start_error=RuntimeError("connect failed"))
    module = FakeModule(stream_factory=lambda: stream)
    with pytest.raises(WaylandCaptureError, match="Failed to start"):
        WaylandCapture(library=module)
    assert module._session.close_calls == 1
    assert stream.stop_calls == 1


def test_wayland_capture_close_is_idempotent():
    stream = FakeStream([_nonblack_bgra()])
    module = FakeModule(stream_factory=lambda: stream)
    capture = WaylandCapture(library=module)
    capture.close()
    capture.close()
    assert stream.stop_calls == 1
    assert module._session.close_calls == 1


def test_wayland_capture_after_close_raises():
    capture = WaylandCapture(library=FakeModule(stream_factory=lambda: FakeStream([])))
    capture.close()
    with pytest.raises(RuntimeError, match="closed"):
        capture.capture()


def test_wayland_capture_region_crop_and_validation():
    capture = WaylandCapture(
        library=FakeModule(stream_factory=lambda: FakeStream([_nonblack_bgra(64, 48)]))
    )
    try:
        frame = capture.capture(region=(10, 8, 30, 20))
        assert frame.size == (20, 12)
        with pytest.raises(ValueError):
            capture.capture(region=(30, 8, 30, 20))
    finally:
        capture.close()


# ------------------------------------------------------------- stream health
def test_wayland_capture_disconnected_stream_raises_and_closes():
    stream = FakeStream([_nonblack_bgra()], invalid_after=1, error="window closed")
    capture = WaylandCapture(
        library=FakeModule(stream_factory=lambda: stream), frame_timeout=0.1
    )
    capture.capture()  # consumes the one frame
    with pytest.raises(WaylandCaptureError, match="ended"):
        capture.capture()
    assert stream.stop_calls == 1


def test_wayland_capture_no_frame_timeout():
    capture = WaylandCapture(
        library=FakeModule(stream_factory=lambda: FakeStream([])),
        first_frame_timeout=0.05,
    )
    try:
        with pytest.raises(WaylandCaptureError, match="No frame received"):
            capture.capture()
    finally:
        capture.close()


def test_wayland_capture_persistent_black_raises_but_dark_frames_pass():
    black = np.zeros((48, 64, 4), dtype=np.uint8)
    frames = [black, black, _nonblack_bgra(), black, black, black]
    stream = FakeStream(frames)
    capture = WaylandCapture(
        library=FakeModule(stream_factory=lambda: stream), black_frame_limit=3
    )
    try:
        # First two black frames are tolerated (a dark scene may be legit).
        capture.capture()
        capture.capture()
        # Non-black resets the counter.
        assert capture.capture().size == (64, 48)
        capture.capture()
        capture.capture()
        with pytest.raises(WaylandCaptureError, match="consecutive black"):
            capture.capture()
    finally:
        capture.close()


# ------------------------------------------------------------- factory routing
def test_detect_session_type_prefers_xdg_then_display_vars():
    assert detect_session_type({"XDG_SESSION_TYPE": "wayland"}) == "wayland"
    assert detect_session_type({"XDG_SESSION_TYPE": "x11"}) == "x11"
    assert detect_session_type({"WAYLAND_DISPLAY": "wayland-1"}) == "wayland"
    assert detect_session_type({"DISPLAY": ":0"}) == "x11"
    assert detect_session_type({}) is None
    # XDG_SESSION_TYPE wins over stale DISPLAY (common on Wayland + XWayland).
    assert detect_session_type(
        {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}
    ) == "wayland"


def test_create_capture_wayland_missing_library_never_falls_back_to_stub(monkeypatch):
    def _missing():
        raise ImportError("No module named 'pipewire_capture'")

    monkeypatch.setattr("detector.wayland._load_pipewire_capture", _missing)
    with pytest.raises(WaylandCaptureError):
        create_capture("wayland")


def test_create_capture_auto_wayland_session_never_falls_back_to_stub(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("DISPLAY", ":0")

    def _missing():
        raise ImportError("libpipewire-0.3.so.0 missing")

    monkeypatch.setattr("detector.wayland._load_pipewire_capture", _missing)
    with pytest.raises(WaylandCaptureError):
        create_capture("auto")


class _FakeMssGrab:
    def __init__(self):
        self.width, self.height = 1920, 1080
        self.rgb = np.full((1080, 1920, 3), 128, dtype=np.uint8).tobytes()


class _FakeMss:
    monitors = [{"width": 1920, "height": 1080, "mon": 0}]

    def grab(self, spec):
        return _FakeMssGrab()

    def close(self):
        pass


def test_create_capture_x11_routes_to_mss(monkeypatch):
    monkeypatch.setattr("detector.capture._mss", lambda: _FakeMss())
    capture = create_capture("x11")
    assert isinstance(capture, MSSCapture)
    capture.close()


def test_create_capture_auto_x11_session_uses_mss(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setattr("detector.capture._mss", lambda: _FakeMss())
    capture = create_capture("auto")
    assert isinstance(capture, MSSCapture)
    capture.close()


def _clear_session_env(monkeypatch):
    """Simulate no desktop session: no XDG type and no display variables."""
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)


def test_create_capture_auto_headless_linux_uses_stub(monkeypatch):
    """Linux with no display session falls back to stub — even with mss present.

    The platform is pinned explicitly: clearing display variables alone
    does not make Windows headless (Windows desktops have no XDG/DISPLAY
    variables by design), so this test must not depend on the host OS.
    """
    _clear_session_env(monkeypatch)
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr("detector.capture._mss", lambda: _FakeMss())
    capture = create_capture("auto")
    assert isinstance(capture, StubCapture)


def test_create_capture_auto_windows_uses_mss(monkeypatch):
    """On Windows there are no XDG/DISPLAY variables; auto must use mss.

    This is the correct production routing: a Windows desktop is a real
    display, so auto must not substitute synthetic stub frames for it.
    """
    _clear_session_env(monkeypatch)
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("detector.capture._mss", lambda: _FakeMss())
    capture = create_capture("auto")
    assert isinstance(capture, MSSCapture)
    capture.close()


def test_create_capture_auto_windows_mss_failure_falls_back_to_stub(monkeypatch):
    """Windows with a broken mss still falls back to stub, with a warning."""
    _clear_session_env(monkeypatch)
    monkeypatch.setattr("sys.platform", "win32")

    def _broken():
        raise RuntimeError("no display")

    monkeypatch.setattr("detector.capture._mss", _broken)
    capture = create_capture("auto")
    assert isinstance(capture, StubCapture)
