# CS2 Companion design system (experimental redesign)

Charcoal and navy surfaces, one restrained amber accent, Barlow Condensed and
quiet motion. No glows or noise, and no data the API did not return.

## Where it lives

| File | Role |
|---|---|
| `apps/mobile/app/assets/design-system.css` | Tokens, app shell and components. Loaded after `main.css`. |
| `apps/mobile/app/assets/typography.css` | Sizes and weights. Loaded last by the `packages/ui` typography module. |
| `apps/mobile/app/assets/main.css` | Earlier styles, unchanged. Inventory, Notifications and Match companion still rely on it. |

`tactical.css` was removed. The one part still needed from it (header wordmark
sizing) now lives in `design-system.css`.

## Data

No backend or API-client changes. One added request: Profile calls
`GET /v1/stats` (already used by Home and Stats) to show the linked FACEIT
nickname, and shows "Name unavailable" if that fails.

## Colour tokens

| Token | Dark | Light | Use |
|---|---|---|---|
| `--bg` | `#0e1218` | `#eceef3` | Page |
| `--surface` | `#161d29` | `#ffffff` | Cards, rows, nav |
| `--surface-2` | `#1e2737` | `#f4f6f9` | Secondary buttons, segmented track |
| `--surface-3` | `#273348` | `#e6e9f0` | Toast, raised items |
| `--line` / `--line-strong` | `#2a3549` / `#3d4a63` | `#d6dbe4` / `#b6bfce` | Dividers / control borders |
| `--text` | `#eef2f7` | `#131a27` | Primary text |
| `--text-2` | `#c2cbd9` | `#333f55` | Supporting text |
| `--muted` | `#96a3b8` | `#556178` | Labels, metadata |
| `--gold` | `#f2b35d` | `#855000` | Amber as text or icon |
| `--gold-fill` / `--on-gold` | `#f2b35d` / `#191206` | same | Amber surface and its text |
| `--win` / `--loss` | `#52c99e` / `#f4827a` | `#0f6a4a` / `#a9332a` | Results, always with a letter or word |
| `--focus` | `#ffc46b` | `#855000` | Keyboard focus ring |
| `--faceit` | `#ff6a13` | same | FACEIT mark only |

### Contrast (computed from the token values)

Range across `--bg`, `--surface`, `--surface-2` and `--surface-3`. WCAG AA needs
4.5:1 for normal text.

| Text token | Dark | Light |
|---|---|---|
| `--text` | 11.3 to 16.7 | 14.3 to 17.4 |
| `--text-2` | 7.8 to 11.5 | 8.7 to 10.6 |
| `--muted` | 5.0 to 7.4 | 5.1 to 6.2 |
| `--gold` | 6.9 to 10.2 | 5.5 to 6.7 |
| `--win` | 6.2 to 9.1 | 5.4 to 6.6 |
| `--loss` | 5.0 to 7.4 | 5.4 to 6.6 |

Other pairs: `--on-gold` on `--gold-fill` 10.1; white on the Steam button
(`#1d5a86`) 7.4; focus ring against the page 12.0 dark, 5.8 light.

The login screen, splash and match hero are dark in both themes, so they use
fixed light-on-dark values. The hero overrides `--win` and `--loss` with
`#7ee2bd` and `#ffaaa2`; otherwise the light-theme greens and reds would sit on
a dark photo.

## Geometry

- Radius: `--r-sm` 4, `--r-md` 6, `--r-lg` 10, `--r-xl` 14 px.
- Page gutter 16 px. Header 56 px. Bottom nav 64 px; pages reserve 96 px plus the
  bottom safe area.
- Touch targets are at least 44 × 44 px. Buttons are 48 px (Steam 56 px).
- Header, nav, toast, page padding and login use `env(safe-area-inset-*)`.
- Content is capped at the existing 480 px phone frame on wide screens.

## Type

Barlow Condensed only, self-hosted, lining tabular numerals. Nothing below 12 px.

