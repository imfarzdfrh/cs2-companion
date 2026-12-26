"""Regression tests for OCR matched-token confidence (P0-B / D1).

The detector's OCR confirmation must score **only** the tokens that form
the configured keyword. Before the fix, the phrase branch averaged the
confidence of every token tesseract returned, so unrelated low-confidence
noise diluted a genuine "MATCH FOUND" and unrelated high-confidence UI
text could inflate it.

These tests use an injected fake tesseract module: no tesseract binary and
no display are required, and the OCR output can be shaped into the
malformed forms real runs produce.
"""

from __future__ import annotations

import numpy as np
import pytest

from detector.matching import OCRMatcher, combine_confidence


class FakeOutput:
    DICT = "dict"


class FakeTesseract:
    """Minimal stand-in for the ``pytesseract`` module."""

    Output = FakeOutput

    def __init__(self, data=None, error: Exception | None = None, version="5.3.0"):
        self._data = data
        self._error = error
        self._version = version
        self.calls: list[dict] = []

    def get_tesseract_version(self):
        if self._version is None:
            raise RuntimeError("tesseract binary not found")
        return self._version

    def image_to_data(self, image, lang=None, output_type=None):
        self.calls.append({"lang": lang, "output_type": output_type})
        if self._error is not None:
            raise self._error
        return self._data


def _data(texts, confs=None):
    """Build an ``image_to_data`` result dict."""
    words = list(texts)
    if confs is None:
        confs = [95] * len(words)
    return {"text": words, "conf": list(confs)}


def _matcher(data=None, *, keyword="Match Found", lang="eng", error=None):
    fake = FakeTesseract(data, error=error)
    matcher = OCRMatcher(keyword=keyword, lang=lang, tesseract=fake)
    assert matcher.is_available(), "fake tesseract should report available"
    return matcher, fake


FRAME = np.zeros((60, 240, 3), dtype=np.uint8)


# --------------------------------------------------------------------- D1 core
def test_confidence_uses_only_matched_phrase_tokens():
    """Unrelated tokens (low or high confidence) must not affect the score."""
    matcher, _ = _matcher(
        _data(
            ["lobby", "MATCH", "FOUND", "x2", "PLAY"],
            [3, 90, 70, 12, 100],
        )
    )
    confidence = matcher.detect(FRAME)

    assert confidence == pytest.approx(0.80)
    assert matcher.last_match is not None
    assert matcher.last_match["matched_words"] == ["match", "found"]
    assert matcher.last_match["occurrences"] == 1
    assert matcher.last_match["ignored_token_count"] == 3


def test_unrelated_low_confidence_tokens_do_not_dilute_confidence():
    """A wall of noise must not drag a real phrase below its own score."""
    texts = ["MAP", "T", "CT", "1:34", "MATCH", "FOUND", "0", "1", "2"]
    confs = [4, 2, 0, 1, 96, 94, 0, 3, 1]
    matcher, _ = _matcher(_data(texts, confs))

    assert matcher.detect(FRAME) == pytest.approx(0.95)


def test_unrelated_high_confidence_tokens_do_not_inflate_confidence():
    matcher, _ = _matcher(_data(["MATCH", "FOUND", "STEAM", "ALERTS"], [60, 40, 100, 100]))

    assert matcher.detect(FRAME) == pytest.approx(0.50)


def test_repeated_phrase_averages_every_occurrence():
    """Two visible prompts must contribute both occurrences, not just one."""
    matcher, _ = _matcher(_data(["MATCH", "FOUND", "MATCH", "FOUND"], [100, 50, 20, 30]))
    confidence = matcher.detect(FRAME)

    assert matcher.last_match is not None
    assert matcher.last_match["occurrences"] == 2
    assert matcher.last_match["matched_token_count"] == 4
    assert confidence == pytest.approx(0.50)


def test_missing_phrase_returns_none():
    """Keyword absent → no OCR confirmation signal (template score stands)."""
    matcher, _ = _matcher(_data(["MATCHING", "SEARCH", "FOUNDATIONS"], [99, 99, 99]))

    assert matcher.detect(FRAME) is None
    assert matcher.last_match is None


def test_punctuation_around_tokens_still_matches():
    """OCR punctuation must not break the phrase or leak into the score."""
    matcher, _ = _matcher(_data(["«MATCH:", "Found!", "—"], [90, 80, 5]))

    assert matcher.detect(FRAME) == pytest.approx(0.85)
    assert matcher.last_match is not None
    assert matcher.last_match["matched_words"] == ["match", "found"]


