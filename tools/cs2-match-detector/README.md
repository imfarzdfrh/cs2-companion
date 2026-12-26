# CS2 Match Found Detector — Phase 02-A Proof of Concept

A lightweight, standalone Python desktop detector that detects a genuine CS2
"Match Found" prompt on the user's screen using **user-authorized OS screen
capture** and local image matching / OCR.

**Detection only.** No synthetic clicks, no game input, no memory access, no
injection, no undocumented game-coordinator commands, no anti-cheat bypasses.
No claims of VAC safety.

This is **not** connected to the CS2 Companion backend or mobile app. It is an
isolated proof of concept for the detection half of remote match acceptance.

## Repository location

`tools/cs2-match-detector/` (isolated directory, recovered Phase 02-A
implementation; see `docs/manual_verification.md` for the real-game
procedure). This POC is detection only and is not connected to the
backend or mobile app.

## How it works

1. **Capture** — grabs screen frames (via `mss`, cross-platform on Windows /
   Linux X11 / macOS; stub backend for testing).
2. **Match** — compares each frame against a reference "Match Found" template
   using OpenCV template matching; optional OCR (pytesseract) confirms the
   keyword.
3. **Event processing** — assigns a unique event ID, scores confidence
   (0–1), suppresses duplicate detections of the same pending prompt, and
   invalidates the event when the prompt disappears from the screen.
4. **Report** — prints `match_found` / `expired` events to stdout and (optionally)
   appends JSON lines to a local log file. Nothing is uploaded.

## Installation

### Prerequisites

- Python 3.10+ (Wayland backend verified for 3.14 via `pipewire-capture`
  cp39-abi3 wheels)
- A desktop display: Windows, Linux X11, macOS, or Linux Wayland (native
  portal capture — see below). On Wayland, `mss` returns black frames and
  must not be used; the `wayland` backend is required.
- On Linux X11, `mss` requires an X11 display (`$DISPLAY`). The `stub`
  backend is for offline testing only.

### Set up (on the gaming PC)

```bash
# From the repository root
cd tools/cs2-match-detector

# Create and activate the virtual environment
python3 -m venv .venv
source .venv/bin/activate        # Linux/macOS
# .venv\Scripts\activate         # Windows (PowerShell)

# Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# OCR (optional, for keyword confirmation)
# Debian/Ubuntu: sudo apt install tesseract-ocr
# Windows:       install tesseract from https://github.com/UB-Mannheim/tesseract/wiki
# Then ensure `tesseract` is on PATH or set TESSERACT_CMD.
```

## Running

### List monitors

```bash
source .venv/bin/activate
python -m detector --list-monitors
```

### Run detection (indefinite)

```bash
source .venv/bin/activate
python -m detector --fps 5 --backend mss --template path/to/match_found_template.png
```

Use `--backend stub` only for offline testing with synthetic frames. The
`auto` backend is session-aware: it selects `wayland` on Wayland sessions,
`mss` on X11 sessions, and only falls back to `stub` (with a stderr
warning) when no desktop session is detected. It never substitutes
synthetic frames for a live display. Prefer explicit `--backend wayland`
on a Wayland gaming PC and `--backend mss` on X11/Windows. Flags left
out fall back to the `CS2_DETECT_*` environment variables.

### Session summary and logging

Every run prints a one-line `[SUMMARY]` on graceful shutdown (including
Ctrl+C) with session id, elapsed time, effective FPS, frame counters,
template matches, events, errors, CPU/RSS aggregates, and shutdown
reason — even when zero events were detected. With `--log-dir`, the
directory is created eagerly at startup and receives:

- `session.log` — session start/end, event transitions, capture and
  processing warnings/errors (rotated past 5 MiB).
- `session-<id>.json` — the machine-readable summary.
- `events.jsonl` — one record per event creation/expiry (existing format).

No screenshots are written by the detector. Resource monitoring uses
`psutil` (Windows + Linux); CPU percent is the fraction of one core
since the previous sample. Unavailable metrics are reported as `n/a`,
never as fake zeros.

### Offline replay

Validate a template against previously captured images without touching
a display:

```bash
python replay.py --dir ./captured-frames --template match_found_template.png \
  --fps 5 --threshold 0.85 --confidence-min 0.80 \
  --labels labels.json --output replay-result.json
```

Replay uses the production matching + event pipeline in deterministic
file-name order with synthetic timestamps (`index / fps`). With
`--timing filename`, timestamps are taken from `YYYYMMDD_HHMMSS_mmm`
file names instead, preserving real capture intervals (a 7-frame gap
at 5 fps is 1.4 s synthetic vs. the true 11.111 s for the owner's two
validated positives) — the faithful mode for real captures. It is not
live-game validation. Captured images and templates are local only —
do not commit them.

### Wayland (GNOME/KDE) — native portal capture

On pure Wayland, `mss` enumerates monitors but every frame is black.
Use the `wayland` backend instead; it captures through the XDG Desktop
Portal ScreenCast API + PipeWire and shows the system screen-sharing
picker once at startup (approve it; a cancelled or denied request exits
with an error instead of capturing synthetic frames).

