"""Main detector loop: capture -> match -> event processing.

Runs a bounded number of frames or indefinitely. Designed to be run as a
standalone script on the user's gaming PC. Detection only — no synthetic
input, no memory access.
"""

from __future__ import annotations

import argparse
import signal
from dataclasses import asdict
import sys
import threading
import time
from typing import Callable, Optional


from .capture import CaptureFrame, create_capture
from .config import DetectorConfig
from .events import EventProcessor, MatchEvent
from .matching import OCRMatcher, TemplateMatcher, combine_confidence
from .monitor import ResourceMonitor, format_sample

# Consecutive capture failures tolerated before run_forever gives up.
# A single transient failure (display lock, compositor hiccup) must not
# kill the loop; a persistently broken capture backend must not spin
# forever either.
MAX_CONSECUTIVE_CAPTURE_FAILURES = 10


class MatchDetector:
    """Orchestrates capture, matching, and event processing."""

    def __init__(self, config: Optional[DetectorConfig] = None):
        self.config = config or DetectorConfig()
        self._capture = create_capture(
            backend=self.config.capture_backend,
            monitor=self.config.monitor,
            region=self.config.capture_region,
            fps=self.config.fps,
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
        self._resource_monitor = ResourceMonitor()
        self._last_resource_sample = None
        # Last active event identity seen by _process_frame, used to fire
        # callbacks on *transitions* only. Comparing the event returned by
        # process() with get_active() can never fire (they are the same
        # object), which previously silenced [EVENT]/[EXPIRE] output.
        self._last_active_id: Optional[str] = None
        self._last_active_event: Optional[MatchEvent] = None
        self._closed = False

    # ------------------------------------------------------------------ setup
    def set_event_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_event = cb

    def set_expire_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_expire = cb

    def list_monitors(self) -> list[dict]:
        return self._capture.list_monitors()

    def close(self) -> None:
        """Release capture resources and invalidate any active event. Idempotent."""
        if self._closed:
            return
        self._closed = True
        self._running = False
        previous = self._last_active_event
        try:
            self._processor.invalidate_all(time.monotonic())
        except Exception:
            pass
        self._last_active_id = None
        self._last_active_event = None
        if previous is not None and self._on_expire:
            self._on_expire(previous)
        try:
            self._capture.close()
        except Exception:
            pass

    def stop(self) -> None:
        """Ask a running run_forever loop to exit after its current frame."""
        self._running = False

    # ------------------------------------------------------------------ core
    def _process_frame(self, frame: CaptureFrame) -> Optional[MatchEvent]:
        gray = frame.grayscale()
        detected, template_conf, location = self._matcher.detect(gray)
        # OCR is a confirmation signal only: running tesseract over every
        # frame (including frames with no template hit) dominates CPU.
        # Only spend it when the template actually fired.
        ocr_conf = self._ocr.detect(frame.image) if detected else None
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

        # Fire callbacks on transitions only, tracked across calls.
        previous = self._last_active_event
        if event is not None and event.status == "active":
            if previous is not None and previous.event_id != event.event_id and self._on_expire:
                self._on_expire(previous)
            if self._on_event and self._last_active_id != event.event_id:
                self._on_event(event)
            self._last_active_id = event.event_id
            self._last_active_event = event
        elif previous is not None:
            if self._on_expire:
                self._on_expire(previous)
            self._last_active_id = None
            self._last_active_event = None

        self._frame_count += 1
        interval = self.config.resource_report_interval_frames
        if interval and interval > 0 and self._frame_count % interval == 0:
            self._last_resource_sample = self._resource_monitor.sample()
        return event

    def run_once(self) -> Optional[MatchEvent]:
        """Capture and process a single frame. Returns active event or None."""
        frame = self._capture.capture(region=self.config.capture_region)
        return self._process_frame(frame)

    def run_forever(
        self, fps: Optional[float] = None, max_frames: Optional[int] = None
    ) -> int:
        """Run the detection loop until interrupted (Ctrl+C) or stopped.

        Transient capture failures are logged to stderr and retried; the
        loop gives up after ``MAX_CONSECUTIVE_CAPTURE_FAILURES`` failures
        in a row. Returns the number of successfully processed frames.
        """
        fps = fps or self.config.fps
        period = 1.0 / fps
        self._running = True
        self._started_at = time.monotonic()
        processed = 0
        consecutive_failures = 0
        installed_handlers: dict[int, object] = {}

        def _handle_signal(signum, frame):
            self._running = False

        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    installed_handlers[sig] = signal.signal(sig, _handle_signal)
                except (ValueError, OSError):
                    installed_handlers.pop(sig, None)

        try:
            while self._running and (max_frames is None or processed < max_frames):
                loop_start = time.monotonic()
                try:
                    self.run_once()
                except Exception as exc:  # noqa: BLE001 - capture backends raise broadly
                    consecutive_failures += 1
                    print(
                        f"[detector] capture failure "
                        f"{consecutive_failures}/{MAX_CONSECUTIVE_CAPTURE_FAILURES}: {exc!r}",
                        file=sys.stderr,
                    )
                    if consecutive_failures >= MAX_CONSECUTIVE_CAPTURE_FAILURES:
                        print(
                            "[detector] giving up after consecutive capture failures",
                            file=sys.stderr,
                        )
                        break
                else:
                    consecutive_failures = 0
                    processed += 1
                    if (
                        self.config.resource_report_interval_frames
                        and self._last_resource_sample is not None
                        and self._frame_count % self.config.resource_report_interval_frames == 0
                    ):
                        print(
                            f"[detector] resource {format_sample(self._last_resource_sample)}",
                            file=sys.stderr,
                        )
                elapsed = time.monotonic() - loop_start
                sleep_for = max(0.0, period - elapsed)
                if sleep_for > 0:
                    time.sleep(sleep_for)
        finally:
            self._running = False
            for sig, handler in installed_handlers.items():
                try:
                    signal.signal(sig, handler)  # type: ignore[arg-type]
                except (ValueError, OSError):
                    pass
            self.close()
        return processed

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
            "resource": (
                asdict(self._last_resource_sample)
                if self._last_resource_sample is not None
                else None
            ),
            **proc,
        }


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="CS2 Match Found prompt detector (detection only)")
    # Defaults are None so environment variables (CS2_DETECT_*) and
    # DetectorConfig defaults apply when a flag is not given. Hard-coded
    # defaults here would silently override the environment.
    p.add_argument("--fps", type=float, default=None, help="Capture frames per second")
    p.add_argument("--template", type=str, default=None, help="Path to Match Found reference template (grayscale PNG)")
    p.add_argument("--threshold", type=float, default=None, help="Template match threshold (0..1)")
    p.add_argument("--confidence-min", type=float, default=None, help="Minimum combined confidence to raise an event")
    p.add_argument("--dedup-window", type=float, default=None, help="Seconds before re-emitting same prompt")
    p.add_argument("--disappear-frames", type=int, default=None, help="Consecutive absent frames to invalidate")
    p.add_argument("--max-age", type=float, default=None, help="Maximum event age in seconds before expiry")
    p.add_argument("--scale", type=float, default=None, help="Template resize scale (1.0 = native)")
    p.add_argument("--backend", type=str, default=None, help="Capture backend: auto | mss | stub | x11 | wayland")
    p.add_argument("--resource-interval", type=int, default=None, help="Report resource sample every N frames (0 = off)")
    p.add_argument("--monitor", type=int, default=None, help="Monitor index (mss)")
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
    try:
        parts = [int(x) for x in value.split(",")]
    except ValueError:
        raise ValueError("--region must be left,top,right,bottom (integers)") from None
    if len(parts) != 4:
        raise ValueError("--region must be left,top,right,bottom")
    left, top, right, bottom = parts
    if left < 0 or top < 0 or right <= left or bottom <= top:
        raise ValueError(
            "--region must satisfy 0 <= left < right and 0 <= top < bottom"
        )
    return (left, top, right, bottom)


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        region = parse_region(args.region)
    except ValueError as exc:
        parser.error(str(exc))

    # Start from environment-aware defaults, then apply explicit CLI flags.
    config = DetectorConfig()
    overrides: dict[str, object] = {}
    if args.fps is not None:
        overrides["fps"] = args.fps
    if args.template is not None:
        overrides["template_path"] = args.template
    if args.threshold is not None:
        overrides["match_threshold"] = args.threshold
    if args.confidence_min is not None:
        overrides["confidence_min"] = args.confidence_min
    if args.dedup_window is not None:
        overrides["dedup_window_seconds"] = args.dedup_window
    if args.disappear_frames is not None:
        overrides["disappearance_frames"] = args.disappear_frames
    if args.max_age is not None:
        overrides["max_event_age_seconds"] = args.max_age
    if args.scale is not None:
        overrides["match_scale"] = args.scale
    if args.backend is not None:
        overrides["capture_backend"] = args.backend
    if args.resource_interval is not None:
        overrides["resource_report_interval_frames"] = args.resource_interval
    if args.monitor is not None:
        overrides["monitor"] = args.monitor
    overrides["capture_region"] = region
    overrides["ocr_keyword"] = args.ocr_keyword
    overrides["ocr_lang"] = args.ocr_lang
    overrides["event_log_dir"] = args.log_dir
    try:
        config = DetectorConfig(**{**config.__dict__, **overrides})
    except ValueError as exc:
        print(f"[detector] invalid configuration: {exc}", file=sys.stderr)
        return 2

    try:
        detector = MatchDetector(config)
    except (FileNotFoundError, ValueError, NotImplementedError, RuntimeError) as exc:
        print(f"[detector] cannot start: {exc}", file=sys.stderr)
        return 2

    try:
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
            stamp = f" at={event.expired_at:.3f}" if event.expired_at is not None else ""
            print(f"[EXPIRE] match_found id={event.event_id}{stamp}")

        detector.set_event_callback(on_event)
        detector.set_expire_callback(on_expire)

        if args.frames > 0:
            detector.run_frames(args.frames, fps=args.fps)
        else:
            detector.run_forever(fps=args.fps)
        return 0
    finally:
        detector.close()


if __name__ == "__main__":
    sys.exit(main())
