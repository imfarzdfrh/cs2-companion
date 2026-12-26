"""Persistent black-frame diagnostics shared by the capture backends.

A *capture failure* black frame (the compositor or display server grants
capture but delivers nothing) must be told apart from ordinary dark
gameplay. The heuristic here is deliberately conservative: a frame only
counts as black when its sampled mean is essentially zero **and** fewer
than a tiny fraction of sampled pixels carry any meaningful brightness.
Real CS2 scenes — dark menus, loading screens, the buy menu, the
scoreboard over a dark map — always keep UI text, a cursor, HUD elements
or a vignette above the bright threshold, so they are never classified as
capture failures.

Diagnostics here are *observational only*:

- nothing raises,
- nothing changes detection thresholds or event lifecycle,
- nothing ever substitutes synthetic frames for a dead capture stream.

The single source of truth for the brightness heuristic lives in this
module; the Wayland backend imports it so both backends cannot drift.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Callable, Optional, Union

import numpy as np

# --- brightness heuristic (unchanged values: these are not tunables to
# --- adjust without owner approval, they are the reviewed defaults)
BLACK_FRAME_MEAN_THRESHOLD = 1.0
BLACK_FRAME_BRIGHT_VALUE = 32
BLACK_FRAME_BRIGHT_FRACTION = 0.001
BLACK_FRAME_STRIDE = 8

# Consecutive black frames before a persistent-black-frame warning is
# raised. At the default 5 fps this is two seconds of pure black, the
# same window the Wayland backend treats as an unusable stream.
PERSISTENT_BLACK_FRAME_LIMIT = 10


def detect_black_frame(
    image: np.ndarray,
    *,
    mean_threshold: float = BLACK_FRAME_MEAN_THRESHOLD,
    bright_value: int = BLACK_FRAME_BRIGHT_VALUE,
    bright_fraction: float = BLACK_FRAME_BRIGHT_FRACTION,
    stride: int = BLACK_FRAME_STRIDE,
) -> bool:
    """Return True only for a *capture-failure* black frame.

    A frame counts as black only when its sampled mean is essentially zero
    *and* fewer than ``bright_fraction`` of sampled pixels have any channel
    above ``bright_value``. A legitimate dark scene (menus, loading screens)
    still has UI text, a cursor, or a vignette above the bright threshold,
    and a non-zero mean. Sampling every ``stride``-th pixel keeps this cheap
    on 4K frames.
    """
    if image is None or getattr(image, "size", 0) == 0:
        return True
    sample = image[::stride, ::stride]
    if sample.size == 0:
        return True
    try:
        mean = float(sample.mean())
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return False
    if mean >= mean_threshold:
        return False
    try:
        bright = float((sample.max(axis=2) > bright_value).mean())
    except (AttributeError, TypeError, ValueError):  # pragma: no cover - 2-D input
        bright = float((sample > bright_value).mean())
    return bright < bright_fraction


def frame_brightness_stats(
    image: np.ndarray,
    *,
    bright_value: int = BLACK_FRAME_BRIGHT_VALUE,
    stride: int = BLACK_FRAME_STRIDE,
) -> dict:
    """Cheap brightness statistics used in warning/recovery messages."""
    if image is None or getattr(image, "size", 0) == 0:
        return {"mean": 0.0, "max": 0, "bright_fraction": 0.0}
    sample = image[::stride, ::stride]
    if sample.size == 0:
        return {"mean": 0.0, "max": 0, "bright_fraction": 0.0}
    try:
        bright = float((sample.max(axis=2) > bright_value).mean())
        peak = int(sample.max())
    except (AttributeError, TypeError, ValueError):  # pragma: no cover - 2-D input
        bright = float((sample > bright_value).mean())
        peak = int(sample.max())
    return {
        "mean": float(sample.mean()),
        "max": peak,
        "bright_fraction": bright,
    }


@dataclass(frozen=True)
class BlackFrameDiagnostics:
    """Read-only snapshot of black-frame accounting for one capture backend."""

    frames_observed: int = 0
    black_frames: int = 0
    consecutive_black_frames: int = 0
    incidents: int = 0
    warnings_emitted: int = 0
    suppressed_warnings: int = 0
    recoveries: int = 0
    persistent: bool = False
    threshold_frames: int = PERSISTENT_BLACK_FRAME_LIMIT

    def as_dict(self) -> dict:
        return {
            "frames_observed": self.frames_observed,
            "black_frames": self.black_frames,
            "consecutive_black_frames": self.consecutive_black_frames,
            "incidents": self.incidents,
            "warnings_emitted": self.warnings_emitted,
            "suppressed_warnings": self.suppressed_warnings,
            "recoveries": self.recoveries,
            "persistent": self.persistent,
            "threshold_frames": self.threshold_frames,
        }


WarningEvents = Optional[str]  # "warning" | "recovery" | None

Reporter = Callable[[str], None]


def _stderr_reporter(message: str) -> None:  # pragma: no cover - trivial
    print(message, file=sys.stderr)


class BlackFrameMonitor:
    """Counts consecutive black frames and emits *suppressed* warnings.

    Warning policy (deliberately quiet so a genuinely dark or broken
    display cannot flood the operator's terminal):

    - The first warning is raised when ``limit`` consecutive black frames
      have been observed.
    - While the stream stays black the warning is **not** repeated; those
      frames are counted in ``suppressed_warnings`` instead.
    - A single recovery report follows the first real frame after a
      warned incident, including how long the outage lasted.
    - A later, separate incident warns again (one warning per incident).

    ``observe()`` never raises and never changes capture behaviour; the
    caller keeps returning real frames.
    """

    def __init__(
        self,
        *,
        limit: int = PERSISTENT_BLACK_FRAME_LIMIT,
        mean_threshold: float = BLACK_FRAME_MEAN_THRESHOLD,
        bright_value: int = BLACK_FRAME_BRIGHT_VALUE,
        bright_fraction: float = BLACK_FRAME_BRIGHT_FRACTION,
        stride: int = BLACK_FRAME_STRIDE,
        label: str = "capture",
        reporter: Optional[Reporter] = None,
        log: Optional[Callable[[str], None]] = None,
    ):
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self._limit = int(limit)
        self._mean_threshold = mean_threshold
        self._bright_value = bright_value
        self._bright_fraction = bright_fraction
        self._stride = stride
        self._label = label
        self._reporter = reporter or _stderr_reporter
        self._log = log

        self._frames_observed = 0
        self._black_frames = 0
        self._consecutive = 0
        self._incidents = 0
        self._warnings_emitted = 0
        self._suppressed = 0
        self._recoveries = 0
        self._warned_this_incident = False
        self._incident_length = 0
        self._last_stats: dict = {"mean": 0.0, "max": 0, "bright_fraction": 0.0}

    # ------------------------------------------------------------- public API
    @property
    def limit(self) -> int:
        return self._limit

    @property
    def consecutive_black_frames(self) -> int:
        return self._consecutive

    def is_persistent(self) -> bool:
        return self._consecutive >= self._limit

    def observe(self, image: Union[np.ndarray, None], *, context: str = "") -> WarningEvents:
        """Account for one captured frame.

        Returns ``"warning"`` when a new persistent-black incident was
        reported, ``"recovery"`` when real frames resumed after one, and
        ``None`` otherwise.
        """
        self._frames_observed += 1
        try:
            black = detect_black_frame(
                image,
                mean_threshold=self._mean_threshold,
                bright_value=self._bright_value,
                bright_fraction=self._bright_fraction,
                stride=self._stride,
            )
        except Exception:  # pragma: no cover - diagnostics must never raise
            return None

        if black:
            self._black_frames += 1
            self._consecutive += 1
            self._incident_length += 1
            if self._consecutive < self._limit:
                return None
            if self._warned_this_incident:
                self._suppressed += 1
                return None
            self._warned_this_incident = True
            self._incidents += 1
            self._warnings_emitted += 1
            self._last_stats = frame_brightness_stats(
                image, bright_value=self._bright_value, stride=self._stride
            )
            self._report(self._warning_message(context))
            return "warning"

        if not self._warned_this_incident:
            self._consecutive = 0
            self._incident_length = 0
            return None

        recovered_after = self._incident_length
        self._consecutive = 0
        self._incident_length = 0
        self._warned_this_incident = False
        self._recoveries += 1
        self._report(self._recovery_message(recovered_after, image, context))
        return "recovery"

    def diagnostics(self) -> BlackFrameDiagnostics:
        return BlackFrameDiagnostics(
            frames_observed=self._frames_observed,
            black_frames=self._black_frames,
            consecutive_black_frames=self._consecutive,
            incidents=self._incidents,
            warnings_emitted=self._warnings_emitted,
            suppressed_warnings=self._suppressed,
            recoveries=self._recoveries,
            persistent=self.is_persistent(),
            threshold_frames=self._limit,
        )

    def reset(self) -> None:
        """Forget counters (used when a backend is reopened)."""
        self._frames_observed = 0
        self._black_frames = 0
        self._consecutive = 0
        self._incidents = 0
        self._warnings_emitted = 0
        self._suppressed = 0
        self._recoveries = 0
        self._warned_this_incident = False
        self._incident_length = 0

    # -------------------------------------------------------------- internals
    def _report(self, message: str) -> None:
        try:
            self._reporter(message)
        except Exception:  # pragma: no cover - reporting must never raise
            pass
        if self._log is not None:
            try:
                self._log(message)
            except Exception:  # pragma: no cover - see above
                pass

    def _warning_message(self, context: str) -> str:
        suffix = f" ({context})" if context else ""
        return (
            f"[{self._label}] WARNING: {self._limit} consecutive black frames"
            f"{suffix} — sampled mean={self._last_stats['mean']:.2f}, "
            f"max={self._last_stats['max']}, "
            f"bright_fraction={self._last_stats['bright_fraction']:.4f}. "
            "Capture is delivering empty frames: this is a capture failure, "
            "not dark gameplay. Detection continues and keeps matching real "
            "frames (no synthetic frames are substituted). Troubleshooting: "
            "run CS2 in borderless windowed mode, start the detector inside "
            "the same user session as the game, disable HDR/overlays that "
            "hijack the desktop composition, and re-check the monitor index "
            "and capture region with `python capture_screen.py`."
        )

    def _recovery_message(
        self, recovered_after: int, image: Union[np.ndarray, None], context: str
    ) -> str:
        stats = frame_brightness_stats(
            image, bright_value=self._bright_value, stride=self._stride
        )
        suffix = f" ({context})" if context else ""
        return (
            f"[{self._label}] RECOVERED: real frames resumed after "
            f"{recovered_after} black frame(s){suffix} — "
            f"mean={stats['mean']:.2f}, max={stats['max']}, "
            f"bright_fraction={stats['bright_fraction']:.4f}; "
            f"incidents={self._incidents}, recoveries={self._recoveries}, "
            f"suppressed_warning_frames={self._suppressed}."
        )
