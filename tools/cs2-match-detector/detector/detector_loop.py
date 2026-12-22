"""Main detector loop: capture -> match -> event processing.

Runs a bounded number of frames or indefinitely. Designed to be run as a
standalone script on the user's gaming PC. Detection only — no synthetic
input, no memory access.
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from typing import Callable, Optional

import numpy as np

from .capture import CaptureFrame, create_capture
from .config import DetectorConfig
from .events import EventProcessor, MatchEvent
from .matching import MatchResult, OCRMatcher, TemplateMatcher, combine_confidence


class MatchDetector:
    """Orchestrates capture, matching, and event processing."""

    def __init__(self, config: Optional[DetectorConfig] = None):
        self.config = config or DetectorConfig()
        self._capture = create_capture(
            backend="auto",
            monitor=self.config.monitor,
            region=self.config.capture_region,
        )
        self._matcher = TemplateMatcher(
            template_path=self.config.template_path,
            threshold=self.config.match_threshold,
            scale=self.config.match_scale,
        )
        self._ocr = OCRMatcher(keyword=self.config.ocr_keyword, lang=self.config.ocr_lang)
        self._processor = EventProcessor(
            dedup_window_seconds=self.config.dedup_window_seconds,
            disappearance_frames=self.config.disappearance_frames,
            max_event_age_seconds=self.config.max_event_age_seconds,
            event_log_dir=self.config.event_log_dir,
        )
        self._running = False
        self._frame_count = 0
        self._started_at = 0.0
        self._on_event: Optional[Callable[[MatchEvent], None]] = None
        self._on_expire: Optional[Callable[[MatchEvent], None]] = None

    # ------------------------------------------------------------------ setup
    def set_event_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_event = cb

    def set_expire_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_expire = cb

    def list_monitors(self) -> list[dict]:
        return self._capture.list_monitors()

    # ------------------------------------------------------------------ core
    def _process_frame(self, frame: CaptureFrame) -> Optional[MatchEvent]:
        gray = frame.grayscale()
        detected, template_conf, location = self._matcher.detect(gray)
        ocr_conf = self._ocr.detect(frame.image)
        confidence = combine_confidence(template_conf, ocr_conf)

        # Only consider a detection if it clears the minimum confidence.
        if detected and confidence < self.config.confidence_min:
            detected = False

        now = time.monotonic()
        event = self._processor.process(
            detected=detected,
            confidence=confidence,
            template_confidence=template_conf,
            ocr_confidence=ocr_conf,
            location=location,
            frame_size=frame.size,
            now=now,
        )

        # Fire callbacks on transitions.
        if event is not None and event.status == "active":
            prev = self._processor.get_active()
            # Simple heuristic: fire on new event id.
            if self._on_event and (prev is None or prev.event_id != event.event_id):
                self._on_event(event)
        if event is None and self._on_expire:
            # We can't easily know the previous event here; caller polls get_active.
            pass

        self._frame_count += 1
        return event

    def run_once(self) -> Optional[MatchEvent]:
        """Capture and process a single frame. Returns active event or None."""
        frame = self._capture.capture(region=self.config.capture_region)
        return self._process_frame(frame)

    def run_forever(self, fps: Optional[float] = None) -> None:
        """Run the detection loop until interrupted (Ctrl+C)."""
        fps = fps or self.config.fps
        period = 1.0 / fps
        self._running = True
        self._started_at = time.monotonic()

        def _handle_signal(signum, frame):
            self._running = False

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        try:
            while self._running:
                loop_start = time.monotonic()
                self.run_once()
                elapsed = time.monotonic() - loop_start
                sleep_for = max(0.0, period - elapsed)
                if sleep_for > 0:
                    time.sleep(sleep_for)
        finally:
            self._running = False
            self._capture.close()

    def run_frames(self, num_frames: int, fps: Optional[float] = None) -> list[Optional[MatchEvent]]:
        """Process ``num_frames`` frames and return the active event after each."""
        fps = fps or self.config.fps
        period = 1.0 / fps
        results: list[Optional[MatchEvent]] = []
        for _ in range(num_frames):
            results.append(self.run_once())
            time.sleep(period)
        return results

    def status(self) -> dict:
        proc = self._processor.status_summary()
        return {
            "running": self._running,
            "frames_processed": self._frame_count,
            "uptime_seconds": time.monotonic() - self._started_at if self._started_at else 0.0,
            "template_loaded": self._matcher.has_template(),
            "ocr_available": self._ocr.is_available(),
            **proc,
        }


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="CS2 Match Found prompt detector (detection only)")
    p.add_argument("--fps", type=float, default=5.0, help="Capture frames per second")
    p.add_argument("--template", type=str, default=None, help="Path to Match Found reference template (grayscale PNG)")
    p.add_argument("--threshold", type=float, default=0.80, help="Template match threshold (0..1)")
    p.add_argument("--confidence-min", type=float, default=0.70, help="Minimum combined confidence to raise an event")
    p.add_argument("--dedup-window", type=float, default=30.0, help="Seconds before re-emitting same prompt")
    p.add_argument("--disappear-frames", type=int, default=3, help="Consecutive absent frames to invalidate")
    p.add_argument("--monitor", type=int, default=0, help="Monitor index (mss)")
    p.add_argument(
        "--region",
        type=str,
        default=None,
        help="Capture region as left,top,right,bottom (e.g. 0,0,1920,1080)",
    )
    p.add_argument("--log-dir", type=str, default=None, help="Directory to write event JSON lines")
    p.add_argument("--ocr-keyword", type=str, default="Match Found", help="OCR keyword to confirm")
    p.add_argument("--ocr-lang", type=str, default="eng", help="OCR language")
    p.add_argument("--list-monitors", action="store_true", help="List available monitors and exit")
    p.add_argument("--frames", type=int, default=0, help="Run N frames then exit (0 = forever)")
    return p


def parse_region(value: Optional[str]) -> Optional[tuple[int, int, int, int]]:
    if not value:
        return None
    parts = [int(x) for x in value.split(",")]
    if len(parts) != 4:
        raise ValueError("--region must be left,top,right,bottom")
    return tuple(parts)  # type: ignore[return-value]


def main(argv: Optional[list[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    config = DetectorConfig(
        fps=args.fps,
        template_path=args.template,
        match_threshold=args.threshold,
        confidence_min=args.confidence_min,
        dedup_window_seconds=args.dedup_window,
        disappearance_frames=args.disappear_frames,
        monitor=args.monitor,
        capture_region=parse_region(args.region),
        ocr_keyword=args.ocr_keyword,
        ocr_lang=args.ocr_lang,
        event_log_dir=args.log_dir,
    )

    detector = MatchDetector(config)

    if args.list_monitors:
        for m in detector.list_monitors():
            print(m)
        return 0

    def on_event(event: MatchEvent) -> None:
        print(
            f"[EVENT] match_found id={event.event_id} "
            f"conf={event.confidence:.2f} tmpl={event.template_confidence:.2f} "
            f"ocr={event.ocr_confidence} loc={event.location} "
            f"at={event.started_at:.3f}"
        )

    def on_expire(event: MatchEvent) -> None:
        print(f"[EXPIRE] match_found id={event.event_id} at={event.expired_at:.3f}")

    detector.set_event_callback(on_event)
    detector.set_expire_callback(on_expire)

    if args.frames > 0:
        detector.run_frames(args.frames, fps=args.fps)
    else:
        detector.run_forever(fps=args.fps)
    return 0


if __name__ == "__main__":
    sys.exit(main())