def test_phrase_glued_into_one_ocr_word_is_matched():
    """When OCR glues the phrase into one box, the box's own score is used."""
    matcher, _ = _matcher(_data(["MatchFound", "x"], [88, 1]))

    assert matcher.detect(FRAME) == pytest.approx(0.88)


def test_phrase_with_extra_glued_characters_is_not_matched():
    """Glued matching stays exact: "MatchFoundPrompt" is not the phrase.

    The matcher must not claim a confirmation from a token that merely
    starts with the keyword; that keeps the OCR signal conservative.
    """
    matcher, _ = _matcher(_data(["MatchFoundPrompt", "x"], [88, 1]))

    assert matcher.detect(FRAME) is None


# ------------------------------------------------------------------ single word
def test_single_word_keyword_uses_best_matching_token_only():
    """A single-word keyword scores its best occurrence, not the whole frame."""
    matcher, _ = _matcher(
        _data(["victory", "VICTORY BANNER", "loose"], [42, 91, 99]),
        keyword="Victory",
    )
    confidence = matcher.detect(FRAME)

    assert confidence == pytest.approx(0.91)
    assert matcher.last_match is not None
    # Only the tokens carrying the keyword are scored; unrelated tokens and
    # the lower-confidence occurrence do not drag the best match down.
    assert set(matcher.last_match["matched_words"]) == {"victory"}
    assert matcher.last_match["confidence"] == pytest.approx(0.91)


def test_single_word_keyword_absent_returns_none():
    matcher, _ = _matcher(_data(["match", "found"], [99, 99]), keyword="Victory")

    assert matcher.detect(FRAME) is None


# ------------------------------------------------------------------- malformed
def test_image_to_data_error_is_not_a_detection():
    matcher, _ = _matcher(error=RuntimeError("tesseract crashed"))

    assert matcher.detect(FRAME) is None


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        42,
        "not-a-dict",
        {"text": None, "conf": None},
        {"text": [], "conf": []},
        {"text": ["", "   ", "!!!"], "conf": [90, 90, 90]},
        {"text": ["MATCH", None, 7, b"FOUND"]},
        {"text": ["MATCH", "FOUND"], "conf": "nan"},
        {"text": ["MATCH", "FOUND"], "conf": [True, False]},
        {"text": ["MATCH", "FOUND"], "conf": [-1, -1]},
        {"text": ["MATCH", "FOUND"], "conf": [float("nan"), float("inf")]},
    ],
)
def test_malformed_ocr_output_degrades_to_none(payload):
    """Malformed OCR output must never raise and never invent confidence."""
    matcher, _ = _matcher(payload)

    assert matcher.detect(FRAME) is None


def test_truncated_confidence_list_scores_only_known_phrase_tokens():
    """A conf list shorter than the text list must not be padded with zeros."""
    matcher, _ = _matcher({"text": ["MATCH", "FOUND"], "conf": [90]})

    assert matcher.detect(FRAME) == pytest.approx(0.90)


def test_out_of_range_confidence_is_clamped():
    matcher, _ = _matcher(_data(["MATCH", "FOUND"], [140, 130]))

    assert matcher.detect(FRAME) == pytest.approx(1.0)


def test_no_tesseract_binary_means_no_ocr_signal():
    """An injected module without a usable binary must stay unavailable."""
    fake = FakeTesseract(_data(["MATCH", "FOUND"]), version=None)
    matcher = OCRMatcher(keyword="Match Found", tesseract=fake)

    assert not matcher.is_available()
    assert matcher.detect(FRAME) is None


# ------------------------------------------------------- thresholds unchanged
def test_phrase_confidence_feeds_the_unchanged_combiner():
    """The combined score keeps the reviewed 0.7/0.3 template/OCR weighting."""
    matcher, _ = _matcher(_data(["junk", "MATCH", "FOUND"], [2, 90, 80]))
    ocr_conf = matcher.detect(FRAME)

    assert ocr_conf == pytest.approx(0.85)
    assert combine_confidence(0.90, ocr_conf) == pytest.approx(0.7 * 0.90 + 0.3 * 0.85)
    assert combine_confidence(0.90, None) == pytest.approx(0.90)


def test_language_is_passed_through_unchanged():
    matcher, fake = _matcher(_data(["MATCH", "FOUND"]), lang="deu")
    matcher.detect(FRAME)

    assert fake.calls == [{"lang": "deu", "output_type": FakeOutput.DICT}]
