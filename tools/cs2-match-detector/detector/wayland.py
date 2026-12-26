"""Native Wayland screen capture via the XDG Desktop Portal ScreenCast API.

This backend is the only supported way to capture a real desktop on a pure
Wayland session. X11-style grabs (e.g. ``mss``) return black frames there
because the compositor does not expose a shared X11 surface. The standard
flow implemented here is:

1. ``CreateSession`` on ``org.freedesktop.portal.ScreenCast``.
2. ``SelectSources`` (window picker, cursor embedded).
3. ``Start`` — the user confirms in the system dialog; this returns the
   PipeWire node id and size hints.
4. ``OpenPipeWireRemote`` — a file descriptor for a PipeWire connection.
5. Frames are read from that stream and converted from BGRA to the RGB
   ``CaptureFrame`` format used by every other backend.

The portal protocol itself is delegated to the ``pipewire-capture``
package (Rust/PyO3 bindings over ashpd + PipeWire, cp39-abi3 wheels so it
installs on Python 3.9+ including 3.14). This module only adapts it to
the ``ScreenCapture`` interface, translates portal/library failures into
actionable errors, converts frames, and detects persistently black
streams. The library is loaded lazily and can be injected (``library=``)
so the portal lifecycle is unit-testable without a desktop session.

Security / behaviour guarantees:

* Capture only happens after the user grants permission in the system
  picker; a cancelled picker or denied request raises, never silently
  falls back to synthetic frames.
* No root privileges, no X11/XWayland requirement, no screenshots are
  written by this module.
* ``close()`` stops the PipeWire stream and closes the portal session;
  it is idempotent and safe to call after a failed start.
"""

from __future__ import annotations

import math
import time
from typing import Optional

import numpy as np

from .blackframe import (
    BLACK_FRAME_BRIGHT_FRACTION,
    BLACK_FRAME_BRIGHT_VALUE,
    BLACK_FRAME_MEAN_THRESHOLD,
    BLACK_FRAME_STRIDE,
    PERSISTENT_BLACK_FRAME_LIMIT,
    detect_black_frame as _detect_black_frame,
)
from .capture import CaptureFrame, ScreenCapture


class WaylandCaptureError(RuntimeError):
    """Raised when the portal/PipeWire capture cannot produce frames."""


def _load_pipewire_capture():
    """Import ``pipewire-capture`` and translate import failures.

    The wheel's native extension links against the system
    ``libpipewire-0.3.so.0``, so a missing system library surfaces as an
    ``ImportError`` at import time. Surface the install steps instead.
    """
    try:
        import pipewire_capture
    except ImportError as exc:
        raise WaylandCaptureError(
            "pipewire-capture is not installed or its native library cannot "
            f"be loaded ({exc}). Install the Python package with "
            "'pip install pipewire-capture' and the system libraries with "
            "'sudo apt install libpipewire-0.3-0 xdg-desktop-portal' "
            "(plus xdg-desktop-portal-gnome on GNOME). "
            "See tools/cs2-match-detector/README.md."
        ) from exc
    return pipewire_capture


