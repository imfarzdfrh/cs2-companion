"""Tests for the standalone capture diagnostic (capture_screen.py).

Uses a fake capture backend so no display or portal is required. The
real GNOME/Wayland behaviour of the diagnostic is verified manually by
the owner (see docs/manual_verification.md).
"""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

import capture_screen
from detector.capture import CaptureFrame


class _FakeCapture:
    def __init__(self, image):
        self._image = image
        self.closed = False

    def capture(self, region=None):
        return CaptureFrame(
            image=self._image, monitor=0, captured_at=0.0,
            size=(self._image.shape[1], self._image.shape[0]),
        )

    def list_monitors(self):
        return [{"width": self._image.shape[1], "height": self._image.shape[0], "mon": 0}]

    def close(self):
        self.closed = True


def _install_fake(monkeypatch, image):
    fake = _FakeCapture(image)
    monkeypatch.setattr(capture_screen, "create_capture", lambda **kw: fake)
    return fake


def test_frame_stats_and_black_detection():
    bright = np.full((100, 100, 3), 128, dtype=np.uint8)
    stats = capture_screen.frame_stats(bright)
    assert stats["mean"] == pytest.approx(128.0)
    assert stats["max"] == 128
    assert capture_screen.frame_stats(np.zeros((10, 10, 3), dtype=np.uint8))["mean"] == 0.0


def test_diagnostic_saves_png_only_when_output_given(tmp_path, monkeypatch, capsys):
    image = np.full((60, 80, 3), 200, dtype=np.uint8)
    fake = _install_fake(monkeypatch, image)
    out = tmp_path / "shot.png"
    assert capture_screen.main(["--backend", "wayland", "--output", str(out)]) == 0
    assert fake.closed
    assert out.exists()
    assert Image.open(out).size == (80, 60)
    assert "black=False" in capsys.readouterr().out


def test_diagnostic_without_output_writes_no_file(tmp_path, monkeypatch):
    image = np.full((20, 20, 3), 90, dtype=np.uint8)
    _install_fake(monkeypatch, image)
    assert capture_screen.main(["--backend", "wayland"]) == 0
    assert not list(tmp_path.iterdir())


def test_diagnostic_black_frame_returns_3(tmp_path, monkeypatch):
    image = np.zeros((40, 40, 3), dtype=np.uint8)
    _install_fake(monkeypatch, image)
    out = tmp_path / "black.png"
    assert capture_screen.main(["--backend", "wayland", "--output", str(out)]) == 3
    # The black frame is still saved so the user can inspect it.
    assert out.exists()


def test_diagnostic_setup_failure_returns_2(monkeypatch):
    def _boom(**kw):
        raise RuntimeError("portal denied")

    monkeypatch.setattr(capture_screen, "create_capture", _boom)
    assert capture_screen.main(["--backend", "wayland"]) == 2


def test_diagnostic_help_exits_zero():
    with pytest.raises(SystemExit) as excinfo:
        capture_screen.main(["--help"])
    assert excinfo.value.code == 0
