"""CS2 Match Found prompt detector — Phase 02-A proof of concept.

Detection only. No synthetic input, no memory access, no anti-cheat bypasses.
"""

from .config import DetectorConfig
from .events import MatchEvent, EventProcessor
from .matching import MatchResult, TemplateMatcher
from .capture import ScreenCapture, CaptureFrame
from .detector_loop import MatchDetector

__all__ = [
    "DetectorConfig",
    "MatchEvent",
    "EventProcessor",
    "MatchResult",
    "TemplateMatcher",
    "ScreenCapture",
    "CaptureFrame",
    "MatchDetector",
]
