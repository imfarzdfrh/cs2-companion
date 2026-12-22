"""Pytest fixtures for detector tests."""

import numpy as np
import pytest

from detector.capture import StubCapture
from detector.config import DetectorConfig
from detector.detector_loop import MatchDetector
from detector.events import EventProcessor
from detector.matching import OCRMatcher, TemplateMatcher


@pytest.fixture
def blank_frame():
    """A blank 1920x1080 RGB frame."""
    return np.zeros((1080, 1920, 3), dtype=np.uint8)


@pytest.fixture
def stub_capture():
    """A StubCapture preloaded with blank frames."""
    return StubCapture(size=(1920, 1080))


@pytest.fixture
def config():
    return DetectorConfig(
        fps=5.0,
        confidence_min=0.70,
        dedup_window_seconds=30.0,
        disappearance_frames=3,
        match_threshold=0.80,
    )
