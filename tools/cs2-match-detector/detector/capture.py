"""Screen capture backends for the CS2 Match Found detector.

Supported backends:
- ``mss`` (Windows, Linux X11, macOS) — cross-platform, no display server
  dependencies beyond a running X/Wayland session.
- ``wayland`` (Linux Wayland only) — native capture through the XDG Desktop
  Portal ScreenCast API and PipeWire (see ``detector/wayland.py``). This is
  the only backend that returns real frames on a pure Wayland session;
  ``mss`` returns black frames there.
- ``x11`` — alias for ``mss`` on Linux X11 sessions.
- ``stub`` — deterministic synthetic frames for automated testing (no real
  screen capture).
- ``auto`` — session-aware selection: Wayland sessions use ``wayland``,
  X11 sessions use ``mss``; with no display session it falls back to
  ``stub`` with a loud stderr warning. It never silently substitutes
  synthetic frames when a real session is present.

All capture is local to the user's machine. No screenshots are uploaded,
stored persistently, or transmitted. Frames are held in memory only for the
duration of one detection pass.
"""

from __future__ import annotations

import abc
import os
import sys
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .blackframe import BlackFrameMonitor

try:  # mss is optional at import time so tests can run without a display
    from mss import MSS as _mss
    from mss.tools import to_png as _mss_to_png  # noqa: F401  (available if needed)
except Exception:  # pragma: no cover - mss may not be installed in all envs
    _mss = None  # type: ignore[assignment]


@dataclass
class CaptureFrame:
    """A single captured screen frame.

    Attributes:
        image: numpy array, shape (height, width, 3), RGB uint8.
        monitor: monitor identifier used for capture.
        captured_at: monotonic timestamp when the frame was captured.
        size: (width, height) in pixels.
    """

    image: np.ndarray
    monitor: int
    captured_at: float
    size: tuple[int, int]

    def grayscale(self) -> np.ndarray:
        """Return a grayscale copy (height, width) uint8."""
        import cv2

        return cv2.cvtColor(self.image, cv2.COLOR_RGB2GRAY)

    def region(self, left: int, top: int, right: int, bottom: int) -> "CaptureFrame":
        """Return a cropped view of the frame."""
        if left < 0 or top < 0 or right <= left or bottom <= top:
            raise ValueError("region must satisfy 0 <= left < right and 0 <= top < bottom")
        if right > self.image.shape[1] or bottom > self.image.shape[0]:
            raise ValueError("region extends beyond the frame")
        crop = self.image[top:bottom, left:right]
        return CaptureFrame(
            image=crop,
            monitor=self.monitor,
            captured_at=self.captured_at,
            size=(crop.shape[1], crop.shape[0]),
        )


class ScreenCapture(abc.ABC):
    """Abstract screen capture backend."""

    @abc.abstractmethod
    def capture(self, region: Optional[tuple[int, int, int, int]] = None) -> CaptureFrame:
        """Capture one frame. Returns a CaptureFrame in RGB."""

    @abc.abstractmethod
    def list_monitors(self) -> list[dict]:
        """Return metadata for available monitors."""

    @abc.abstractmethod
    def close(self) -> None:
        """Release capture resources."""

    def diagnostics(self) -> Optional[dict]:
        """Optional capture-health counters (``None`` when unsupported).

        Backends that can distinguish a *capture failure* (empty/black
        frames from the display server) from ordinary dark gameplay
        report those counters here for the session summary. Nothing in
        the detection path depends on it.
        """
        return None


class MSSCapture(ScreenCapture):
    """MSS-based screen capture (Windows, Linux X11, macOS).

    Frames that are persistently black are reported as a capture failure
    (stderr warning once per incident, plus recovery diagnostics) but are
    still returned unchanged: detection thresholds, the event lifecycle,
    and backend selection are unaffected, and synthetic frames are never
    substituted for a broken capture stream.
    """

    def __init__(
        self,
        monitor: int = 0,
        region: Optional[tuple[int, int, int, int]] = None,
        black_frame_monitor: Optional[BlackFrameMonitor] = None,
    ):
        if _mss is None:
            raise RuntimeError("mss is not installed. pip install mss")
        self._sct = _mss()
        self._monitor_index = monitor
        self._region = region
        self._black_monitor = black_frame_monitor or BlackFrameMonitor(
            label="capture:mss"
        )

    def list_monitors(self) -> list[dict]:
        return [dict(m) for m in self._sct.monitors]

    def capture(
        self, region: Optional[tuple[int, int, int, int]] = None
    ) -> CaptureFrame:
        region = region or self._region
        monitor_spec: dict
        if region is not None:
            left, top, right, bottom = region
            if left < 0 or top < 0 or right <= left or bottom <= top:
                raise ValueError(
                    "region must satisfy 0 <= left < right and 0 <= top < bottom"
                )
            monitor_spec = {
                "left": left,
                "top": top,
                "width": right - left,
                "height": bottom - top,
                "mon": self._monitor_index,
            }
        else:
            monitors = self._sct.monitors
            idx = min(max(self._monitor_index, 0), len(monitors) - 1)
            monitor_spec = monitors[idx]

        grabbed = self._sct.grab(monitor_spec)
        # mss returns BGRA bytes; convert to RGB numpy array.
        img = np.frombuffer(grabbed.rgb, dtype=np.uint8).reshape(
            grabbed.height, grabbed.width, 3
        )
        # mss.grab already gives RGB in .rgb attribute (BGR in raw). Use as-is
        # but ensure contiguous and correct shape.
        img = np.ascontiguousarray(img)
        # Diagnostics only: never raises, never changes what is returned.
        self._black_monitor.observe(
            img, context=f"monitor {self._monitor_index}, {grabbed.width}x{grabbed.height}"
        )
        return CaptureFrame(
            image=img,
            monitor=self._monitor_index,
            captured_at=time.monotonic(),
            size=(grabbed.width, grabbed.height),
        )

    def diagnostics(self) -> dict:
        """Black-frame counters for the session summary (observability only)."""
        summary = self._black_monitor.diagnostics().as_dict()
        summary["backend"] = "mss"
        return summary

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass


