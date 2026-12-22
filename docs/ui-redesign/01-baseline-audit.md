# Baseline UI/UX audit (before the redesign)

Base: `ui/farzad-ui-ux-pro-max` @ `2b43a49` (same app code as `origin/main` @ `8382952`).
Written **before** any application code was changed.

## Method

- Read every mobile page, component, stylesheet, the store, and the backend
  response builders (`backend/app/main.py`, `services/faceit/*`).
- Built the unmodified app and captured 48 states with `tests/visual/capture.spec.ts`
  (360 / 390 / 430 / 1280 px; the spec was later extended to 320 px, landscape
  and more states, and Before was re-captured for the comparison). No Steam or FACEIT credentials exist in this
  environment and upstreams are unreachable, so API responses are **fake
  fixtures** (`tests/visual/fixtures.ts`) shaped like the backend's payloads,
  fulfilled through Playwright interception, exactly like the existing E2E suite.
- Measured targets, text size, overflow and axe-core violations with
  `tests/visual/metrics.spec.ts`.
- Criteria: hierarchy, information architecture, readability/contrast, spacing,
  touch targets, navigation, safe areas, loading, empty and error states,
  accessibility, motion/performance, responsiveness, Steam/FACEIT data.

Severity: **P1** misleading or blocks the task · **P2** real usability or
accessibility cost · **P3** polish/consistency.

## Measured baseline (390 px)

| Screen | Page height | Targets < 44 px | Text < 12 px | axe violations |
|---|---|---|---|---|
| Login | 844 | 0 / 1 | 2 | 0 |
| Home | 1184 | 0 / 17 | 5 | 0 (2 match rows fully above the nav; 1 at 360) |
| Stats | 1376 | 0 / 11 | 3 | 0 |
| Matches | 1092 | 0 / 19 | 0 | 0 |
| Match detail | **3310** | 0 / 8 | 0 | 0 |
| Profile | 1319 | 1 / 16 (Unlink 34×44) | 0 | 0 dark · 1 `color-contrast` light |

axe cannot score text over images or gradients, so the contrast findings below
were also checked visually and by computing ratios.

## Findings

### Across screens
| ID | Sev | Finding | Evidence |
|---|---|---|---|
| G1 | P2 | Every async section shows the same generic "Loading…" block; on Home two blocks stack with no gap, then content jumps. | `390-home-loading` |
| G2 | P2 | Two identical "Couldn't load this data" cards; nothing says which is rating and which is matches. Offline shows raw `Failed to fetch` and an unrelated "Account settings →" link. | `390-home-errors`, `390-home-offline` |
| G3 | P2 | Search field has **no visible keyboard focus** (`.search input { outline:none }`), WCAG 2.4.7. | keyboard probe: `outline=none` |
| G4 | P2 | The "session expired" toast is positioned for the bottom nav and **covers the Steam sign-in button** on `/welcome`. | `390-session-expired` |
| G5 | P3 | Four stacked theme/override layers, corner radii from 4 to 20 px, text glyphs used as icons (`❯ ⌃ ↗ →`). | `main.css`, `tactical.css` |
| G6 | P3 | 8–11 px text on Login, rank scale, catalog promo, companion row. | metrics |

### Steam login
| ID | Sev | Finding |
|---|---|---|
| L1 | P2 | Nothing explains what happens next (Steam's own page, no password shared) or that no FACEIT login is needed. Body copy is generic. |
| L2 | P2 | Disclaimer text is 4.22:1 (needs 4.5:1). |
| L3 | P3 | Decorative orbits, crosses and glow fill most of the first screen and carry no information. |

Working well: one clear CTA, pending spinner, allow-listed error codes, safe-area padding.

### Home dashboard
| ID | Sev | Finding |
|---|---|---|
| H1 | **P1** | Scores are printed in provider order. A faction-2 win reads **"7 : 13 — Victory"**. |
| H2 | P2 | The rating card (art, rotating ring, photo background) is so tall that only 2 recent matches (1 at 360 px) are visible above the nav. |
| H3 | P2 | `/v1/stats` returns the FACEIT `nickname`, never shown: the user cannot tell which FACEIT account the numbers belong to. |
| H4 | P3 | The catalog promo card duplicates the Inventory tab. |
| H5 | P3 | No at-a-glance recent form, although results are already loaded. |

### FACEIT profile (Profile section + rating card; there is no dedicated route)
| ID | Sev | Finding |
|---|---|---|
| F1 | P2 | "Public account associated" does not name the linked account. |
| F2 | P2 | Unlink is a single unconfirmed tap, and only 34 px wide. |
| F3 | P3 | A `❯` glyph stands in for an icon. |

### ELO & statistics
| ID | Sev | Finding |
|---|---|---|
| S1 | P2 | The 7/30/90-day switcher sits above rating and lifetime metrics but only filters the ELO chart. |
| S2 | P2 | Changing period blanks the whole page and refetches `/v1/stats` as well. |
| S3 | P2 | Chart has no value axis; values exist only in hover `<title>`, unreachable by touch or keyboard. |
| S4 | P2 | The "K/R" card is hard-coded to `null`: it always shows "—". |
| S5 | P2 | Per-map lifetime stats returned by the API (`maps`) are discarded. |
| S6 | P3 | "Keep the momentum" is a filler card. |

### Match history
| ID | Sev | Finding |
|---|---|---|
| M1 | **P1** | Same score-order problem as H1. |
| M2 | P3 | Result is small text; the 2 px border is the only other cue. |
| M3 | P3 | No summary of the loaded results. |

Working well: load-more retry, dedup, honest "loaded so far" filter note.

### Match details
| ID | Sev | Finding |
|---|---|---|
| D1 | **P1** | Ten stacked cards, ~3,300 px; comparing players means scrolling through all of them. |
| D2 | **P1** | The signed-in player's row is not marked, although its id equals `profile.faceitId`. |
| D3 | P2 | Missing headshot percentage renders as **"—%"**. |
| D4 | P2 | Light theme: result and "FACEIT MATCH" over the map photo are barely visible. |
| D5 | P3 | The external FACEIT link is styled as the primary action. |

### Player profile
| ID | Sev | Finding |
|---|---|---|
| P1 | P2 | Light theme: active segment has dark text on dark amber (axe `color-contrast`, serious). |
| P2 | P3 | A large centred identity card pushes connected accounts down. |
| P3 | P3 | The "sign-out unconfirmed" alert sits mid-page, away from the Sign out button it refers to. |

### Bottom navigation
Already good: fixed, 54 px targets, `aria-current`, safe-area offset,
reduced-motion handled. Only refinement needed (P3): align radius and indicator
with the rest of the system and give the selected tab a non-colour cue that
reads at a glance.

### Motion, performance, responsiveness
- P3: dashboard staggers entrance animations on up to 9 elements plus rank ring,
  number and 10 segment animations on every visit.
- No horizontal overflow at 360–430 px; desktop renders a centred 480 px phone
  frame. Both must be preserved.

## Keep as is
Self-hosted Barlow Condensed with two preloads, server-verified session gate,
per-section failure isolation, honest empty and unlinked states, safe-area
handling, all routes and API calls.

## Not covered by this audit
Real devices, iOS Safari, screen-reader hardware testing, and live
Steam/FACEIT data.
