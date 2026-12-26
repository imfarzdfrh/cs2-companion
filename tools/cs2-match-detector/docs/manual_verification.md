# Manual Verification Procedure — Genuine CS2 Match Found Prompts

**This procedure must be performed by the owner (Farzad) on his own gaming PC.**
This sandbox cannot run CS2 (no Steam, no game client, no GPU/display).

## Objective

Verify the detector against **genuine** CS2 Match Found prompts:
1. Detect five consecutive genuine Match Found prompts during owner testing.
2. Detection latency ≤ 1 second.
3. Zero false positives during a 15-minute negative test.
4. One event per pending prompt.
5. Correct invalidation when the prompt disappears.
6. Measure CPU and RAM consumption.

> Do **not** intentionally allow real matches to expire for testing.

## Prerequisites

- Windows or Linux gaming PC with CS2 installed via Steam.
- A real Steam account (owner's own account — do not share credentials).
- CS2 at your normal gameplay resolution (e.g. 1920x1080 borderless windowed).
- The detector installed (see README.md).
- A reference template of the "Match Found" prompt (see "Creating a template" below).

## Step 1 — Create a reference template

1. Launch CS2 at your normal resolution.
2. Enter a competitive queue and wait for the "Match Found" prompt to appear.
3. Capture your screen (PrintScreen / Snipping Tool / `gnome-screenshot` / Flameshot).
4. Crop tightly around the "Match Found" banner/text.
5. Save as grayscale PNG: `match_found_template.png`.
6. Place it in the detector directory and pass via `--template`.

> Templates are resolution-sensitive. If you change resolution or UI scaling, re-capture the template.

## Step 2 — Start the detector

```bash
cd tools/cs2-match-detector
# Create a fresh virtual environment (Windows: .venv\Scripts\activate)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install pytest

python -m detector \
  --fps 5 \
  --backend mss \
  --template match_found_template.png \
  --log-dir ./detector_logs \
  --resource-interval 60
```

Run the automated tests first, on the same PC:

```bash
pytest tests/ -v   # expect 84 passed; synthetic frames only
```

Omit `--region` for full-screen capture (recommended for the first run).
If you do use `--region`, it must fully contain the template area — a
template cropped from a full-frame screenshot will not match a region
that cuts it off. Use an explicit backend: `auto` falls back to
synthetic `stub` frames (with a stderr warning) only when no desktop
session is detected, which would look like a healthy run that never
detects anything.

## Step 2w — Wayland capture verification (GNOME/KDE, owner-only)

**This step is the real-world validation for the native Wayland backend.**
The automated Wayland tests use fake portal modules and prove only the
lifecycle/frame-conversion logic — they cannot prove that GNOME's portal
delivers real frames. Do this on the Ubuntu 26.04 GNOME/Wayland gaming
PC before any CS2 queue test:

```bash
cd tools/cs2-match-detector
# 1. System packages (PipeWire runtime + portal; GNOME backend)
sudo apt install pipewire xdg-desktop-portal xdg-desktop-portal-gnome libpipewire-0.3-0

# 2. Python 3.14 virtual environment (cp39-abi3 wheels support 3.14)
python3.14 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pytest tests/ -v   # expect 84 passed (mocked portal tests only)

# 3. Confirm the session is Wayland and the portal is reachable
echo $XDG_SESSION_TYPE $WAYLAND_DISPLAY   # expect: wayland wayland-1 (or similar)

# 4. Capture one real frame. This shows the system screen-sharing picker;
#    select the CS2 window (or any window) and approve.
python capture_screen.py --backend wayland --fps 5 --output /tmp/cs2-wayland-test.png
```

Expected result: exit code 0, a line like
`[capture-screen] frame 3840x2160 monitor=0 mean=... black=False`, and a
non-black `/tmp/cs2-wayland-test.png` showing the selected window.

Failure modes and what to do:

- **Exit 2, "cannot start capture"** — missing `pipewire-capture` or
  `libpipewire-0.3.so.0`, or the picker was cancelled / request denied.
  Install the packages above, re-run, and approve the dialog. Do not
  fall back to `--backend mss`: on pure Wayland it returns black frames.
- **Exit 3, `black=True`** — the portal granted capture but delivered
  black frames. Try CS2 in borderless windowed mode and re-run, pick the
  window again, and update `xdg-desktop-portal` / `pipewire-capture`.
  (Legitimate dark scenes do not trigger this: the heuristic requires
  essentially zero mean *and* almost no bright pixels.)
- **Detector exits with "portal request failed"** — the compositor
  rejected the stream. Check `journalctl --user -u xdg-desktop-portal-gnome`
  and that PipeWire is running (`systemctl --user status pipewire`).

Only after Step 2w passes should you continue to Step 3 with:

```bash
python run_detector.py --backend wayland --fps 5 \
  --template match_found_template.png --log-dir ./detector_logs \
  --resource-interval 60
```

The system picker appears once at startup. If the capture stream ends
(window closed, session revoked), the detector reports the failure after
10 consecutive capture failures and exits — re-run and select the window
again; there is no silent restart or synthetic fallback.

Watch stdout for `[EVENT] match_found ...` and `[EXPIRE] ...` lines.
A run with no `[EVENT]` lines while a prompt is visibly on screen is a
failure to investigate (template, region, display mode), not a pass.

## Step 3 — Positive detection test (5 consecutive prompts)

**Do not intentionally allow real matches to expire.** Accept or decline each
match normally through CS2.

For each of five consecutive matchmaking queues:

1. Start the detector before queuing.
2. Queue for a competitive match in CS2.
3. When the "Match Found" prompt appears, confirm the detector logs
   `[EVENT] match_found` within **1 second** of the prompt becoming visible.
4. Note the `event_id` and `confidence`.
5. Accept or decline the prompt normally in CS2.
6. Confirm the detector logs `[EXPIRE]` when the prompt disappears.
7. Record: prompt appearance time, detection time, latency, event_id, confidence.

**Acceptance criteria:**
- All 5 prompts detected.
- Latency ≤ 1 second for each.
- One event per prompt (no duplicate event_ids for the same prompt).
- Each event invalidated (EXPIRE) when the prompt disappears.
- While a single prompt stays visible, exactly one `[EVENT]` line is
  emitted for it (no second event when the prompt remains on screen for
  the full accept window — the regression fixed in the Phase 02-A
  review). A second `[EVENT]` for the same visible prompt is a failure.

## Step 3b — Continuous-prompt check (real accept window)

While a genuine prompt is visible, do not accept immediately. Watch the
detector for the whole time the prompt remains on screen: it must keep
the same event_id and emit no additional `[EVENT]`. Accept normally
once the prompt is still showing. This is the real-game counterpart of
the synthetic continuous-detection regression test; the synthetic test
alone is not evidence for this step. Do not let a real match expire
just to test max-age expiry — that path is covered synthetically.

## Step 4 — Negative test (15 minutes, zero false positives)

1. Start the detector.
2. Play CS2 normally for **15 minutes** without entering a match queue
   (e.g. idle in menu, practice, or casual play that does not trigger a
   competitive "Match Found" prompt).
3. Confirm zero `[EVENT] match_found` lines appear in stdout or the log.

**Acceptance criteria:** Zero false positives across the full 15 minutes.

## Step 5 — Resource measurement

While the detector runs during normal gameplay (idle or in-match, not queuing):

1. Let it run for at least 5 minutes.
2. Review the `[detector] resource …` stderr lines printed by
   `--resource-interval 60`. Monitoring is cross-platform (`psutil` on
   Windows and Linux; `/proc` fallback on Linux without psutil), and any
   unavailable metric is printed as `n/a` — never as a fabricated zero.
3. With `--log-dir`, read `session-<id>.json`: it contains the
   average/peak CPU and RSS for the whole session plus the
   `capture_diagnostics` block (black-frame counters). Cross-check the
   live figures against Task Manager (Windows) or `top`/`htop` (Linux).

**Target:** CPU under ~10% of one core, RSS under ~100 MB at 5 fps on a
1920x1080 capture region. Record actual measured values — the numbers in
`docs/compatibility.md` are estimates, not measurements.

## Step 5a — Capture-health diagnostics (black frames)

`mss` reports a capture failure when the display server keeps handing back
empty frames. Check that the heuristic stays conservative and the reporting
stays quiet:

1. Run the detector normally during live gameplay for at least 5 minutes.
2. Confirm **no** `[capture:mss] WARNING: … consecutive black frames` line
   appears — dark maps, buy menus, the scoreboard and loading screens must
   not be reported as capture failures.
3. Confirm the shutdown `[SUMMARY]` line shows `black_frames=0` (or a small
   number with `black_frame_incidents=0`) and that `session-<id>.json`
   contains `capture_diagnostics`.
4. Optionally force one incident: minimize CS2 / switch to an empty virtual
   desktop so the captured region is truly empty. Expect exactly one
   warning, then a single `RECOVERED: real frames resumed after N black
   frame(s)` line when the game returns — and confirm the detector keeps
   running and never switches to synthetic frames.

This is a diagnostics check, not detection evidence: it says nothing about
whether the prompt is detected.

## Step 5b — Capture-failure behaviour (synthetic only)

Transient capture failures are unit-tested with a fake capture backend
(`tests/test_lifecycle_regression.py`: recovery after two failures, and
giving up after consecutive failures). There is no safe way to simulate
a display failure mid-queue in a real CS2 session, so this step is
**not** real-game evidence; a genuine failure on the owner's PC should
be reported as `[detector] capture failure …` on stderr followed by
recovery, not a silent exit.

## Step 6 — Disappearance invalidation

1. Queue for a match.
2. When the prompt appears and is detected, **decline** it (or let it time out
   naturally — do not intentionally expire real matches; declining is the clean
   way).
3. Confirm the detector logs `[EXPIRE]` within a few frames (~3 frames at
   5 fps = ~0.6 s) after the prompt disappears.

## Logging

Events are appended (JSON lines) to `<log-dir>/events.jsonl`. Each record
includes `event_id`, `type`, `confidence`, `template_confidence`, `ocr_confidence`,
`location`, `started_at`, `last_seen_at`, `expired_at`, `status`, `frame_size`.

Example record:

```json
{
  "event_id": "match_found_1234567890_1",
  "type": "match_found",
  "confidence": 0.92,
  "template_confidence": 0.92,
  "ocr_confidence": null,
  "location": [760, 500],
  "started_at": 1234.567,
  "last_seen_at": 1234.901,
  "expired_at": null,
  "status": "active",
  "frame_size": [1920, 1080]
}
```

## Test evidence to collect

After owner testing, record:
- [ ] Wayland (Step 2w): `capture_screen.py` exit 0 with `black=False` and a
      non-black PNG; backend used, compositor, resolution, Python version
- [ ] 5 prompts detected, with event_ids and timestamps
- [ ] Detection latency for each (≤ 1 s)
- [ ] One event per prompt (no duplicates, including while a prompt stays visible)
- [ ] EXPIRE logged after each prompt disappears
- [ ] 15-minute negative test: zero false positives
- [ ] Measured CPU and RAM
- [ ] Screenshots of detector stdout during a detection (optional, no credentials)
- [ ] Explicitly state whether each result came from a real CS2 session or
      from synthetic frames — synthetic results must never be reported
      as real-game validation

## Outstanding real-game validation (must be reported as pending until done)

Nothing in this repository has been validated against a live CS2 client.
Before any claim about detection accuracy, the owner must record:

- [ ] A real queue → "Match Found" detection on the owner's PC (at least
      5 prompts), with the template used, resolution, UI scale, display
      mode and capture backend
- [ ] False-positive rate over a 15-minute negative run **in real gameplay**
      (the automated 4500-frame run is synthetic and is not this)
- [ ] Confirmation of the chosen `--threshold` / `--confidence-min` against
      real captures (the shipped defaults are uncalibrated guesses)
- [ ] Confirmation that no `[capture:mss]` black-frame warning appears
      during ordinary play (Step 5a)
- [ ] The measured CPU/RAM from Step 5 (synthetic estimates are not
      measurements)

Until those boxes are ticked, the detector must be described as an
uncalibrated proof of concept — **not** as production ready, and not as
validated for real matchmaking.

## Known limitations (manual testing)

- If the prompt is not detected, verify the template matches the in-game
  prompt (resolution, cropping, lighting). Re-capture if needed.
- If capture returns black frames, switch CS2 to borderless windowed or an
  X11 session (Linux Wayland).
- OCR is optional; disable by omitting a tesseract installation — detection
  falls back to template matching only.

## Policy reminders

- **Detection only.** No automatic clicks or synthetic game inputs.
- **No memory access, injection, undocumented GC commands, or anti-cheat bypasses.**
- **No claims of VAC safety.**
- Use your own Steam account only; do not share credentials.