def bgra_to_rgb(frame: np.ndarray) -> np.ndarray:
    """Convert a BGRA uint8 frame (H, W, 4) to a contiguous RGB array."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 4:
        raise WaylandCaptureError(
            f"unexpected frame shape from PipeWire stream: "
            f"{getattr(frame, 'shape', type(frame))!r} (expected HxWx4 BGRA)"
        )
    if frame.dtype != np.uint8:
        raise WaylandCaptureError(
            f"unexpected frame dtype from PipeWire stream: {frame.dtype} "
            "(expected uint8)"
        )
    # Channel order BGRA -> RGB: reverse the first three channels, drop alpha.
    return np.ascontiguousarray(frame[:, :, 2::-1])


def detect_black_frame(
    image: np.ndarray,
    *,
    mean_threshold: float = BLACK_FRAME_MEAN_THRESHOLD,
    bright_value: int = BLACK_FRAME_BRIGHT_VALUE,
    bright_fraction: float = BLACK_FRAME_BRIGHT_FRACTION,
    stride: int = BLACK_FRAME_STRIDE,
) -> bool:
    """Heuristic for a *capture failure* black frame, not a dark game scene.

    A frame counts as black only when its sampled mean is essentially zero
    *and* fewer than ``bright_fraction`` of sampled pixels have any channel
    above ``bright_value``. A legitimate dark scene (menus, loading screens)
    still has UI text, a cursor, or a vignette above the bright threshold,
    and a non-zero mean. Sampling every ``stride``-th pixel keeps this cheap
    on 4K frames.

    The implementation lives in ``detector/blackframe.py`` so the Wayland
    and ``mss`` backends cannot drift apart; this wrapper preserves the
    historical import path and signature.
    """
    return _detect_black_frame(
        image,
        mean_threshold=mean_threshold,
        bright_value=bright_value,
        bright_fraction=bright_fraction,
        stride=stride,
    )


class WaylandCapture(ScreenCapture):
    """Screen capture on Wayland via the XDG Desktop Portal + PipeWire.

    Constructing the backend performs the portal consent flow (blocking
    window picker). A denied or cancelled request raises
    ``WaylandCaptureError``; the backend never substitutes synthetic frames.
    """

    # Number of consecutive black frames before capture() reports the
    # stream as unusable (at 5 fps this is 2 seconds of pure black).
    # Shared with the mss black-frame diagnostics so the two backends use
    # one reviewed window, not two drifting copies.
    DEFAULT_BLACK_FRAME_LIMIT = PERSISTENT_BLACK_FRAME_LIMIT

    def __init__(
        self,
        monitor: int = 0,
        region: Optional[tuple[int, int, int, int]] = None,
        fps: float = 5.0,
        capture_interval: Optional[float] = None,
        black_frame_limit: int = DEFAULT_BLACK_FRAME_LIMIT,
        black_mean_threshold: float = 1.0,
        first_frame_timeout: float = 5.0,
        frame_timeout: float = 2.0,
        library=None,
    ):
        if capture_interval is None:
            if fps <= 0:
                raise ValueError("fps must be positive")
            capture_interval = 1.0 / fps
        if not math.isfinite(capture_interval) or capture_interval < 0:
            raise ValueError("capture_interval must be finite and non-negative")
        if black_frame_limit < 1:
            raise ValueError("black_frame_limit must be at least 1")
        if first_frame_timeout <= 0 or frame_timeout <= 0:
            raise ValueError("frame timeouts must be positive")

        self._monitor = monitor
        self._region = region
        self._capture_interval = capture_interval
        self._black_frame_limit = black_frame_limit
        self._black_mean_threshold = black_mean_threshold
        self._first_frame_timeout = first_frame_timeout
        self._frame_timeout = frame_timeout
        self._consecutive_black = 0
        self._has_frame = False
        self._closed = False
        self._session = None
        self._stream = None
        self._hint_size = (0, 0)

        if library is not None:
            module = library
        else:
            try:
                module = _load_pipewire_capture()
            except ImportError as exc:  # loader itself converts real imports
                raise WaylandCaptureError(
                    f"pipewire-capture could not be loaded ({exc}). Install "
                    "it with 'pip install pipewire-capture' and the system "
                    "package libpipewire-0.3-0."
                ) from exc
        if not module.is_available():
            raise WaylandCaptureError(
                "The ScreenCast desktop portal is not available on this "
                "session bus. Make sure xdg-desktop-portal is running and "
                "you are logged into a Wayland desktop session "
                "(XDG_SESSION_TYPE=wayland). On GNOME also install "
                "xdg-desktop-portal-gnome."
            )

        try:
            session = module.PortalCapture().select_window()
        except Exception as exc:  # noqa: BLE001 - portal errors vary by backend
            raise WaylandCaptureError(
                f"ScreenCast portal request failed ({exc}). The portal "
                "denied the request, the dialog timed out, or the "
                "compositor rejected the stream. Re-run and approve the "
                "screen-sharing dialog, or pick a different window."
            ) from exc
        if session is None:
            raise WaylandCaptureError(
                "Screen-sharing selection was cancelled. No capture was "
                "started. Re-run the detector and approve the system "
                "window picker to capture."
            )
        self._session = session
        self._hint_size = (max(0, int(session.width)), max(0, int(session.height)))
        if int(session.fd) < 0:
            self._teardown()
            raise WaylandCaptureError(
                "ScreenCast portal returned an invalid PipeWire file "
                "descriptor. The compositor may not support PipeWire "
                "screencasting; try a different window or update the "
                "portal packages."
            )
        try:
            self._stream = module.CaptureStream(
                session.fd,
                int(session.node_id),
                max(0, int(session.width)),
                max(0, int(session.height)),
                capture_interval=capture_interval,
            )
            self._stream.start()
        except Exception:
            self._teardown()
            raise WaylandCaptureError(
                "Failed to start the PipeWire capture stream from the "
                "portal session. The stream may have been revoked or the "
                "selected window closed. Re-run and select the window "
                "again."
            )

    # ------------------------------------------------------------------ API
    def list_monitors(self) -> list[dict]:
        if self._session is None:
            return []
        return [
            {
                "width": self._hint_size[0],
                "height": self._hint_size[1],
                "mon": self._monitor,
            }
        ]

    def capture(
        self, region: Optional[tuple[int, int, int, int]] = None
    ) -> CaptureFrame:
        if self._closed or self._stream is None:
            raise RuntimeError(
                "WaylandCapture is closed; create a new backend to capture "
                "again (a closed portal session cannot be restarted)."
            )
        region = region or self._region
        if region is not None:
            left, top, right, bottom = region
            if left < 0 or top < 0 or right <= left or bottom <= top:
                raise ValueError(
                    "region must satisfy 0 <= left < right and 0 <= top < bottom"
                )

        timeout = self._first_frame_timeout if not self._has_frame else self._frame_timeout
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._stream.window_invalid:
                error = getattr(self._stream, "error", None)
                self._teardown()
                raise WaylandCaptureError(
                    "The Wayland capture stream ended"
                    + (f": {error}" if error else " (window closed or stream disconnected)")
                    + ". Re-run the detector and select the window again."
                )
            frame = self._stream.get_frame()
            if frame is not None:
                self._has_frame = True
                image = bgra_to_rgb(frame)
                if detect_black_frame(
                    image, mean_threshold=self._black_mean_threshold
                ):
                    self._consecutive_black += 1
                    if self._consecutive_black >= self._black_frame_limit:
                        # Reset so a recovered stream can capture again,
                        # but surface the failure now instead of matching
                        # templates against black frames forever.
                        self._consecutive_black = 0
                        raise WaylandCaptureError(
                            f"Received {self._black_frame_limit} consecutive "
                            "black frames from the Wayland capture stream. "
                            "The portal granted capture but the compositor "
                            "is delivering black frames (common when a "
                            "fullscreen-exclusive window is selected). Try "
                            "capturing the CS2 window in borderless "
                            "windowed mode, re-run and pick the window in "
                            "the picker, and update xdg-desktop-portal / "
                            "pipewire-capture if the problem persists."
                        )
                else:
                    self._consecutive_black = 0
                if region is not None:
                    left, top, right, bottom = region
                    if right > image.shape[1] or bottom > image.shape[0]:
                        raise ValueError("region extends beyond the frame")
                    image = image[top:bottom, left:right]
                return CaptureFrame(
                    image=np.ascontiguousarray(image),
                    monitor=self._monitor,
                    captured_at=time.monotonic(),
                    size=(image.shape[1], image.shape[0]),
                )
            time.sleep(0.01)
        raise WaylandCaptureError(
            f"No frame received from the Wayland capture stream within "
            f"{timeout:.1f}s. The selected window may have closed or the "
            "stream may be stalled; re-run and select the window again."
        )

    def close(self) -> None:
        """Stop the stream and close the portal session. Idempotent."""
        self._teardown()

    # ------------------------------------------------------------------
    def _teardown(self) -> None:
        if self._closed and self._stream is None and self._session is None:
            return
        self._closed = True
        stream, session = self._stream, self._session
        self._stream = None
        self._session = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:  # noqa: BLE001 - cleanup must not raise
                pass
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001 - cleanup must not raise
                pass
