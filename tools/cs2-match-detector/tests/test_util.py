"""Test utilities: generate synthetic frames that exercise the matcher."""

from __future__ import annotations

import numpy as np

# A synthetic "Match Found" banner: a white rectangle with a dark border,
# sized like a CS2 prompt at 1920x1080. Used as both template and frame content.
BANNER_COLOR = (240, 240, 240)  # near-white
BORDER_COLOR = (40, 40, 40)  # dark gray
TEXT_COLOR = (20, 20, 20)


def make_banner_frame(
    size: tuple[int, int] = (1920, 1080),
    banner_rect: tuple[int, int, int, int] = (760, 500, 1160, 600),
    present: bool = True,
    noise: float = 0.0,
) -> np.ndarray:
    """Create an RGB frame with an optional "Match Found" style banner.

    Args:
        size: (width, height).
        banner_rect: (left, top, right, bottom) of the banner.
        present: whether to draw the banner.
        noise: 0..1 fraction of pixels to randomize (tests robustness).
    """
    w, h = size
    frame = np.zeros((h, w, 3), dtype=np.uint8)
    # Background: dark game-ish gray.
    frame[:] = (30, 30, 35)
    if present:
        left, top, right, bottom = banner_rect
        # Fill banner.
        frame[top:bottom, left:right] = BANNER_COLOR
        # Border.
        frame[top:top + 3, left:right] = BORDER_COLOR
        frame[bottom - 3:bottom, left:right] = BORDER_COLOR
        frame[top:bottom, left:left + 3] = BORDER_COLOR
        frame[top:bottom, right - 3:right] = BORDER_COLOR
    if noise > 0:
        mask = np.random.random((h, w)) < noise
        frame[mask] = np.random.randint(0, 256, size=(int(mask.sum()), 3), dtype=np.uint8)
    return frame


def make_template_from_frame(frame: np.ndarray, rect: tuple[int, int, int, int]) -> np.ndarray:
    """Crop a grayscale template from a frame region."""
    import cv2

    left, top, right, bottom = rect
    crop = frame[top:bottom, left:right]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    return gray
