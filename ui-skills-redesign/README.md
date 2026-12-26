# UI Skills redesign experiment — mobile app

A visual-quality pass over the CS2 Companion mobile app driven by
[ui-skills.com](https://www.ui-skills.com). The app's information architecture,
copy, data honesty and test contract are untouched — this experiment changes
how the existing screens **look and feel**, not what they say or do.

## Selected UI Skills (3)

Per the UI Skills routing guidance (prefer 1, max 3 skills for a broad
multi-surface redesign), three skills were selected and applied:

| Skill | What it drove here |
| --- | --- |
| **ibelick/baseline-ui** | One accent per view (`--gold` stays the only accent; win/loss colors remain semantic status, not decoration). Concentric radii — outer containers get a radius derived from their padding + inner radius. Errors sit beside the action that fixes them (unchanged layout, restyled). Motion restricted to `transform`/`opacity`. |
| **jakubkrehel/better-ui** | Hairline shadow rings (`0 0 0 1px rgba(255,255,255,.07/.12)`) instead of heavy drop shadows on every surface. 1px inset image outlines (`rgba(255,255,255,.1)`) on skin renders, map thumbs and avatars. A consistent radius scale (`--r-1…--r-5` = 6/10/14/18/22px) replacing the previous 4–19px ad-hoc values. |
| **emilkowalski/emil-design-eng** | Press feedback `scale(0.97)` on every tappable row/button. Entrances from `scale(0.95)` + opacity (never `scale(0)`). All durations ≤ 260ms with one easing curve, `cubic-bezier(0.23, 1, 0.32, 1)`. List stagger 35ms steps, capped. The render modal pops in place — no slide, it stays centered. Everything is disabled under `prefers-reduced-motion`. |

Supporting references: **pbakaus/adapt** (44px primary targets, thumb-reach
controls at the bottom, safe-area handling kept), **ibelick/fixing-accessibility**
(the render modal now traps focus, focuses its close button on open, and
returns focus to the trigger on close), **vercel-labs/web-design-guidelines**
(`touch-action: manipulation`, `theme-color` stays aligned with `--bg`),
**dammyjay93/interface-design** (4/8px spacing rhythm, borders at 6–12% white,
no decorative gradients added).

## Files changed

| File | Change |
| --- | --- |
| `apps/mobile/app/assets/redesign.css` *(new)* | The entire visual layer: tokens (radius scale, shadow rings, easing), surfaces, controls, states, motion. |
| `apps/mobile/nuxt.config.ts` | Import `redesign.css` after `tactical.css`. |
| `apps/mobile/app/pages/inventory.vue` | Focus trap + initial focus + focus return for the skin-render modal (no behavior change). |

Deliberately **not** touched: `app.vue`, `main.css`, `tactical.css`,
`stores/companion.ts`, `middleware`, `utils`, the website, the backend — and
every pinned test selector/accessible name stays exactly as it was. The shared
typography layer (`packages/ui` + `app/assets/typography.css`) is loaded after
`redesign.css` and keeps the final say on all type, so the Barlow Condensed
weight hierarchy (700/700/800/800/800/600) is preserved by construction.

## Verification

- `pnpm typecheck` — pass
- `pnpm lint` — pass
- `pnpm test` — 20/20 unit tests pass
- `pnpm exec playwright test` (repo `tests/e2e`, Chromium 143) — **62/62 pass**
- Screenshot harness (mocked `/v1/*`, real app code): **no console errors,
  runtime errors or horizontal overflow** at 360×800, 390×844 and 412×915
- Computed-style probes confirm the layer lands in both themes (radius scale,
  shadow rings, easing token, modal pop) while the pinned font weights still
  resolve to 700/700/800/800/800/600

## Before & after (390×844, deviceScaleFactor 2)

Shots below are viewport captures of the same mocked data. Full sets at
360×800 and 412×915 were captured and checked as well; only the 390px pairs
are committed to keep the diff lean.

| Screen | Before | After |
| --- | --- | --- |
| **Welcome** — sign-in | <img src="screenshots/before/01-welcome.png" width="270"> | <img src="screenshots/after/01-welcome.png" width="270"> |
| **Welcome error** | <img src="screenshots/before/01-welcome-error.png" width="270"> | <img src="screenshots/after/01-welcome-error.png" width="270"> |
| **Splash** — session gate | <img src="screenshots/before/01-splash.png" width="270"> | <img src="screenshots/after/01-splash.png" width="270"> |
| **Dashboard** | <img src="screenshots/before/02-dashboard.png" width="270"> | <img src="screenshots/after/02-dashboard.png" width="270"> |
| **Dashboard loading** | <img src="screenshots/before/02-dashboard-loading.png" width="270"> | <img src="screenshots/after/02-dashboard-loading.png" width="270"> |
| **Dashboard unlinked** | <img src="screenshots/before/02-dashboard-unlinked.png" width="270"> | <img src="screenshots/after/02-dashboard-unlinked.png" width="270"> |
| **Dashboard error** | <img src="screenshots/before/02-dashboard-error.png" width="270"> | <img src="screenshots/after/02-dashboard-error.png" width="270"> |
| **Profile** | <img src="screenshots/before/03-faceit-profile.png" width="270"> | <img src="screenshots/after/03-faceit-profile.png" width="270"> |
| **Matches** | <img src="screenshots/before/04-matches.png" width="270"> | <img src="screenshots/after/04-matches.png" width="270"> |
| **Matches empty** | <img src="screenshots/before/04-matches-empty.png" width="270"> | <img src="screenshots/after/04-matches-empty.png" width="270"> |
| **Match details** | <img src="screenshots/before/05-match-details.png" width="270"> | <img src="screenshots/after/05-match-details.png" width="270"> |
| **Stats** | <img src="screenshots/before/06-stats.png" width="270"> | <img src="screenshots/after/06-stats.png" width="270"> |
| **Catalog** | <img src="screenshots/before/07-catalog.png" width="270"> | <img src="screenshots/after/07-catalog.png" width="270"> |
| **Catalog render preview** | <img src="screenshots/before/07-catalog-preview.png" width="270"> | <img src="screenshots/after/07-catalog-preview.png" width="270"> |
| **Bottom navigation** | <img src="screenshots/before/08-bottom-nav.png" width="270"> | <img src="screenshots/after/08-bottom-nav.png" width="270"> |
| **Notifications** | <img src="screenshots/before/09-notifications.png" width="270"> | <img src="screenshots/after/09-notifications.png" width="270"> |
| **Dashboard (light theme)** | <img src="screenshots/before/10-dashboard-light.png" width="270"> | <img src="screenshots/after/10-dashboard-light.png" width="270"> |

## What visibly changed

- **Depth model**: every card, row and panel now sits on a hairline ring +
  soft lift instead of ad-hoc shadows; the rating card keeps its banner
  identity but reads as one deliberate focal surface.
- **Radius scale**: 6/10/14/18/22px applied concentrically (modal 22 → its
  image 14, rows 10 with 6px thumbs, nav 18 with 10px items).
- **Controls**: segmented filters and theme switcher are raised tracks with a
  lifted active pill; the search field gains a focus ring in the accent;
  primary buttons sit at 44px+ with press-scale feedback.
- **Lists**: match rows carry the win/loss accent on the left edge with a
  quieter body; catalog rows lift on press; notifications show unread state
  as an accent ring.
- **Motion**: cards and rows rise in with a short stagger, the render modal
  pops in place, toasts slide 12px — all transform/opacity, all under 260ms,
  all gone under reduced motion.
- **Accessibility**: the render modal traps Tab, focuses its close button on
  open and returns focus to the row that opened it.

## Data honesty (unchanged)

No estimates or fabricated numbers were added: per-match ELO change and round
timeline stay "unavailable", catalog items stay "not your Steam inventory"
with "No price source", missing stats stay "—", and K/R stays blank where the
backend provides no value.