class StubCapture(ScreenCapture):
    """Deterministic synthetic capture backend for automated testing.

    Feeds a programmable sequence of frames. Each frame is a solid-color image
    with an optional embedded "match found" banner region so template/OCR
    matching can be exercised without a real display.
    """

    def __init__(
        self,
        frames: list[np.ndarray] | None = None,
        size: tuple[int, int] = (1920, 1080),
        monitor: int = 0,
        region: Optional[tuple[int, int, int, int]] = None,
    ):
        self._frames = list(frames or [])
        self._index = 0
        self._size = size
        self._monitor = monitor
        self._region = region
        self._captured_at = 0.0

    def push_frame(self, image: np.ndarray) -> None:
        """Append a frame to the queue."""
        self._frames.append(image)

    def set_frame(self, index: int, image: np.ndarray) -> None:
        """Replace the frame at ``index``."""
        self._frames[index] = image

    def list_monitors(self) -> list[dict]:
        return [{"width": self._size[0], "height": self._size[1], "mon": self._monitor}]

    def capture(
        self, region: Optional[tuple[int, int, int, int]] = None
    ) -> CaptureFrame:
        region = region or self._region
        if self._index < len(self._frames):
            img = self._frames[self._index]
        else:
            # No more frames: repeat the last frame (or a blank if empty).
            if self._frames:
                img = self._frames[-1]
            else:
                img = np.zeros((self._size[1], self._size[0], 3), dtype=np.uint8)
        self._index += 1
        self._captured_at = time.monotonic()
        if region is not None:
            left, top, right, bottom = region
            img = img[top:bottom, left:right]
        return CaptureFrame(
            image=np.ascontiguousarray(img),
            monitor=self._monitor,
            captured_at=self._captured_at,
            size=(img.shape[1], img.shape[0]),
        )

    def close(self) -> None:
        pass


def detect_session_type(env: Optional[dict] = None) -> Optional[str]:
    """Return ``"wayland"``, ``"x11"``, or ``None`` for the current session.

    Prefers ``XDG_SESSION_TYPE``, then ``WAYLAND_DISPLAY`` / ``DISPLAY``.
    ``None`` means no desktop session was detected (headless, CI, tests).
    """
    env = os.environ if env is None else env
    session = (env.get("XDG_SESSION_TYPE") or "").strip().lower()
    if session in ("wayland", "x11"):
        return session
    if env.get("WAYLAND_DISPLAY"):
        return "wayland"
    if env.get("DISPLAY"):
        return "x11"
    return None


def create_capture(backend: str = "auto", **kwargs) -> ScreenCapture:
    """Factory for capture backends.

    ``fps`` is accepted for every backend and only used by ``wayland``
    (to size its PipeWire ``capture_interval``); other backends ignore it.

    ``auto`` is session-aware: Wayland sessions use the portal backend,
    X11 sessions use MSS, and headless environments fall back to ``stub``
    with a loud stderr warning. When a real session is present the
    selected backend's errors propagate — ``auto`` never silently
    substitutes synthetic frames for a live display.
    """
    backend = backend.lower()
    fps = kwargs.pop("fps", None)
    if backend == "stub":
        return StubCapture(**kwargs)
    if backend == "mss" or backend == "x11":
        return MSSCapture(**kwargs)
    if backend == "wayland":
        # Imported lazily so non-Wayland installs never pay for (or fail
        # on) the pipewire-capture dependency.
        from .wayland import WaylandCapture

        return WaylandCapture(fps=fps if fps is not None else 5.0, **kwargs)
    if backend == "auto":
        session = detect_session_type()
        if session == "wayland":
            from .wayland import WaylandCapture

            return WaylandCapture(fps=fps if fps is not None else 5.0, **kwargs)
        if session == "x11":
            return MSSCapture(**kwargs)
        # No desktop session: only the headless/CI case where a synthetic
        # backend is honest. Warn loudly so nobody mistakes it for real
        # capture. On non-Linux desktops (Windows/macOS, no XDG vars) MSS
        # is still the real backend.
        if sys.platform != "linux" and _mss is not None:
            try:
                return MSSCapture(**kwargs)
            except Exception as exc:  # noqa: BLE001 - fallback is intentional
                print(
                    f"[detector] WARNING: mss capture unavailable ({exc}); "
                    "falling back to stub backend (synthetic frames only).",
                    file=sys.stderr,
                )
        else:
            print(
                "[detector] WARNING: no desktop session detected "
                "(XDG_SESSION_TYPE/WAYLAND_DISPLAY/DISPLAY unset); "
                "falling back to stub backend (synthetic frames only).",
                file=sys.stderr,
            )
        return StubCapture(**kwargs)
    raise ValueError(f"Unknown capture backend: {backend}")