| Role | Size / weight |
|---|---|
| ELO | `clamp(44px, 13.5vw, 54px)` / 800 |
| Match score (details) | 56 / 800 |
| FACEIT level | 32 / 800 |
| Page title | 30 / 700 |
| Player name (Home) | `clamp(25px, 7vw, 31px)` / 700 |
| Map name (details) | 28 / 700 |
| Stat value | 24 / 700 |
| Score in a match row | 19 / 800 |
| Section heading | 16 / 600, uppercase |
| Body and row title | 14 to 16 / 400 to 600 |
| Secondary | 13 / 400 |
| Labels, nav, table headers | 12 / 400 to 600 |

## Components

- **Bottom navigation:** five tabs. The selected tab has amber icon and label,
  a tinted pill and a top tick, so it does not rely on colour alone.
- **Rating card** (`RankDisplay`): hexagon level badge, ELO, ten level segments
  and the FACEIT nickname. Missing values show `—` and "Level unavailable".
- **Stat board:** related numbers share one bordered surface instead of one card
  each.
- **Section heading:** uppercase with a slanted amber tick, the one decorative
  motif. An optional link keeps a 44 px target.
- **Match row** (`MatchRow`): `W`/`L`/`–` badge, map art, name and date, score
  and result text. The whole row is the link.
- **Recent form and record strip:** `W`/`L` letters or counts for the matches
  that are loaded, never presented as a career record.
- **Scoreboard:** a real table sorted by kills, one per map. Your row is tinted,
  marked with an amber edge and tagged "You".
- **ELO chart:** SVG with min and max labels, first and last date, a change
  summary and a "Show values" table for touch and keyboard users.
- **Buttons:** primary (amber fill), secondary (bordered), danger (FACEIT unlink
  confirmation only). One primary action per screen.
- **Connect FACEIT card** (`FaceitEmpty`): kept as it was; it already matches
  the system once it picks up the new tokens.
- **State card** (`AsyncState`): icon, a title naming what failed, the message
  and "Try again".
- **Skeletons** (`AsyncState`): placeholders shaped like the content, with
  `role="status"` and screen-reader text.

### Score order

FACEIT returns `score` as `{ faction1, faction2 }` in provider order.
`utils/score.ts` puts your side first when the higher number must be the
winner's: a completed CS2 map (13 or more rounds) or a map count (3 or less).
Other cases keep the provider order.

## States by screen

| Screen | Loading | Empty | Error | FACEIT not linked |
|---|---|---|---|---|
| Home | rating and row skeletons | "No matches recorded yet." | one card per section, each with retry | Connect FACEIT card and a history note |
| Stats | skeletons; ELO history separately | period message and "View full history" | page card, or chart-only card | Connect FACEIT card |
| Match history | row skeletons | empty text; filtered: "Clear search and filters" | page card; load-more keeps loaded rows | Connect FACEIT card |
| Match details | hero and table skeletons | "Individual statistics are not available" | card with retry | Connect FACEIT card |
| Profile | nickname "Loading…" | "Name unavailable" | toast | Connect button |
| Login | spinner and "Connecting to Steam…" | n/a | inline alert | n/a |

## Motion

| Motion | Duration |
|---|---|
| Press feedback | 100 ms |
| Nav indicator and control transitions | 180 ms |
| Page fade | 160 ms |
| Level segments | 240 ms each, 30 ms stagger |
| Skeleton sweep | 1.4 s loop, only while loading |

`prefers-reduced-motion: reduce` turns all of it off.

## Rules for changes

1. New colours go through tokens and are checked in both themes.
2. Amber marks the primary action, the current selection and FACEIT level or
   ELO. It is not a body text colour.
3. Win and loss always carry a letter or a word.
4. A missing value shows `—`. Nothing is estimated or filled in.
5. Re-run `tests/visual/metrics.spec.ts` after layout changes.
