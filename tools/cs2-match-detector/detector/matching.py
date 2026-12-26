"""Match detection: template matching and OCR for the CS2 "Match Found" prompt.

Detection is local and read-only. Reference templates are compared against
captured frames using OpenCV template matching; OCR is used as a secondary
confirmation signal. No screenshots are saved or transmitted.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

try:
    import pytesseract
except Exception:  # pragma: no cover - tesseract may not be installed
    pytesseract = None  # type: ignore[assignment]


@dataclass
class MatchResult:
    """Result of a single detection pass.

    Attributes:
        detected: whether a Match Found prompt was detected.
        confidence: combined confidence score (0..1).
        template_confidence: best template match score (0..1).
        ocr_confidence: OCR-based confidence (0..1), or None if OCR unavailable.
        location: (x, y) top-left of the best template match, or None.
        matched_at: monotonic timestamp of the detection.
        frame_size: (width, height) of the analyzed frame.
    """

    detected: bool
    confidence: float
    template_confidence: float
    ocr_confidence: Optional[float]
    location: Optional[tuple[int, int]]
    matched_at: float
    frame_size: tuple[int, int]


class TemplateMatcher:
    """OpenCV template matcher for the CS2 Match Found prompt.

    The reference template should be a grayscale PNG cropped tightly around
    the "Match Found" prompt text/banner as it appears in CS2 at the target
    resolution. Templates are resolution-sensitive; capture at the same
    resolution as gameplay (or scale consistently).
    """

    def __init__(
        self,
        template_path: Optional[str],
        threshold: float = 0.80,
        scale: float = 1.0,
        method: int = cv2.TM_CCOEFF_NORMED,
    ):
        self._template: Optional[np.ndarray] = None
        self._template_size: Optional[tuple[int, int]] = None
        self.threshold = threshold
        self.scale = scale
        self.method = method
        if template_path:
            self.load(template_path)

    def load(self, template_path: str) -> None:
        if not os.path.exists(template_path):
            raise FileNotFoundError(f"Template not found: {template_path}")
        img = cv2.imread(template_path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise ValueError(f"Failed to read template image: {template_path}")
        if self.scale != 1.0:
            new_w = max(1, int(img.shape[1] * self.scale))
            new_h = max(1, int(img.shape[0] * self.scale))
            # INTER_AREA is a downscale-only filter; upscaling with it
            # produces aliased templates that match poorly.
            interpolation = (
                cv2.INTER_AREA if self.scale < 1.0 else cv2.INTER_LINEAR
            )
            img = cv2.resize(img, (new_w, new_h), interpolation=interpolation)
        self._template = img
        self._template_size = (img.shape[1], img.shape[0])

    def has_template(self) -> bool:
        return self._template is not None

    @property
    def template_size(self) -> Optional[tuple[int, int]]:
        """(width, height) of the loaded template after scaling, or None."""
        return self._template_size

    def match(self, gray_frame: np.ndarray) -> tuple[float, Optional[tuple[int, int]]]:
        """Return (best_score, top_left_location) or (0.0, None)."""
        if self._template is None:
            return 0.0, None
        if gray_frame.shape[0] < self._template.shape[0] or gray_frame.shape[1] < self._template.shape[1]:
            return 0.0, None
        result = cv2.matchTemplate(gray_frame, self._template, self.method)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
        if self.method in (cv2.TM_SQDIFF, cv2.TM_SQDIFF_NORMED):
            score = 1.0 - float(min_val)
            loc = min_loc
        else:
            score = float(max_val)
            loc = max_loc
        return score, loc

    def detect(self, gray_frame: np.ndarray) -> tuple[bool, float, Optional[tuple[int, int]]]:
        score, loc = self.match(gray_frame)
        return bool(score >= self.threshold), score, loc


class OCRMatcher:
    """Optional OCR-based confirmation using pytesseract.

    Looks for a keyword (e.g. "Match Found") in the captured frame. Returns a
    confidence based on OCR word confidence for the matched region.
    """

    def __init__(self, keyword: str = "Match Found", lang: str = "eng"):
        self.keyword = keyword.lower()
        self.lang = lang
        self._available = False
        if pytesseract is not None:
            # The Python package alone does not mean the tesseract binary
            # exists; verify it so status() never reports OCR as available
            # when every call will fail.
            try:
                pytesseract.get_tesseract_version()
                self._available = True
            except Exception:
                self._available = False

    def is_available(self) -> bool:
        return self._available

    def detect(self, frame_rgb: np.ndarray) -> Optional[float]:
        """Return OCR confidence (0..1) or None if OCR unavailable/no match."""
        if not self._available:
            return None
        try:
            import pytesseract as _pt

            data = _pt.image_to_data(
                frame_rgb, lang=self.lang, output_type=_pt.Output.DICT
            )
            texts = data.get("text", [])
            confs_raw = data.get("conf", [])

            def _conf(index: int) -> float:
                if index >= len(confs_raw):
                    return 0.0
                try:
                    return float(confs_raw[index])
                except (TypeError, ValueError):
                    return 0.0

            # Multi-word keywords (the default "Match Found") can never be
            # a substring of a single OCR token, so check the joined text
            # first and report the mean confidence of the tokens forming
            # the match. Single-word keywords still take the best token.
            full_text = " ".join(t for t in texts if t).lower()
            if self.keyword in full_text:
                matched = [
                    _conf(i)
                    for i, word in enumerate(texts)
                    if word and _conf(i) >= 0
                ]
                return min(max((sum(matched) / len(matched)) / 100.0, 0.0), 1.0)
            for i, word in enumerate(texts):
                if word and self.keyword in word.lower():
                    return min(max(_conf(i) / 100.0, 0.0), 1.0)
            return None
        except Exception:
            return None


def combine_confidence(
    template_conf: float, ocr_conf: Optional[float], template_weight: float = 0.7
) -> float:
    """Combine template and OCR confidences into a single 0..1 score."""
    if ocr_conf is None:
        return template_conf
    return template_weight * template_conf + (1.0 - template_weight) * ocr_conf
