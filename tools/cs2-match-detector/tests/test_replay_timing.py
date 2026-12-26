"""Replay timing & deduplication regression tests.

These pin the behaviour behind the owner's validation result (48 frames,
2 template matches, 1 event, 0 suppressed duplicates): the second
positive was suppressed by the intentional 30s dedup cooldown after a
disappearance expiry, but the suppressed-detection counter was never
exposed by ``status_summary()``. Filename-based timing preserves real
capture intervals (11.111 s) instead of compressing them to 1.4 s.
"""

from __future__ import annotations

import json
from datetime import datetime

import cv2
import pytest

import replay
from tests.test_util import make_banner_frame, make_template_from_frame

BANNER_RECT = (760, 500, 1160, 600)
FIRST_POSITIVE = "20261223_161020_926.png"  # confidence 0.999970 in validation
SECOND_POSITIVE = "20261223_161032_037.png"  # confidence 0.999583, 11.111 s later


def _write(tmp_path, name, present):
    cv2.imwrite(str(tmp_path / name), make_banner_frame(present=present))


def _make_template(tmp_path):
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(
        str(template_path),
        make_template_from_frame(make_banner_frame(present=True), BANNER_RECT),
    )
    return template_path


def _owner_layout(tmp_path):
    """Two positives 11.111 s apart with six negative frames between them."""
    frame_dir = tmp_path / "frames"
    frame_dir.mkdir()
    _write(frame_dir, FIRST_POSITIVE, present=True)
    for i in range(1, 7):  # 16:10:21 .. 16:10:26, strictly between the positives
        _write(frame_dir, f"20261223_16102{i}_000.png", present=False)
    _write(frame_dir, SECOND_POSITIVE, present=True)
    return frame_dir, _make_template(tmp_path)


# ------------------------------------------------------------ parse helper
def test_parse_filename_timestamp_valid():
    assert replay.parse_filename_timestamp(FIRST_POSITIVE) == datetime(
        2026, 12, 23, 16, 10, 20, 926000
    )
    # Suffix after the milliseconds is allowed.
    assert replay.parse_filename_timestamp(
        "20261223_161020_926_frame.png"
    ) == datetime(2026, 12, 23, 16, 10, 20, 926000)


def test_parse_filename_timestamp_rejects_bad_names():
    assert replay.parse_filename_timestamp("frame_001.png") is None
    assert replay.parse_filename_timestamp("20261223_161020.png") is None
    assert replay.parse_filename_timestamp("20261323_161020_926.png") is None


# ------------------------------------------- fixed-FPS regression (the bug)
def test_fixed_fps_second_positive_counts_as_suppressed(tmp_path):
    """Positives 7 frames apart: expiry + cooldown, counter must be 1, not 0."""
    frame_dir = tmp_path / "frames"
    frame_dir.mkdir()
    for i, present in enumerate([True] + [False] * 6 + [True]):
        _write(frame_dir, f"frame_{i:03d}.png", present=present)
    template_path = _make_template(tmp_path)
    result = replay.run_replay(
        str(frame_dir), str(template_path),
        fps=5.0, threshold=0.6, confidence_min=0.5,
    )
    summary = result["summary"]
    assert summary["template_matches"] == 2
    assert summary["events_emitted"] == 1
    assert summary["events_expired"] == 1
    assert summary["suppressed_duplicates"] == 1
    assert summary["timing"] == "fixed-fps"


# --------------------------------------------------- filename timing mode
def test_filename_timing_preserves_real_interval(tmp_path):
    frame_dir, template_path = _owner_layout(tmp_path)
    result = replay.run_replay(
        str(frame_dir), str(template_path),
        threshold=0.85, confidence_min=0.80, timing="filename",
    )
    frames = result["frames"]
    assert frames[0]["file"] == FIRST_POSITIVE
    assert frames[-1]["file"] == SECOND_POSITIVE
    # True interval between the two captures, not the 1.4 s fixed-FPS gap.
    assert frames[-1]["timestamp"] == pytest.approx(11.111, abs=0.001)
    summary = result["summary"]
    assert summary["timing"] == "filename"
    assert summary["start_timestamp"] == "2026-12-23T16:10:20.926000"
    assert summary["end_timestamp"] == "2026-12-23T16:10:32.037000"
    # Still inside the 30 s dedup window: the re-seen prompt is suppressed.
    assert summary["events_emitted"] == 1
    assert summary["suppressed_duplicates"] == 1


def test_filename_timing_new_prompt_after_short_cooldown_emits(tmp_path):
    """With a dedup window shorter than the post-expiry gap, the second emits.

    The first event expires at the 3rd absent frame (elapsed 2.074 s), so
    a 5 s dedup window ends at 7.074 s — the second capture at 11.111 s
    is a genuinely new prompt and must emit. Fixed-FPS replay compresses
    the gap to 1.4 s and would suppress it under any window.
    """
    frame_dir, template_path = _owner_layout(tmp_path)
    result = replay.run_replay(
        str(frame_dir), str(template_path),
        threshold=0.85, confidence_min=0.80, timing="filename",
        dedup_window_seconds=5.0,
    )
    summary = result["summary"]
    assert summary["events_emitted"] == 2
    assert summary["suppressed_duplicates"] == 0


def test_filename_timing_rejects_unparseable_names(tmp_path):
    frame_dir, template_path = _owner_layout(tmp_path)
    _write(frame_dir, "not-a-timestamp.png", present=False)
    with pytest.raises(ValueError, match="cannot parse timestamp"):
        replay.run_replay(str(frame_dir), str(template_path), timing="filename")


def test_cli_filename_timing_end_to_end(tmp_path, capsys):
    frame_dir, template_path = _owner_layout(tmp_path)
    out_path = tmp_path / "replay.json"
    assert replay.main(
        [
            "--dir", str(frame_dir),
            "--template", str(template_path),
            "--timing", "filename",
            "--threshold", "0.85",
            "--confidence-min", "0.80",
            "--output", str(out_path),
        ]
    ) == 0
    summary = json.loads(out_path.read_text(encoding="utf-8"))["summary"]
    assert summary["timing"] == "filename"
    assert summary["events_emitted"] == 1
    assert summary["suppressed_duplicates"] == 1
    assert "t=11.111s" in capsys.readouterr().out


def test_cli_unknown_timing_mode_rejected(tmp_path):
    with pytest.raises(SystemExit):
        replay.main(["--dir", str(tmp_path), "--template", "x.png", "--timing", "bogus"])
