"""Screen capture backends for the CS2 Match Found detector.

Supported backends:
- ``mss`` (Windows, Linux X11, macOS) — cross-platform, no display server
  dependencies beyond a running X/Wayland session.
- ``stub`` — deterministic synthetic frames for automated testing (no real
  screen capture).
- ``x11`` / ``wayland`` — documented but not implemented in this POC;
  raising ``NotImplementedError`` with guidance. See docs/compatibility.md.

All capture is local to the user's machine. No screenshots are uploaded,
stored persistently, or transmitted. Frames are held in memory only for the
duration of one detection pass.
"""

from __future__ import annotations

import abc
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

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


class MSSCapture(ScreenCapture):
    """MSS-based screen capture (Windows, Linux X11, macOS)."""

    def __init__(self, monitor: int = 0, region: Optional[tuple[int, int, int, int]] = None):
        if _mss is None:
            raise RuntimeError("mss is not installed. pip install mss")
        self._sct = _mss()
        self._monitor_index = monitor
        self._region = region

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
        return CaptureFrame(
            image=img,
            monitor=self._monitor_index,
            captured_at=time.monotonic(),
            size=(grabbed.width, grabbed.height),
        )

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


def create_capture(backend: str = "auto", **kwargs) -> ScreenCapture:
    """Factory for capture backends.

    ``auto`` prefers mss when a real display is available, otherwise stub.
    """
    backend = backend.lower()
    if backend == "stub":
        return StubCapture(**kwargs)
    if backend == "mss":
        return MSSCapture(**kwargs)
    if backend in ("x11", "wayland"):
        raise NotImplementedError(
            f"The '{backend}' capture backend is not implemented in this POC. "
            "Use mss (cross-platform) or stub (testing). "
            "See docs/compatibility.md for X11/Wayland notes."
        )
    if backend == "auto":
        # Prefer mss if importable; fall back to stub, but warn loudly:
        # a stub silently substituted for a real display would run forever
        # on synthetic blank frames and report no detections.
        if _mss is not None:
            try:
                return MSSCapture(**kwargs)
            except Exception as exc:  # noqa: BLE001 - fallback is intentional
                import sys

                print(
                    f"[detector] WARNING: mss capture unavailable ({exc}); "
                    "falling back to stub backend (synthetic frames only).",
                    file=sys.stderr,
                )
                return StubCapture(**kwargs)
        import sys

        print(
            "[detector] WARNING: mss is not installed; "
            "falling back to stub backend (synthetic frames only).",
            file=sys.stderr,
        )
        return StubCapture(**kwargs)
    raise ValueError(f"Unknown capture backend: {backend}")
