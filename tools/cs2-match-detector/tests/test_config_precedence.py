"""Regression tests for CLI / environment / default precedence (P0-B / D2).

``--ocr-keyword``, ``--ocr-lang`` and ``--log-dir`` used to carry hard-coded
argparse defaults (``"Match Found"``, ``"eng"``, ``None``) that were injected
into ``DetectorConfig`` unconditionally, so an *omitted* flag silently
overrode ``CS2_DETECT_OCR_KEYWORD``, ``CS2_DETECT_OCR_LANG`` and
``CS2_DETECT_LOG_DIR``.

Required precedence, exercised here end to end through ``main()``:

    explicit CLI argument  >  environment variable  >  application default

``MatchDetector`` is replaced with a config-capturing stub: no display,
no tesseract and no template are needed.
"""

from __future__ import annotations

import pytest

from detector import detector_loop
from detector.detector_loop import build_arg_parser


class _ConfigCapture:
    """Stand-in for MatchDetector that records the resolved config."""

    last_config = None

    def __init__(self, config):
        type(self).last_config = config
        self.config = config

    def set_event_callback(self, cb):  # noqa: D401 - stub
        pass

    def set_expire_callback(self, cb):  # noqa: D401 - stub
        pass

    def list_monitors(self):
        return []

    def run_frames(self, num_frames, fps=None):
        return []

    def run_forever(self, fps=None, max_frames=None):
        return 0

    def close(self):
        pass


@pytest.fixture
def run_main(monkeypatch):
    """Run ``main()`` with capture/loop stubbed; return the resolved config."""

    monkeypatch.setattr(detector_loop, "MatchDetector", _ConfigCapture)
    _ConfigCapture.last_config = None

    def _run(*argv: str):
        code = detector_loop.main(list(argv))
        return code, _ConfigCapture.last_config

    return _run


# --------------------------------------------------------------- parser shape
def test_ocr_flags_have_no_hardcoded_defaults():
    """An omitted flag must be indistinguishable from "not supplied"."""
    args = build_arg_parser().parse_args([])

    assert args.ocr_keyword is None
    assert args.ocr_lang is None
    assert args.log_dir is None


# ------------------------------------------------------------- ocr keyword/lang
def test_omitted_ocr_flags_keep_environment_values(run_main, monkeypatch):
    monkeypatch.setenv("CS2_DETECT_OCR_KEYWORD", "Match Ready")
    monkeypatch.setenv("CS2_DETECT_OCR_LANG", "deu")

    code, config = run_main("--frames", "1")

    assert code == 0
    assert config.ocr_keyword == "Match Ready"
    assert config.ocr_lang == "deu"


def test_explicit_cli_ocr_flags_override_environment(run_main, monkeypatch):
    monkeypatch.setenv("CS2_DETECT_OCR_KEYWORD", "Match Ready")
    monkeypatch.setenv("CS2_DETECT_OCR_LANG", "deu")

    code, config = run_main(
        "--frames", "1", "--ocr-keyword", "Accept", "--ocr-lang", "fra"
    )

    assert code == 0
    assert config.ocr_keyword == "Accept"
    assert config.ocr_lang == "fra"


def test_application_defaults_apply_without_cli_or_environment(run_main, monkeypatch):
    monkeypatch.delenv("CS2_DETECT_OCR_KEYWORD", raising=False)
    monkeypatch.delenv("CS2_DETECT_OCR_LANG", raising=False)

    code, config = run_main("--frames", "1")

    assert code == 0
    assert config.ocr_keyword == "Match Found"
    assert config.ocr_lang == "eng"


def test_only_the_supplied_ocr_flag_overrides_its_environment_value(
    run_main, monkeypatch
):
    """Mixed case: one flag given, the other must still follow the environment."""
    monkeypatch.setenv("CS2_DETECT_OCR_KEYWORD", "Match Ready")
    monkeypatch.setenv("CS2_DETECT_OCR_LANG", "deu")

    code, config = run_main("--frames", "1", "--ocr-keyword", "Accept")

    assert code == 0
    assert config.ocr_keyword == "Accept"
    assert config.ocr_lang == "deu"


def test_empty_cli_ocr_keyword_is_rejected_not_silently_ignored(run_main, monkeypatch):
    monkeypatch.setenv("CS2_DETECT_OCR_KEYWORD", "Match Ready")

    code, config = run_main("--frames", "1", "--ocr-keyword", "   ")

    assert code == 2
    assert config is None  # MatchDetector was never constructed


# ---------------------------------------------------------------- log directory
def test_omitted_log_dir_keeps_environment_value(run_main, monkeypatch, tmp_path):
    env_dir = tmp_path / "env-logs"
    monkeypatch.setenv("CS2_DETECT_LOG_DIR", str(env_dir))

    code, config = run_main("--frames", "1")

    assert code == 0
    assert config.event_log_dir == str(env_dir)


def test_explicit_log_dir_overrides_environment(run_main, monkeypatch, tmp_path):
    env_dir = tmp_path / "env-logs"
    cli_dir = tmp_path / "cli-logs"
    monkeypatch.setenv("CS2_DETECT_LOG_DIR", str(env_dir))

    code, config = run_main("--frames", "1", "--log-dir", str(cli_dir))

    assert code == 0
    assert config.event_log_dir == str(cli_dir)


def test_log_dir_is_none_without_cli_or_environment(run_main, monkeypatch):
    monkeypatch.delenv("CS2_DETECT_LOG_DIR", raising=False)

    code, config = run_main("--frames", "1")

    assert code == 0
    assert config.event_log_dir is None


# ---------------------------------------------------------- other flags intact
def test_existing_flag_precedence_is_unchanged(run_main, monkeypatch):
    """The pre-existing flags must keep the same CLI > env > default rule."""
    monkeypatch.setenv("CS2_DETECT_FPS", "3.0")
    monkeypatch.setenv("CS2_DETECT_THRESHOLD", "0.70")

    code, config = run_main("--frames", "1", "--threshold", "0.91")

    assert code == 0
    assert config.fps == pytest.approx(3.0)  # from environment
    assert config.match_threshold == pytest.approx(0.91)  # from CLI
    assert config.dedup_window_seconds == pytest.approx(30.0)  # default unchanged
    assert config.disappearance_frames == 3  # default unchanged