```bash
# Ubuntu/Debian system packages (PipeWire runtime + portal)
sudo apt install pipewire xdg-desktop-portal xdg-desktop-portal-gnome libpipewire-0.3-0
# Python 3.14 on Ubuntu 26.04 is supported (cp39-abi3 wheels)
python3.14 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt   # includes pipewire-capture>=0.3.0

# Verify capture first (saves one PNG, prints frame stats)
python capture_screen.py --backend wayland --fps 5 --output /tmp/cs2-wayland-test.png
# Expected: exit 0 and "black=False". If the picker is cancelled or frames
# are black, the tool exits 2 / 3 with an actionable message.

# Then run detection
python run_detector.py --backend wayland --fps 5 --template path/to/match_found_template.png
```

Notes: the picker selects a window (CS2 in borderless windowed mode is
recommended; exclusive fullscreen may deliver black frames). Frames are
held in memory only; no screenshots are written unless `capture_screen.py`
is given `--output`. See [docs/manual_verification.md](docs/manual_verification.md)
for the full Wayland verification procedure.

### Run for a fixed number of frames (testing)

```bash
source .venv/bin/activate
python -m detector --fps 5 --template path/to/match_found_template.png --frames 100
```

### With capture region (reduces CPU)

```bash
source .venv/bin/activate
python -m detector \
  --fps 5 \
  --template path/to/match_found_template.png \
  --region 760,500,1160,600 \
  --log-dir ./detector_logs
```

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `CS2_DETECT_FPS` | `5.0` | Capture frames per second |
| `CS2_DETECT_TEMPLATE` | *(none)* | Path to reference template PNG |
| `CS2_DETECT_THRESHOLD` | `0.80` | Template match threshold (0–1) |
| `CS2_DETECT_CONFIDENCE_MIN` | `0.70` | Minimum combined confidence to raise event |
| `CS2_DETECT_DEDUP_WINDOW` | `30.0` | Seconds before re-emitting same prompt |
| `CS2_DETECT_DISAPPEAR_FRAMES` | `3` | Consecutive absent frames to invalidate |
| `CS2_DETECT_MONITOR` | `0` | Monitor index (mss) |
| `CS2_DETECT_LOG_DIR` | *(none)* | Directory for event JSON lines |
| `CS2_DETECT_OCR_KEYWORD` | `Match Found` | OCR keyword |
| `CS2_DETECT_OCR_LANG` | `eng` | OCR language |

## Creating a reference template

The detector needs a reference image of the CS2 "Match Found" prompt as it
appears on **your** PC at your gameplay resolution.

1. Launch CS2 at your normal resolution (e.g. 1920x1080).
2. Enter a competitive queue and wait for the "Match Found" prompt to appear.
3. Capture the screen (e.g. PrintScreen / Snipping Tool / `gnome-screenshot`).
4. Crop tightly around the "Match Found" banner/text.
5. Save as grayscale PNG, e.g. `match_found_template.png`.
6. Pass it via `--template` or `CS2_DETECT_TEMPLATE`.

> **Important:** Templates are resolution- and UI-scale-sensitive. Re-capture
> the template if you change resolution, aspect ratio, or CS2 UI scaling.
> If you also pass `--region`, the region must fully contain the template
> area; a template cropped from a full-frame screenshot will not match a
> region capture that cuts it off. Single-scale matching is a POC
> limitation: use `--scale` only to compensate a known template/frame
> size mismatch, not as resolution independence.

## Automated tests

```bash
source .venv/bin/activate
pip install pytest
pytest tests/ -v
```

Tests cover (84 tests; synthetic frames only — not real-game evidence):
- Positive detection (banner present → event)
- One event per pending prompt (dedup), including a prompt that stays
  visible past the max event age and flicker reappearances
- Prompt disappearance invalidation and dedup cooldown
- Confidence scoring range [0, 1]
- Negative detection (blank / gameplay-like frames → zero events)
- 15-minute negative test simulation at 5 fps (4500 synthetic frames,
  zero false positives — a synthetic benchmark, not a real CS2 session)
- Event processor: timestamps, dedup window, disappearance, max age
- Capture-failure recovery, backend routing, config validation
- Resource monitor: valid RSS/CPU ranges
- Wayland backend: portal lifecycle, permission denial/cancellation,
  BGRA→RGB conversion, persistent black-frame detection, stream
  disconnect, cleanup, and `capture_screen.py` diagnostics — all against
  fake portal modules; real GNOME/Wayland validation is owner-only
  (see `docs/manual_verification.md`)

## Compatibility

See [docs/compatibility.md](docs/compatibility.md) for the Windows / Linux X11 /
Linux Wayland support matrix and capture limitations.

## Manual verification

See [docs/manual_verification.md](docs/manual_verification.md) for the
reproducible procedure to test genuine CS2 matchmaking prompts (owner testing
only — this sandbox cannot run CS2).

## Known limitations

- Templates are resolution-sensitive.
- Fullscreen exclusive mode may block screen capture on some configurations.
- Borderless windowed is the most capture-friendly display mode.
- Wayland capture depends on the compositor and portal support, and
  requires the user to approve the screen-sharing picker at startup.
  DMA-BUF-only streams and negative-stride buffers are not supported by
  the underlying `pipewire-capture` library (CPU-mapped MemPtr/MemFd
  buffers are required).
- OCR requires tesseract installed separately; it is optional.
- No VAC safety claim is made or implied.

## Security & policy

- Detection only. No synthetic input.
- No memory access, DLL injection, undocumented GC commands, or anti-cheat bypasses.
- All processing is local; no screenshots are uploaded or transmitted.
- This POC does not claim VAC safety or Valve/Steam authorization.
