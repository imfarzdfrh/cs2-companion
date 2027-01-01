"""Configuration for the CS2 Match Found detector.

All values are tunable via environment variables or the constructor.

Precedence (highest first):

1. an explicit value passed to the constructor (which is how an explicit
   CLI flag reaches this class),
2. the ``CS2_DETECT_*`` environment variable,
3. the application default.

Environment variables are read when the config object is constructed
(``default_factory``), not when the module is imported, so the middle
layer of that precedence chain is real rather than a snapshot frozen at
import time.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class DetectorConfig:
    # --- Capture ---
    # Frames per second to scan. Higher = lower latency, higher CPU.
    fps: float = field(default_factory=lambda: _env_float("CS2_DETECT_FPS", 5.0))
    # Capture region: None = full screen. (left, top, right, bottom) in pixels.
    capture_region: tuple[int, int, int, int] | None = None
    # Monitor index for MSS (0 = all monitors combined).
    monitor: int = field(default_factory=lambda: _env_int("CS2_DETECT_MONITOR", 0))
    # Capture backend: auto | mss | stub | x11 | wayland.
    capture_backend: str = field(
        default_factory=lambda: os.environ.get("CS2_DETECT_BACKEND", "auto")
    )

    # --- Template matching ---
    # Path to a reference "Match Found" prompt image (grayscale PNG).
    template_path: str | None = field(
        default_factory=lambda: os.environ.get("CS2_DETECT_TEMPLATE")
    )
    # Match threshold (0..1). Higher = stricter.
    match_threshold: float = field(
        default_factory=lambda: _env_float("CS2_DETECT_THRESHOLD", 0.80)
    )
    # Resize scale for template matching (1.0 = native resolution).
    match_scale: float = field(default_factory=lambda: _env_float("CS2_DETECT_SCALE", 1.0))

    # --- OCR ---
    # OCR language for tesseract.
    ocr_lang: str = field(
        default_factory=lambda: os.environ.get("CS2_DETECT_OCR_LANG", "eng")
    )
    # OCR keyword to look for (case-insensitive substring).
    ocr_keyword: str = field(
        default_factory=lambda: os.environ.get(
            "CS2_DETECT_OCR_KEYWORD", "Match Found"
        )
    )

    # --- Event processing ---
    # Minimum confidence (0..1) to raise a Match Found event.
    confidence_min: float = field(
        default_factory=lambda: _env_float("CS2_DETECT_CONFIDENCE_MIN", 0.70)
    )
    # Seconds to wait before re-emitting the same prompt (duplicate suppression).
    dedup_window_seconds: float = field(
        default_factory=lambda: _env_float("CS2_DETECT_DEDUP_WINDOW", 30.0)
    )
    # Consecutive frames the prompt must be absent before invalidating the event.
    disappearance_frames: int = field(
        default_factory=lambda: _env_int("CS2_DETECT_DISAPPEAR_FRAMES", 3)
    )
    # Maximum age (seconds) of an event before it is considered stale.
    max_event_age_seconds: float = field(
        default_factory=lambda: _env_float("CS2_DETECT_MAX_AGE", 300.0)
    )

    # --- Resource monitoring ---
    # Report CPU/RAM every N frames (0 = disabled).
    resource_report_interval_frames: int = field(
        default_factory=lambda: _env_int("CS2_DETECT_RESOURCE_INTERVAL", 60)
    )

    # --- Output ---
    # Directory to write detected event logs (JSON lines).
    event_log_dir: str | None = field(
        default_factory=lambda: os.environ.get("CS2_DETECT_LOG_DIR")
    )

    def __post_init__(self) -> None:
        if not 0.0 <= self.match_threshold <= 1.0:
            raise ValueError("match_threshold must be between 0 and 1")
        if not 0.0 <= self.confidence_min <= 1.0:
            raise ValueError("confidence_min must be between 0 and 1")
        if self.fps <= 0:
            raise ValueError("fps must be positive")
        if self.dedup_window_seconds < 0:
            raise ValueError("dedup_window_seconds must be non-negative")
        if self.match_scale <= 0:
            raise ValueError("match_scale must be positive")
        if self.disappearance_frames < 1:
            raise ValueError("disappearance_frames must be at least 1")
        if self.max_event_age_seconds <= 0:
            raise ValueError("max_event_age_seconds must be positive")
        if self.monitor < 0:
            raise ValueError("monitor must be non-negative")
        if self.capture_region is not None:
            if len(self.capture_region) != 4:
                raise ValueError("capture_region must be (left, top, right, bottom)")
            left, top, right, bottom = self.capture_region
            if left < 0 or top < 0 or right <= left or bottom <= top:
                raise ValueError(
                    "capture_region must satisfy 0 <= left < right and 0 <= top < bottom"
                )
        if not self.ocr_keyword.strip():
            raise ValueError("ocr_keyword must not be empty")
        if self.capture_backend.lower() not in {"auto", "mss", "stub", "x11", "wayland"}:
            raise ValueError(f"unknown capture_backend: {self.capture_backend!r}")


@dataclass
class CaptureConfig:
    """Per-backend capture options."""
    backend: str = "auto"  # auto | mss | x11 | wayland | stub
    monitor: int = 0
    region: tuple[int, int, int, int] | None = None
