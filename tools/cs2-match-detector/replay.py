"""Offline replay validation for the CS2 Match Found detector.

Evaluates a directory of previously captured images through the exact
production pipeline used live (``TemplateMatcher`` -> optional OCR on
template hits -> ``EventProcessor``) without any screen capture, network
access, or simulated input. This answers "does the template + thresholds
find the prompt in these frames, and does the event lifecycle behave?"
It does **not** prove live-game behaviour: capture timing, display mode,
and resolution scaling are not exercised here.

Frames are processed in deterministic chronological order (file name by
default, or file modification time with ``--order mtime``). With the
default ``--timing fixed-fps``, synthetic timestamps are ``index / fps``,
so replay results are reproducible for a given directory and rate.
``--timing filename`` instead uses the capture timestamps encoded in
``YYYYMMDD_HHMMSS_mmm`` file names as elapsed seconds from the first
frame, preserving real capture intervals (a 7-frame gap at 5 fps becomes
1.4 s synthetic vs. the true interval, e.g. 11.111 s).

Exit codes: 0 = replay completed, 2 = setup error (missing directory,
no readable images, missing template).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

import cv2

from detector.events import EventProcessor
from detector.matching import OCRMatcher, TemplateMatcher, combine_confidence

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}

# Capture timestamps encoded in file names, e.g. ``20261223_161020_926.png``
# (YYYYMMDD_HHMMSS_mmm). An optional suffix after the milliseconds is allowed.
_FILENAME_TIMESTAMP = re.compile(
    r"^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})_(\d{3})(?:[_-].*)?$"
)


def parse_filename_timestamp(name: str) -> datetime | None:
    """Parse a ``YYYYMMDD_HHMMSS_mmm`` timestamp from a file name, or None."""
    match = _FILENAME_TIMESTAMP.match(os.path.splitext(name)[0])
    if not match:
        return None
    year, month, day, hour, minute, second, millis = (int(g) for g in match.groups())
    try:
        return datetime(year, month, day, hour, minute, second, millis * 1000)
    except ValueError:
        return None


def collect_frames(directory: str, order: str = "name") -> list[str]:
    """Return image file names in deterministic chronological order."""
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"replay directory not found: {directory}")
    names = [
        name
        for name in os.listdir(directory)
        if os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS
        and os.path.isfile(os.path.join(directory, name))
    ]
    if order == "mtime":
        names.sort(key=lambda n: (os.path.getmtime(os.path.join(directory, n)), n))
    else:
        names.sort()
    if not names:
        raise ValueError(f"no image files ({', '.join(sorted(IMAGE_EXTENSIONS))}) in {directory}")
    return names


def run_replay(
    directory: str,
    template_path: str,
    *,
    fps: float = 5.0,
    threshold: float = 0.80,
    confidence_min: float = 0.70,
    scale: float = 1.0,
    dedup_window_seconds: float = 30.0,
    disappearance_frames: int = 3,
    max_event_age_seconds: float = 300.0,
    ocr_keyword: str = "Match Found",
    ocr_lang: str = "eng",
    order: str = "name",
    labels: dict[str, bool] | None = None,
    timing: str = "fixed-fps",
) -> dict:
    """Run the production matching/event pipeline over captured images.

    Returns a dict with per-frame results and a summary. Frames whose
    label is unknown (not in ``labels``) are excluded from the confusion
    counts; a ``labelled`` flag records this per frame.

    ``timing="fixed-fps"`` assigns synthetic timestamps ``index / fps``
    (the historical behaviour). ``timing="filename"`` uses the capture
    timestamps encoded in file names (``YYYYMMDD_HHMMSS_mmm``) as elapsed
    seconds from the first frame, preserving real capture intervals
    instead of compressing them. Fixed-FPS replay stays available for
    controlled comparisons; filename timing is the faithful mode for
    real captures.
    """
    if fps <= 0:
        raise ValueError("fps must be positive")
    if timing not in ("fixed-fps", "filename"):
        raise ValueError(f"unknown timing mode: {timing!r}")
    names = collect_frames(directory, order=order)
    timestamps: list[float] = []
    first_dt: datetime | None = None
    last_dt: datetime | None = None
    if timing == "filename":
        parsed: list[tuple[datetime, str]] = []
        for name in names:
            stamp = parse_filename_timestamp(name)
            if stamp is None:
                raise ValueError(
                    f"timing='filename' requires YYYYMMDD_HHMMSS_mmm file "
                    f"names; cannot parse timestamp from {name!r}"
                )
            parsed.append((stamp, name))
        parsed.sort(key=lambda item: (item[0], item[1]))
        names = [name for _, name in parsed]
        first_dt = parsed[0][0]
        last_dt = parsed[-1][0]
        timestamps = [(stamp - first_dt).total_seconds() for stamp, _ in parsed]
    matcher = TemplateMatcher(template_path, threshold=threshold, scale=scale)
    ocr = OCRMatcher(keyword=ocr_keyword, lang=ocr_lang)
    processor = EventProcessor(
        dedup_window_seconds=dedup_window_seconds,
        disappearance_frames=disappearance_frames,
        max_event_age_seconds=max_event_age_seconds,
    )

    frames: list[dict] = []
    true_positives = false_positives = true_negatives = false_negatives = 0
    template_matches = 0
    for index, name in enumerate(names):
        path = os.path.join(directory, name)
        image = cv2.imread(path, cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"failed to read image: {path}")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        detected, template_conf, location = matcher.detect(gray)
        if detected:
            template_matches += 1
        # OCR receives RGB like live capture frames (cv2 loads BGR).
        ocr_conf = (
            ocr.detect(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)) if detected else None
        )
        confidence = combine_confidence(template_conf, ocr_conf)
        positive = bool(detected and confidence >= confidence_min)

        now = timestamps[index] if timing == "filename" else index / fps
        event = processor.process(
            detected=positive,
            confidence=confidence,
            template_confidence=template_conf,
            ocr_confidence=ocr_conf,
            location=location,
            frame_size=(image.shape[1], image.shape[0]),
            now=now,
        )
        labelled = labels is not None and name in labels
        if labelled:
            truth = bool(labels[name])
            if truth and positive:
                true_positives += 1
            elif truth and not positive:
                false_negatives += 1
            elif not truth and positive:
                false_positives += 1
            else:
                true_negatives += 1
        frames.append(
            {
                "index": index,
                "file": name,
                "timestamp": round(now, 6),
                "detected": positive,
                "template_confidence": round(float(template_conf), 6),
                "ocr_confidence": ocr_conf,
                "confidence": round(float(confidence), 6),
                "location": list(location) if location is not None else None,
                "active_event_id": event.event_id if event is not None else None,
                "labelled": labelled,
                "label": bool(labels[name]) if labelled else None,
            }
        )

    # Flush the lifecycle the same way live shutdown does: a prompt still
    # visible at the end of the replay expires rather than leaking state.
    if frames:
        flush_offset = 1.0 / fps if timing == "fixed-fps" else 1.0
        processor.invalidate_all(frames[-1]["timestamp"] + flush_offset)
    history = processor.get_history()
    status = processor.status_summary()
    summary = {
        "frames": len(frames),
        "fps": fps,
        "timing": timing,
        "start_timestamp": first_dt.isoformat() if first_dt is not None else None,
        "end_timestamp": last_dt.isoformat() if last_dt is not None else None,
        "template_matches": template_matches,
        "events_emitted": len(history),
        "events_expired": sum(1 for e in history if e.status == "expired"),
        "suppressed_duplicates": status.get("suppressed_detections", 0),
        "template_path": template_path,
        "template_size": matcher.template_size,
        "threshold": threshold,
        "confidence_min": confidence_min,
        "labels_provided": labels is not None,
        "true_positives": true_positives,
        "false_positives": false_positives,
        "true_negatives": true_negatives,
        "false_negatives": false_negatives,
    }
    return {"frames": frames, "summary": summary}


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Offline replay: run the live matching/event pipeline "
        "over captured images (no capture, no network, no input)"
    )
    p.add_argument("--dir", required=True, help="Directory of captured images")
    p.add_argument("--template", required=True, help="Match Found reference template (grayscale PNG)")
    p.add_argument("--fps", type=float, default=5.0, help="Replay rate (synthetic timestamps = index / fps)")
    p.add_argument("--threshold", type=float, default=0.80, help="Template match threshold (0..1)")
    p.add_argument("--confidence-min", type=float, default=0.70, help="Minimum combined confidence")
    p.add_argument("--scale", type=float, default=1.0, help="Template resize scale (1.0 = native)")
    p.add_argument("--dedup-window", type=float, default=30.0, help="Seconds before re-emitting same prompt")
    p.add_argument("--disappear-frames", type=int, default=3, help="Consecutive absent frames to invalidate")
    p.add_argument("--max-age", type=float, default=300.0, help="Maximum event age in seconds before expiry")
    p.add_argument("--order", choices=("name", "mtime"), default="name", help="Chronological ordering")
    p.add_argument(
        "--timing",
        choices=("fixed-fps", "filename"),
        default="fixed-fps",
        help="fixed-fps: synthetic timestamps index/fps; filename: use "
        "YYYYMMDD_HHMMSS_mmm capture timestamps encoded in file names",
    )
    p.add_argument("--labels", default=None, help="JSON file mapping file name -> true/false ground truth")
    p.add_argument("--ocr-keyword", default="Match Found", help="OCR keyword to confirm")
    p.add_argument("--ocr-lang", default="eng", help="OCR language")
    p.add_argument("--output", default=None, help="Write the full replay result as JSON to this path")
    return p


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    labels = None
    if args.labels:
        try:
            with open(args.labels, encoding="utf-8") as fh:
                labels = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[replay] cannot load labels {args.labels!r}: {exc}", file=sys.stderr)
            return 2
        if not isinstance(labels, dict):
            print("[replay] labels file must be a JSON object mapping file name -> bool", file=sys.stderr)
            return 2

    print("[replay] OFFLINE REPLAY — no screen capture, no network, "
          "no simulated input. Results are not live-game validation.")
    try:
        result = run_replay(
            args.dir,
            args.template,
            fps=args.fps,
            threshold=args.threshold,
            confidence_min=args.confidence_min,
            scale=args.scale,
            dedup_window_seconds=args.dedup_window,
            disappearance_frames=args.disappear_frames,
            max_event_age_seconds=args.max_age,
            ocr_keyword=args.ocr_keyword,
            ocr_lang=args.ocr_lang,
            order=args.order,
            labels=labels,
            timing=args.timing,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[replay] cannot start: {exc}", file=sys.stderr)
        return 2

    for frame in result["frames"]:
        state = (
            f"event={frame['active_event_id']}" if frame["active_event_id"] else "no-event"
        )
        print(
            f"[replay] {frame['index']:4d} {frame['file']} "
            f"t={frame['timestamp']:.3f}s detected={str(frame['detected']).lower()} "
            f"tmpl={frame['template_confidence']:.4f} "
            f"ocr={frame['ocr_confidence']} conf={frame['confidence']:.4f} {state}"
        )
    summary = result["summary"]
    print(
        f"[replay] SUMMARY frames={summary['frames']} fps={summary['fps']} "
        f"template_matches={summary['template_matches']} "
        f"events={summary['events_emitted']} expired={summary['events_expired']} "
        f"suppressed={summary['suppressed_duplicates']} "
        f"template_size={summary['template_size']}"
    )
    if summary["labels_provided"]:
        print(
            f"[replay] CONFUSION tp={summary['true_positives']} "
            f"fp={summary['false_positives']} tn={summary['true_negatives']} "
            f"fn={summary['false_negatives']}"
        )
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                json.dump(result, fh, indent=2)
                fh.write("\n")
                fh.flush()
        except OSError as exc:
            print(f"[replay] cannot write output {args.output!r}: {exc}", file=sys.stderr)
            return 2
        print(f"[replay] wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
