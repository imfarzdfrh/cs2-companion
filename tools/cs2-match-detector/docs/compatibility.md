# Compatibility Matrix — CS2 Match Found Detector

| Capability | Windows | Linux X11 | Linux Wayland | Notes |
|---|---|---|---|---|
| Screen capture (mss) | ✅ Supported | ✅ Supported | ⚠️ Partial | Wayland depends on compositor exposing a capturable surface; `mss` may return black frames without XWayland or a portal. |
| Fullscreen exclusive | ✅ Usually | ⚠️ Often blocked | ⚠️ Often blocked | Exclusive fullscreen can restrict screen capture. Borderless/windowed recommended. |
| Borderless windowed | ✅ Supported | ✅ Supported | ✅ Supported | Best compatibility for capture. |
| Windowed mode | ✅ Supported | ✅ Supported | ✅ Supported | Works, but prompt region may differ from fullscreen. |
| Template matching | ✅ Supported | ✅ Supported | ✅ Supported | Resolution-sensitive; create template at gameplay resolution. |
| OCR (pytesseract) | ✅ With tesseract installed | ✅ With tesseract installed | ✅ With tesseract installed | Optional; install `tesseract-ocr` separately. |
| CPU/RAM monitoring | ❌ Returns zeros (Linux-only `/proc`) | ✅ /proc/stat + /proc/self/status | ✅ /proc/stat + /proc/self/status | On Windows, use Task Manager / Resource Monitor instead. |
| Stub (test) backend | ✅ | ✅ | ✅ | No display required; for CI/automated tests. |

## Capture backend selection

- **`auto`** (default): uses `mss` if importable, otherwise `stub`.
- **`mss`**: cross-platform; the recommended backend for real gaming PCs.
- **`stub`**: synthetic frames only; for automated tests and offline development.
- **`x11` / `wayland`**: not implemented in this POC; raises `NotImplementedError`.

## Linux display requirements

`mss` on Linux requires an X11 server (`$DISPLAY` set). Under Wayland:

- If the compositor runs XWayland and CS2 is on an X11 surface, capture may work via `$DISPLAY`.
- Pure Wayland surfaces are generally not capturable by `mss` without a desktop portal (xdg-desktop-portal), which is not implemented here.
- If capture returns black frames on Wayland, switch CS2 to **borderless windowed** under XWayland, or run the detector on an X11 session.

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
`[detector] resource …` sample to stderr every 60 frames; Linux only —
on Windows use Task Manager / Resource Monitor) or `--log-dir` for
event JSON lines.
