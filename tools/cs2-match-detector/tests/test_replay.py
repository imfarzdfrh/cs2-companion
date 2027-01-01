"""Offline replay tests: ordering, event lifecycle, labels, summaries.

Replay uses the production matching/event pipeline over synthetic PNGs
written to ``tmp_path`` — no capture, no network, no input. These tests
prove replay mechanics only, not live-game behaviour.
"""

from __future__ import annotations

import json

import cv2

import replay
from tests.test_util import make_banner_frame, make_template_from_frame

BANNER_RECT = (760, 500, 1160, 600)


def _write_frames(tmp_path):
    """Write frames in shuffled creation order; names define chronology."""
    frame_dir = tmp_path / "frames"
    frame_dir.mkdir()
    # Deliberately create out of order: replay must sort by file name.
    cv2.imwrite(str(frame_dir / "003_prompt.png"), make_banner_frame(present=True))
    cv2.imwrite(str(frame_dir / "001_desktop.png"), make_banner_frame(present=False))
    cv2.imwrite(str(frame_dir / "002_prompt.png"), make_banner_frame(present=True))
    template_path = tmp_path / "template.png"
    assert cv2.imwrite(
        str(template_path),
        make_template_from_frame(make_banner_frame(present=True), BANNER_RECT),
    )
    return frame_dir, template_path


def _run(tmp_path, frame_dir, template_path, extra=None, **kwargs):
    argv = [
        "--dir", str(frame_dir),
        "--template", str(template_path),
        "--fps", "5",
        "--threshold", "0.6",
        "--confidence-min", "0.5",
        "--disappear-frames", "2",
    ] + (extra or [])
    return replay.main(argv)


def test_replay_orders_frames_by_name_and_detects_one_event(tmp_path, capsys):
    frame_dir, template_path = _write_frames(tmp_path)
    out_path = tmp_path / "replay.json"
    assert _run(tmp_path, frame_dir, template_path, ["--output", str(out_path)]) == 0
    result = json.loads(out_path.read_text(encoding="utf-8"))
    # Chronological order comes from names, not creation order.
    assert [f["file"] for f in result["frames"]] == [
        "001_desktop.png",
        "002_prompt.png",
        "003_prompt.png",
    ]
    assert [f["timestamp"] for f in result["frames"]] == [0.0, 0.2, 0.4]
    summary = result["summary"]
    assert summary["frames"] == 3
    assert summary["template_matches"] == 2
    assert summary["events_emitted"] == 1
    assert summary["events_expired"] == 1  # flushed at end of replay
    assert summary["template_size"] == [400, 100]  # JSON round-trip: tuple -> list
    out = capsys.readouterr().out
    assert "OFFLINE REPLAY" in out
    assert "not live-game validation" in out
    assert "SUMMARY" in out


def test_replay_ground_truth_labels(tmp_path):
    frame_dir, template_path = _write_frames(tmp_path)
    labels_path = tmp_path / "labels.json"
    labels_path.write_text(
        json.dumps(
            {
                "001_desktop.png": False,
                "002_prompt.png": True,
                "003_prompt.png": True,
            }
        ),
        encoding="utf-8",
    )
    out_path = tmp_path / "replay.json"
    assert _run(
        tmp_path, frame_dir, template_path,
        ["--labels", str(labels_path), "--output", str(out_path)],
    ) == 0
    summary = json.loads(out_path.read_text(encoding="utf-8"))["summary"]
    assert summary["labels_provided"] is True
    assert summary["true_positives"] == 2
    assert summary["false_positives"] == 0
    assert summary["true_negatives"] == 1
    assert summary["false_negatives"] == 0


def test_replay_missing_directory_returns_2(tmp_path):
    assert replay.main(
        ["--dir", str(tmp_path / "nope"), "--template", "x.png"]
    ) == 2


def test_replay_empty_directory_returns_2(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert replay.main(["--dir", str(empty), "--template", "x.png"]) == 2


def test_replay_rejects_invalid_labels_file(tmp_path):
    frame_dir, template_path = _write_frames(tmp_path)
    bad_labels = tmp_path / "labels.json"
    bad_labels.write_text("[1, 2, 3]", encoding="utf-8")
    assert _run(tmp_path, frame_dir, template_path, ["--labels", str(bad_labels)]) == 2


def test_collect_frames_mtime_order(tmp_path):
    frame_dir = tmp_path / "frames"
    frame_dir.mkdir()
    for name in ("b.png", "a.png", "c.png"):
        cv2.imwrite(str(frame_dir / name), make_banner_frame(present=False))
    import os

    os.utime(frame_dir / "b.png", (1000, 1000))
    os.utime(frame_dir / "a.png", (2000, 2000))
    os.utime(frame_dir / "c.png", (500, 500))
    assert replay.collect_frames(str(frame_dir), order="mtime") == [
        "c.png",
        "b.png",
        "a.png",
    ]
    assert replay.collect_frames(str(frame_dir), order="name") == [
        "a.png",
        "b.png",
        "c.png",
    ]
    # Non-image files are ignored.
    (frame_dir / "notes.txt").write_text("hi", encoding="utf-8")
    assert "notes.txt" not in replay.collect_frames(str(frame_dir))
