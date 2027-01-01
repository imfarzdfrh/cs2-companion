"""Match detection: template matching and OCR for the CS2 "Match Found" prompt.

Detection is local and read-only. Reference templates are compared against
captured frames using OpenCV template matching; OCR is used as a secondary
confirmation signal. No screenshots are saved or transmitted.
"""

from __future__ import annotations

import math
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


def _normalize_token(text: object) -> list[str]:
    """Lower-case, punctuation-stripped OCR token split into words.

    Tesseract commonly returns tokens such as ``"MATCH"``, ``"Found!"``,
    ``"found:"`` or ``"«match»"``. Confidence must be computed over the
    words that actually form the keyword, so surrounding punctuation is
    stripped from each token instead of breaking the match. Tokens that
    carry no alphanumeric content (pure punctuation, whitespace, ``None``)
    normalize to an empty list and are ignored.
    """
    if not isinstance(text, str):
        return []
    cleaned = " ".join(text.split()).lower()
    if not cleaned:
        return []
    words: list[str] = []
    for raw in cleaned.split(" "):
        start, end = 0, len(raw)
        while start < end and not raw[start].isalnum():
            start += 1
        while end > start and not raw[end - 1].isalnum():
            end -= 1
        word = raw[start:end]
        if word:
            words.append(word)
    return words


def _parse_confidence(raw: object) -> Optional[float]:
    """Parse a tesseract confidence into ``0..1``, or ``None`` if unusable.

    Tesseract reports ``-1`` for non-word boxes and may hand back strings,
    ``None``, NaN or infinities when OCR output is malformed. Anything
    unusable is excluded from the score rather than silently counted as a
    zero-scoring token (which used to drag the phrase confidence down).
    """
    if isinstance(raw, bool):  # bool is an int subclass; never a confidence
        return None
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return min(max(value / 100.0, 0.0), 1.0)


class OCRMatcher:
    """Optional OCR-based confirmation using pytesseract.

    Looks for a keyword (e.g. "Match Found") in the captured frame and
    reports the confidence of the words that form that keyword. Confidence
    is computed **only** from the matched phrase's tokens:

    - unrelated tokens (however confident or unconfident) never influence
      the score,
    - every occurrence of a repeated phrase contributes,
    - a phrase that is absent yields ``None`` (no confirmation signal),
    - punctuation around tokens is ignored,
    - malformed OCR output degrades to ``None`` instead of raising or
      scoring unrelated content.
    """

    def __init__(
        self,
        keyword: str = "Match Found",
        lang: str = "eng",
        *,
        tesseract: object = None,
    ):
        self.keyword = keyword.lower()
        self.lang = lang
        # Injectable for tests: the module is referenced (not re-imported)
        # so a stubbed tesseract can be exercised without the binary.
        self._pt = pytesseract if tesseract is None else tesseract
        self._available = False
        # Diagnostics: what the last detect() call actually matched on.
        self.last_match: Optional[dict] = None
        if self._pt is not None:
            # The Python package alone does not mean the tesseract binary
            # exists; verify it so status() never reports OCR as available
            # when every call will fail.
            try:
                self._pt.get_tesseract_version()  # type: ignore[attr-defined]
                self._available = True
            except Exception:
                self._available = False

    def is_available(self) -> bool:
        return self._available

    def _keyword_words(self) -> list[str]:
        words: list[str] = []
        for token in self.keyword.split():
            words.extend(_normalize_token(token))
        return words

    def _extract_tokens(self, data: object) -> list[tuple[str, Optional[float]]]:
        """Flatten tesseract's ``image_to_data`` dict into (word, conf) pairs."""
        if not isinstance(data, dict):
            return []
        texts = data.get("text", [])
        confs = data.get("conf", [])
        if isinstance(texts, str):
            texts = [texts]
        elif not isinstance(texts, (list, tuple)):
            return []
        if not isinstance(confs, (list, tuple)):
            confs = [confs]
        tokens: list[tuple[str, Optional[float]]] = []
        for index, raw_text in enumerate(texts):
            words = _normalize_token(raw_text)
            if not words:
                continue
            raw_conf = confs[index] if index < len(confs) else None
            conf = _parse_confidence(raw_conf)
            for word in words:
                tokens.append((word, conf))
        return tokens

    def _find_occurrences(
        self, tokens: list[tuple[str, Optional[float]]], words: list[str]
    ) -> list[list[int]]:
        """Return index lists for every occurrence of the keyword's words."""
        if not words or not tokens:
            return []
        occurrences: list[list[int]] = []
        if len(words) == 1:
            target = words[0]
            # Single-word keywords stay substring-based ("match" inside
            # "matchfound") so glued OCR words still confirm the phrase.
            for index, (word, _conf) in enumerate(tokens):
                if target in word:
                    occurrences.append([index])
            return occurrences

        span = len(words)
        for start in range(0, len(tokens) - span + 1):
            window = [tokens[start + offset][0] for offset in range(span)]
            if window == words:
                occurrences.append(list(range(start, start + span)))
        if occurrences:
            return occurrences
        # Fallback: OCR sometimes returns the phrase as fewer glued words
        # ("matchfound", "matchfoundprompt"). Compare joined spans.
        joined_keyword = "".join(words)
        for start in range(0, len(tokens)):
            for width in range(1, span + 1):
                if start + width > len(tokens):
                    break
                joined = "".join(tokens[start + offset][0] for offset in range(width))
                if joined == joined_keyword:
                    occurrences.append(list(range(start, start + width)))
        return occurrences

    def detect(self, frame_rgb: np.ndarray) -> Optional[float]:
        """Return OCR confidence (0..1) or None if OCR unavailable/no match."""
        self.last_match = None
        if not self._available:
            return None
        try:
            data = self._pt.image_to_data(  # type: ignore[attr-defined]
                frame_rgb, lang=self.lang, output_type=self._pt.Output.DICT  # type: ignore[attr-defined]
            )
        except Exception:
            return None
        try:
            return self._score(data)
        except Exception:  # pragma: no cover - malformed OCR output is defensive
            return None

    def _score(self, data: object) -> Optional[float]:
        words = self._keyword_words()
        if not words:
            return None
        tokens = self._extract_tokens(data)
        occurrences = self._find_occurrences(tokens, words)
        if not occurrences:
            return None
        matched_indices: set[int] = set()
        for occurrence in occurrences:
            matched_indices.update(occurrence)
        matched_confs = [
            tokens[index][1]
            for index in sorted(matched_indices)
            if tokens[index][1] is not None
        ]
        if not matched_confs:
            # The phrase is present but tesseract gave no usable confidence
            # for any of its words: no confirmation signal.
            return None
        if len(words) == 1:
            # A single-word keyword is satisfied by its strongest occurrence;
            # averaging repeated occurrences would let unrelated uses of the
            # same word dilute the evidence.
            confidence = max(matched_confs)
        else:
            confidence = sum(matched_confs) / len(matched_confs)
        confidence = min(max(confidence, 0.0), 1.0)
        self.last_match = {
            "confidence": confidence,
            "matched_words": [tokens[index][0] for index in sorted(matched_indices)],
            "matched_token_count": len(matched_indices),
            "occurrences": len(occurrences),
            "ignored_token_count": len(tokens) - len(matched_indices),
        }
        return confidence


def combine_confidence(
    template_conf: float, ocr_conf: Optional[float], template_weight: float = 0.7
) -> float:
    """Combine template and OCR confidences into a single 0..1 score."""
    if ocr_conf is None:
        return template_conf
    return template_weight * template_conf + (1.0 - template_weight) * ocr_conf
