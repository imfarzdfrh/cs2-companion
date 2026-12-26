"""Main detector loop: capture -> match -> event processing.

Runs a bounded number of frames or indefinitely. Designed to be run as a
standalone script on the user's gaming PC. Detection only — no synthetic
input, no memory access.

Every run produces a session summary (printed on graceful shutdown and,
when a log directory is configured, persisted as JSON) even when zero
events were detected. See ``MatchDetector._build_summary``.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
import sys
import threading
import time
import uuid
from typing import Callable, Optional


from .capture import CaptureFrame, create_capture
from .config import DetectorConfig
from .events import EventProcessor, MatchEvent
from .matching import OCRMatcher, TemplateMatcher, combine_confidence
from .monitor import ResourceMonitor, ResourceSample, format_sample

# Consecutive capture failures tolerated before run_forever gives up.
# A single transient failure (display lock, compositor hiccup) must not
# kill the loop; a persistently broken capture backend must not spin
# forever either.
MAX_CONSECUTIVE_CAPTURE_FAILURES = 10

# Rotate session.log when it grows past this size so append-only logging
# across runs stays bounded.
SESSION_LOG_MAX_BYTES = 5 * 1024 * 1024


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

        # --- session observability ---
        self._session_id = uuid.uuid4().hex
        self._session_started_at = time.monotonic()
        self._session_started_wall = datetime.now(timezone.utc).isoformat()
        self._session_active = False  # set on the first capture attempt
        self._summary_emitted = False
        self._shutdown_reason = "closed"
        self._frames_captured = 0
        self._template_matches = 0
        self._capture_errors = 0
        self._processing_errors = 0
        self._resource_samples: deque[ResourceSample] = deque(maxlen=1000)
        self._log_available = False
        self._log_warning_reported = False
        if self.config.event_log_dir:
            self._prepare_log_dir()

    # ------------------------------------------------------------------ setup
    def set_event_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_event = cb

    def set_expire_callback(self, cb: Callable[[MatchEvent], None]) -> None:
        self._on_expire = cb

    def list_monitors(self) -> list[dict]:
        return self._capture.list_monitors()

    def close(self) -> None:
        """Release capture resources and invalidate any active event. Idempotent.

        Emits the session summary exactly once, when the session actually
        ran (``--list-monitors`` and other no-capture uses stay quiet).
        """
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
        if self._session_active and not self._summary_emitted:
            self._summary_emitted = True
            try:
                self._resource_samples.append(self._resource_monitor.sample())
            except Exception:  # pragma: no cover - summary must not crash shutdown
                pass
            self._emit_summary()

    def stop(self) -> None:
        """Ask a running run_forever loop to exit after its current frame."""
        self._running = False
        if self._shutdown_reason == "closed":
            self._shutdown_reason = "stopped"

    # ------------------------------------------------------------------ core
    def _capture_once(self) -> CaptureFrame:
        """Capture one frame; counts successes and marks the session active."""
        self._session_active = True
        frame = self._capture.capture(region=self.config.capture_region)
        self._frames_captured += 1
        return frame

    def _process_frame(self, frame: CaptureFrame) -> Optional[MatchEvent]:
        gray = frame.grayscale()
        detected, template_conf, location = self._matcher.detect(gray)
        if detected:
            self._template_matches += 1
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
                self._append_session_log(f"EXPIRE {previous.event_id}")
            if self._on_event and self._last_active_id != event.event_id:
                self._on_event(event)
                self._append_session_log(
                    f"EVENT {event.event_id} conf={event.confidence:.2f} "
                    f"tmpl={event.template_confidence:.2f} ocr={event.ocr_confidence}"
                )
            self._last_active_id = event.event_id
            self._last_active_event = event
        elif previous is not None:
            if self._on_expire:
                self._on_expire(previous)
                self._append_session_log(f"EXPIRE {previous.event_id}")
            self._last_active_id = None
            self._last_active_event = None

        self._frame_count += 1
        interval = self.config.resource_report_interval_frames
        if interval and interval > 0 and self._frame_count % interval == 0:
            self._last_resource_sample = self._resource_monitor.sample()
            self._resource_samples.append(self._last_resource_sample)
        return event

    def run_once(self) -> Optional[MatchEvent]:
        """Capture and process a single frame. Returns active event or None."""
        return self._process_frame(self._capture_once())

    def run_forever(
        self, fps: Optional[float] = None, max_frames: Optional[int] = None
    ) -> int:
        """Run the detection loop until interrupted (Ctrl+C) or stopped.

        Transient capture/processing failures are logged to stderr and
        retried; the loop gives up after ``MAX_CONSECUTIVE_CAPTURE_FAILURES``
        failures in a row. Returns the number of successfully processed frames.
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
            if self._shutdown_reason == "closed":
                self._shutdown_reason = "signal"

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
                    frame = self._capture_once()
                except Exception as exc:  # noqa: BLE001 - capture backends raise broadly
                    self._capture_errors += 1
                    consecutive_failures += 1
                    print(
                        f"[detector] capture failure "
                        f"{consecutive_failures}/{MAX_CONSECUTIVE_CAPTURE_FAILURES}: {exc!r}",
                        file=sys.stderr,
                    )
                    self._append_session_log(
                        f"WARNING capture failure {consecutive_failures}/"
                        f"{MAX_CONSECUTIVE_CAPTURE_FAILURES}: {exc!r}"
                    )
                    if consecutive_failures >= MAX_CONSECUTIVE_CAPTURE_FAILURES:
                        print(
                            "[detector] giving up after consecutive capture failures",
                            file=sys.stderr,
                        )
                        self._shutdown_reason = "capture_failures"
                        break
                else:
                    try:
                        self._process_frame(frame)
                    except Exception as exc:  # noqa: BLE001 - processing may raise broadly
                        self._processing_errors += 1
                        consecutive_failures += 1
                        print(
                            f"[detector] processing failure "
                            f"{consecutive_failures}/{MAX_CONSECUTIVE_CAPTURE_FAILURES}: {exc!r}",
                            file=sys.stderr,
                        )
                        self._append_session_log(
                            f"ERROR processing failure {consecutive_failures}/"
                            f"{MAX_CONSECUTIVE_CAPTURE_FAILURES}: {exc!r}"
                        )
                        if consecutive_failures >= MAX_CONSECUTIVE_CAPTURE_FAILURES:
                            print(
                                "[detector] giving up after consecutive processing failures",
                                file=sys.stderr,
                            )
                            self._shutdown_reason = "processing_failures"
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
            if self._shutdown_reason == "closed":
                if max_frames is not None and processed >= max_frames:
                    self._shutdown_reason = "completed"
                else:
                    self._shutdown_reason = "stopped"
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
        if self._shutdown_reason == "closed":
            self._shutdown_reason = "completed"
        return results

    def status(self) -> dict:
        proc = self._processor.status_summary()
        return {
            "session_id": self._session_id,
            "shutdown_reason": self._shutdown_reason,
            "running": self._running,
            "frames_processed": self._frame_count,
            "uptime_seconds": time.monotonic() - self._started_at if self._started_at else 0.0,
            "template_loaded": self._matcher.has_template(),
            "template_size": self._matcher.template_size,
            "ocr_available": self._ocr.is_available(),
            "resource": (
                asdict(self._last_resource_sample)
                if self._last_resource_sample is not None
                else None
            ),
            **proc,
        }

    # ------------------------------------------------------------ session log
    def _prepare_log_dir(self) -> None:
        """Create the log directory eagerly and record session start.

        Previously the directory was only created lazily on the first event
        write, so a session with zero events left no files at all.
        """
        log_dir = self.config.event_log_dir
        if not log_dir:
            return
        try:
            os.makedirs(log_dir, exist_ok=True)
            session_log = os.path.join(log_dir, "session.log")
            try:
                if (
                    os.path.exists(session_log)
                    and os.path.getsize(session_log) > SESSION_LOG_MAX_BYTES
                ):
                    rotated = os.path.join(
                        log_dir, f"session.{int(time.time())}.log"
                    )
                    os.replace(session_log, rotated)
            except OSError:
                pass  # Rotation is best-effort; logging continues regardless.
            self._log_available = True
            self._append_session_log(
                f"SESSION START backend={self.config.capture_backend} "
                f"fps={self.config.fps} template={self.config.template_path} "
                f"template_size={self._matcher.template_size}"
            )
        except Exception as exc:  # noqa: BLE001 - logging must not break detection
            self._log_available = False
            print(
                f"[detector] WARNING: cannot create log directory "
                f"{log_dir!r} ({exc}); continuing without persistent logs.",
                file=sys.stderr,
            )

    def _append_session_log(self, message: str) -> None:
        """Append one timestamped line to session.log (open/write/close).

        Failures are reported once to stderr and never raise: logging
        must not break detection.
        """
        if not self._log_available or not self.config.event_log_dir:
            return
        try:
            stamp = datetime.now(timezone.utc).isoformat()
            path = os.path.join(self.config.event_log_dir, "session.log")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(
                    f"[{stamp}] [session {self._session_id[:8]}] {message}\n"
                )
                fh.flush()
        except Exception as exc:  # noqa: BLE001 - see docstring
            if not self._log_warning_reported:
                self._log_warning_reported = True
                print(
                    f"[detector] WARNING: session log write failed ({exc}); "
                    "continuing without persistent session log.",
                    file=sys.stderr,
                )
            self._log_available = False

    # --------------------------------------------------------- session summary
    def _config_summary(self) -> dict:
        # str() conversions keep the JSON summary serializable even when
        # callers pass pathlib.Path values for template_path / event_log_dir.
        return {
            "fps": self.config.fps,
            "capture_backend": self.config.capture_backend,
            "capture_region": self.config.capture_region,
            "monitor": self.config.monitor,
            "template_path": str(self.config.template_path)
            if self.config.template_path is not None
            else None,
            "match_threshold": self.config.match_threshold,
            "match_scale": self.config.match_scale,
            "ocr_lang": self.config.ocr_lang,
            "ocr_keyword": self.config.ocr_keyword,
            "confidence_min": self.config.confidence_min,
            "dedup_window_seconds": self.config.dedup_window_seconds,
            "disappearance_frames": self.config.disappearance_frames,
            "max_event_age_seconds": self.config.max_event_age_seconds,
            "resource_report_interval_frames": self.config.resource_report_interval_frames,
            "event_log_dir": str(self.config.event_log_dir)
            if self.config.event_log_dir is not None
            else None,
        }

    def _capture_diagnostics(self) -> Optional[dict]:
        """Capture-health counters (black frames), or None if unsupported.

        Read-only: a backend that cannot report diagnostics simply returns
        None, and a broken diagnostics implementation never disturbs the
        summary or the shutdown path.
        """
        try:
            getter = getattr(self._capture, "diagnostics", None)
            if getter is None:
                return None
            return getter()
        except Exception:  # noqa: BLE001 - diagnostics must never break shutdown
            return None

    def _build_summary(self) -> dict:
        ended = time.monotonic()
        elapsed = max(0.0, ended - self._session_started_at)
        history = self._processor.get_history()
        cpu_vals = [
            s.cpu_percent for s in self._resource_samples if s.cpu_percent is not None
        ]
        rss_vals = [s.rss_mb for s in self._resource_samples if s.rss_mb is not None]
        return {
            "session_id": self._session_id,
            "started_at": self._session_started_wall,
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(elapsed, 3),
            "shutdown_reason": self._shutdown_reason,
            "capture_backend": self.config.capture_backend,
            "capture_class": type(self._capture).__name__,
            "configured_fps": self.config.fps,
            "effective_fps": round(self._frame_count / elapsed, 3) if elapsed > 0 else 0.0,
            "frames_captured": self._frames_captured,
            "frames_processed": self._frame_count,
            "template_matches": self._template_matches,
            "events_emitted": len(history),
            "events_expired": sum(1 for e in history if e.status == "expired"),
            "suppressed_duplicates": self._processor.status_summary().get(
                "suppressed_detections", 0
            ),
            "capture_errors": self._capture_errors,
            "processing_errors": self._processing_errors,
            "capture_diagnostics": self._capture_diagnostics(),
            "resource": {
                "backend": self._resource_samples[0].backend
                if self._resource_samples
                else None,
                "samples": len(self._resource_samples),
                "avg_cpu_percent": round(sum(cpu_vals) / len(cpu_vals), 2)
                if cpu_vals
                else None,
                "peak_cpu_percent": round(max(cpu_vals), 2) if cpu_vals else None,
                "avg_rss_mb": round(sum(rss_vals) / len(rss_vals), 2)
                if rss_vals
                else None,
                "peak_rss_mb": round(max(rss_vals), 2) if rss_vals else None,
            },
            "config": self._config_summary(),
            "template_size": self._matcher.template_size,
        }

    def _emit_summary(self) -> None:
        """Print the session summary and persist it as JSON when configured."""
        summary = self._build_summary()
        resource = summary["resource"]
        capture_diagnostics = summary.get("capture_diagnostics") or {}
        black_frames = capture_diagnostics.get("black_frames", "n/a")
        black_incidents = capture_diagnostics.get("incidents", "n/a")

        def _num(value: Optional[float]) -> str:
            return f"{value:.2f}" if value is not None else "n/a"

        print(
            f"[SUMMARY] session={summary['session_id']} "
            f"backend={summary['capture_class']} "
            f"elapsed={summary['elapsed_seconds']:.3f}s "
            f"fps={summary['effective_fps']:.2f} "
            f"captured={summary['frames_captured']} "
            f"processed={summary['frames_processed']} "
            f"template_matches={summary['template_matches']} "
            f"events={summary['events_emitted']} "
            f"expired={summary['events_expired']} "
            f"suppressed={summary['suppressed_duplicates']} "
            f"capture_errors={summary['capture_errors']} "
            f"processing_errors={summary['processing_errors']} "
            f"avg_cpu={_num(resource['avg_cpu_percent'])} "
            f"peak_cpu={_num(resource['peak_cpu_percent'])} "
            f"avg_rss={_num(resource['avg_rss_mb'])}MB "
            f"peak_rss={_num(resource['peak_rss_mb'])}MB "
            f"black_frames={black_frames} "
            f"black_frame_incidents={black_incidents} "
            f"shutdown={summary['shutdown_reason']}"
        )
        if self.config.event_log_dir and self._log_available:
            try:
                path = os.path.join(
                    self.config.event_log_dir, f"session-{self._session_id}.json"
                )
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(summary, fh, indent=2)
                    fh.write("\n")
                    fh.flush()
            except Exception as exc:  # noqa: BLE001 - must not crash shutdown
                print(
                    f"[detector] WARNING: session summary write failed "
                    f"({exc}); summary was printed to the terminal only.",
                    file=sys.stderr,
                )
        if capture_diagnostics.get("incidents"):
            # Durable record of a capture-health incident: the console warning
            # is one-shot and can scroll away, session.log is not.
            self._append_session_log(
                "WARNING capture black frames: "
                f"black_frames={capture_diagnostics.get('black_frames')} "
                f"incidents={capture_diagnostics.get('incidents')} "
                f"recoveries={capture_diagnostics.get('recoveries')} "
                f"suppressed_warning_frames="
                f"{capture_diagnostics.get('suppressed_warnings')} "
                "persistent="
                f"{capture_diagnostics.get('persistent')}"
            )
        self._append_session_log(
            f"SESSION END elapsed={summary['elapsed_seconds']:.3f}s "
            f"processed={summary['frames_processed']} "
            f"events={summary['events_emitted']} "
            f"shutdown={summary['shutdown_reason']}"
        )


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
    # Same rule as every other flag: no hard-coded default here, otherwise
    # an omitted flag would silently override CS2_DETECT_OCR_KEYWORD /
    # CS2_DETECT_OCR_LANG. Precedence is CLI > environment > default.
    p.add_argument(
        "--ocr-keyword",
        type=str,
        default=None,
        help="OCR keyword to confirm (default: CS2_DETECT_OCR_KEYWORD or 'Match Found')",
    )
    p.add_argument(
        "--ocr-lang",
        type=str,
        default=None,
        help="OCR language (default: CS2_DETECT_OCR_LANG or 'eng')",
    )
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
    # Precedence: explicit CLI argument > environment variable > application
    # default. Only flags the user actually passed may override DetectorConfig,
    # which is the layer that reads CS2_DETECT_* environment variables.
    if args.ocr_keyword is not None:
        overrides["ocr_keyword"] = args.ocr_keyword
    if args.ocr_lang is not None:
        overrides["ocr_lang"] = args.ocr_lang
    if args.log_dir is not None:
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
