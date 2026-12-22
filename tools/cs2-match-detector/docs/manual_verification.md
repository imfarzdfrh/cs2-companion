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
source .venv/bin/activate
python -m detector \
  --fps 5 \
  --template match_found_template.png \
  --log-dir ./detector_logs \
  --region 760,500,1160,600
```

Omit `--region` for full-screen capture. Adjust `--region` to the area where the
"Match Found" prompt appears on your screen (use a screenshot to determine
coordinates).

Watch stdout for `[EVENT] match_found ...` and `[EXPIRE] ...` lines.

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
2. Review `detector_logs/events.jsonl` (if `--log-dir` used) or observe stdout.
3. Estimate CPU/RAM from your OS task manager, or add instrumentation via the
   `ResourceMonitor` API (`detector/monitor.py`).

**Target:** CPU under ~10% of one core, RSS under ~100 MB at 5 fps on a
1920x1080 capture region. Record actual measured values.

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
- [ ] 5 prompts detected, with event_ids and timestamps
- [ ] Detection latency for each (≤ 1 s)
- [ ] One event per prompt (no duplicates)
- [ ] EXPIRE logged after each prompt disappears
- [ ] 15-minute negative test: zero false positives
- [ ] Measured CPU and RAM
- [ ] Screenshots of detector stdout during a detection (optional, no credentials)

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
