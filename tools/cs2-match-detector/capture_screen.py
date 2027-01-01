"""Standalone capture diagnostic for the CS2 Match Found detector.

Captures a single real frame through the selected backend, prints frame
statistics (size, mean/max brightness, black-frame heuristic), and —
only when ``--output`` is given — writes one PNG screenshot so the user
can verify the capture visually. Nothing is persisted by default and no
screen contents are transmitted anywhere.

On Wayland this triggers the system screen-sharing picker once; approve
it and the tool reports whether the stream delivers real (non-black)
frames. This is the manual, real-desktop verification step that the
mocked unit tests cannot replace.

Exit codes: 0 = frame captured (and saved if requested),
2 = backend setup failed (missing dependency, permission denied,
cancelled picker, ...), 3 = frame captured but detected as black.
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

from detector.capture import create_capture, detect_session_type
from detector.wayland import WaylandCaptureError, detect_black_frame

try:
    from PIL import Image
except Exception:  # pragma: no cover - Pillow is a hard requirement
    Image = None  # type: ignore[assignment]


def frame_stats(image: np.ndarray) -> dict:
    """Basic brightness statistics used to judge capture health."""
    if image.size == 0:
        return {"mean": 0.0, "max": 0, "bright_fraction": 0.0}
    sample = image[::8, ::8]
    return {
        "mean": float(sample.mean()),
        "max": int(sample.max()),
        "bright_fraction": float((sample.max(axis=2) > 32).mean()),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Capture one frame and report its statistics "
        "(detection only; saves a PNG only with --output)"
    )
    p.add_argument(
        "--backend",
        default="wayland",
        help="Capture backend: wayland | mss | x11 | stub | auto (default: wayland)",
    )
    p.add_argument(
        "--output",
        default=None,
        help="Write the captured frame to this PNG path (default: do not save)",
    )
    p.add_argument("--fps", type=float, default=5.0, help="Capture rate for wayland")
    p.add_argument(
        "--region",
        default=None,
        help="Capture region as left,top,right,bottom (e.g. 0,0,1920,1080)",
    )
    p.add_argument(
        "--list-monitors",
        action="store_true",
        help="List available monitors and exit (wayland shows the picker)",
    )
    return p


def _parse_region(value):
    if not value:
        return None
    try:
        parts = [int(x) for x in value.split(",")]
    except ValueError:
        raise ValueError("--region must be left,top,right,bottom (integers)") from None
    if len(parts) != 4 or parts[0] < 0 or parts[1] < 0 or parts[2] <= parts[0] or parts[3] <= parts[1]:
        raise ValueError("--region must satisfy 0 <= left < right and 0 <= top < bottom")
    return tuple(parts)


def main(argv=None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        region = _parse_region(args.region)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"[capture-screen] session={detect_session_type() or 'none'} backend={args.backend}")
    try:
        capture = create_capture(
            backend=args.backend, fps=args.fps, region=region
        )
    except (RuntimeError, ValueError, ImportError) as exc:
        print(f"[capture-screen] cannot start capture: {exc}", file=sys.stderr)
        return 2

    try:
        if args.list_monitors:
            for monitor in capture.list_monitors():
                print(monitor)
            return 0
        frame = capture.capture()
    except (RuntimeError, WaylandCaptureError) as exc:
        print(f"[capture-screen] capture failed: {exc}", file=sys.stderr)
        return 2
    finally:
        try:
            capture.close()
        except Exception:  # noqa: BLE001 - cleanup must not mask the result
            pass

    stats = frame_stats(frame.image)
    black = detect_black_frame(frame.image)
    print(
        f"[capture-screen] frame {frame.size[0]}x{frame.size[1]} "
        f"monitor={frame.monitor} mean={stats['mean']:.2f} max={stats['max']} "
        f"bright_fraction={stats['bright_fraction']:.4f} black={black}"
    )
    if args.output:
        if Image is None:
            print("[capture-screen] Pillow is not installed; cannot write PNG", file=sys.stderr)
            return 2
        Image.fromarray(frame.image).save(args.output)
        print(f"[capture-screen] saved {args.output}")
    if black:
        print(
            "[capture-screen] WARNING: frame looks black. The compositor "
            "granted capture but delivered black frames. See "
            "docs/manual_verification.md (Wayland) for troubleshooting.",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
