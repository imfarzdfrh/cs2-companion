# Compatibility Matrix — CS2 Match Found Detector

| Capability | Windows | Linux X11 | Linux Wayland | Notes |
|---|---|---|---|---|
| Screen capture (mss) | ✅ Supported | ✅ Supported | ⚠️ Partial | Wayland depends on compositor exposing a capturable surface; `mss` may return black frames without XWayland or a portal. |
| Fullscreen exclusive | ✅ Usually | ⚠️ Often blocked | ⚠️ Often blocked | Exclusive fullscreen can restrict screen capture. Borderless/windowed recommended. |
| Borderless windowed | ✅ Supported | ✅ Supported | ✅ Supported | Best compatibility for capture. |
| Windowed mode | ✅ Supported | ✅ Supported | ✅ Supported | Works, but prompt region may differ from fullscreen. |
| Template matching | ✅ Supported | ✅ Supported | ✅ Supported | Resolution-sensitive; create template at gameplay resolution. |
| OCR (pytesseract) | ✅ With tesseract installed | ✅ With tesseract installed | ✅ With tesseract installed | Optional; install `tesseract-ocr` separately. |
| CPU/RAM monitoring | ✅ `psutil` (declared dependency) | ✅ `psutil`, `/proc` fallback if missing | ✅ `psutil`, `/proc` fallback if missing | CPU is reported as the fraction of one core since the previous sample; unavailable metrics are `n/a`, never fake zeros. |
| Stub (test) backend | ✅ | ✅ | ✅ | No display required; for CI/automated tests. |

## Capture backend selection

- **`auto`** (default): session-aware. `XDG_SESSION_TYPE=wayland` (or
  `WAYLAND_DISPLAY` set) selects `wayland`; `XDG_SESSION_TYPE=x11` (or
  `DISPLAY` set) selects `mss`. With no desktop session detected it
  falls back to `stub` with a loud stderr warning. When a real session is
  present, backend errors propagate — `auto` never silently substitutes
  synthetic frames for a live display.
- **`mss`**: cross-platform; the recommended backend for Windows/X11.
- **`wayland`**: native Wayland capture via the XDG Desktop Portal
  ScreenCast API + PipeWire (`pipewire-capture`). Shows the system
  window picker once at startup; cancelled/denied requests exit with an
  error. Linux only; needs `libpipewire-0.3-0` and
  `xdg-desktop-portal` (+ `xdg-desktop-portal-gnome` on GNOME).
- **`x11`**: alias for `mss` on Linux X11 sessions.
- **`stub`**: synthetic frames only; for automated tests and offline development.

## Linux display requirements

`mss` on Linux requires an X11 server (`$DISPLAY` set).

**Wayland** uses the `wayland` backend (portal + PipeWire), not `mss`:

```bash
sudo apt install pipewire xdg-desktop-portal xdg-desktop-portal-gnome libpipewire-0.3-0
pip install -r requirements.txt   # includes pipewire-capture>=0.3.0
python capture_screen.py --backend wayland --output /tmp/cs2-wayland-test.png
python run_detector.py --backend wayland --fps 5 --template path/to/match_found_template.png
```

The `wayland` backend shows the system window picker once at startup.
Capture is window-based (the picker selects a window); CS2 in
**borderless windowed** mode is recommended — exclusive fullscreen may
deliver black frames. Persistently black streams are detected after 10
consecutive black frames and reported with troubleshooting guidance
instead of being matched against silently. Dark game scenes are not
treated as failures (mean/bright-pixel heuristic).

**X11**: run the detector on an X11 session (`--backend mss` or
`--backend x11`) with `$DISPLAY` set. If capture returns black frames on
an X11 session, switch CS2 to **borderless windowed**.

## Black-frame handling (both real backends)

Both real backends use the same reviewed heuristic
(`detector/blackframe.py`) and the same 10-consecutive-frame window, but
they react differently by design:

| Backend | On 10 consecutive black frames |
|---|---|
| `wayland` | Raises `WaylandCaptureError` with troubleshooting text (a portal session that delivers nothing cannot recover by itself). |
| `mss` (`x11`, Windows, macOS) | Logs **one** warning with sampled brightness statistics, suppresses repeats, keeps capturing, and reports `RECOVERED: …` when real frames resume. Counters land in `[SUMMARY]`/`session-<id>.json` (`capture_diagnostics`). |

Either way: detection thresholds, the event lifecycle and backend
selection are untouched, and neither backend silently substitutes
synthetic frames for a dead capture stream. A frame is only ever counted
as black when its sampled mean is ≈0 *and* essentially none of its
pixels carry brightness, so dark gameplay is not misreported as a
capture failure.

Other capture limitations worth knowing:

- Exclusive fullscreen can block capture on Windows and X11; borderless
  windowed is the reliable mode.
- Templates are resolution- and UI-scale sensitive (single-scale POC
  matching).
- Wayland capture is window-based and DMA-BUF-only / negative-stride
  streams are unsupported by `pipewire-capture`.
- Windows CI exercises the code paths against fake `mss` objects; it is
  not evidence of a live Windows desktop capture.

## Windows notes

- No special permissions are required for screen capture of your own desktop.
- Running CS2 in exclusive fullscreen may reduce capture reliability; prefer borderless windowed.
- The detector runs as a normal user process; no admin/elevation needed.

## Display-mode recommendations for capture

| Mode | Capture reliability | Prompt position stable? |
|---|---|---|
| Borderless windowed | High | Yes |
| Windowed | High | Yes (but resizable) |
| Exclusive fullscreen | Low–Medium | Yes, but capture may be blocked |

## Resource expectations

At 5 fps on a 1920x1080 capture region, expect roughly:
- **CPU:** 2–8% of one core (varies by region size and template matching cost)
- **RAM:** 30–60 MB RSS

Measure on your actual PC using `--resource-interval 60` (prints a
`[detector] resource …` sample to stderr every 60 frames) or `--log-dir`
for the per-session `[SUMMARY]` line plus `session-<id>.json`, which
record average/peak CPU and RSS for the detector process.

Monitoring is cross-platform: it uses `psutil` (Windows, Linux, macOS)
and falls back to `/proc/self/*` only on Linux when `psutil` is missing.
CPU percent is normalized to one core (100% = one fully busy core), the
first sample after startup is a priming call and is never reported as a
measurement, and any metric that cannot be read is reported as `n/a`
rather than a fabricated zero.
