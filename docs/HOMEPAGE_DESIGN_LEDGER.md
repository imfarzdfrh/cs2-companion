# Homepage Design Ledger — Premium Competitive Dashboard

Reference direction and decision record for the CS2 Companion home screen redesign.
Created before implementation per the approved redesign brief (Phase 3).

## Reference direction

Grounded in the bundled offline references of the **refero-design** skill (Refero MCP is
unavailable in this environment — no live research was performed or fabricated):

- `refero-design/references/anti-ai-slop.md` — avoid indigo/violet defaults, cards-everywhere,
  decorative one-word headline treatments, glassmorphism, glow spam. Cards only when the
  container is an interaction; otherwise use sections, dividers and media blocks.
- `refero-design/references/craft-details.md` — `:focus-visible` (never bare `:focus`),
  honest focus states, compact touch-friendly controls.
- `refero-design/references/typography.md` / `motion.md` — type hierarchy through scale and
  weight, motion that communicates rather than decorates.

External inspiration named by the brief: FACEIT, Leetify, Steam, professional competitive
gaming dashboards — direction only, no interface copied. The existing approved mobile
identity (Barlow Condensed, deep charcoal, amber accents, tactical/metallic details) is
the base; this is a refinement of it, not a replacement.

## Data honesty rules (non-negotiable)

- Only fields the API actually returns are rendered: `kd`, `winRate`, `hs`, `elo`, `level`,
  `matches`, `streak` (`/v1/stats`), `result`/`score`/`map`/`date` (`/v1/matches`), and
  `elo`/`date` snapshots (`/v1/snapshots?days=30` — already consumed by the Stats page).
- No ELO chart is fabricated: the progression sparkline plots real saved snapshots only.
- No demo/sample content, no invented connection status. The static companion callout keeps
  its honest copy and link.
- Missing values render as `—` (existing convention), never as a plausible number.

## Decisions

| # | Decision | Rationale |
|---|----------|-----------|
| D1 | Keep `RankDisplay` as the shared FACEIT rating component; fix it in place (remove `LEVEL` label + `⌃` arrow) instead of forking a homepage copy. | Single source of truth; Stats page keeps visual parity; test selectors (`.rank-value strong`, `.rank-level strong`, `.rank-segments .filled`) stay stable on both pages. |
| D2 | Add FACEIT level tier colors at component level: L1 white `#f4f6f9`, L2–3 green `#5cc96d`, L4–7 yellow `#f5c84f`, L8–10 red `#f26a60`. Applied to the level number, emblem ring, scale segments and scale readout. | Brief requirement; identical on Home and Stats so the meaning never changes between screens. Card chrome stays amber (brand), tier color carries level identity only. |
| D3 | Scale readout simplified to `1 · n / 10 · 10`; the emblem number gets `role="img"` + `FACEIT level n` accessible name. | Removes the unnecessary LEVEL labelling while keeping the information and screen-reader context. |
| D4 | Performance metrics become one divided instrument strip (hairline separators, gold top tick) instead of three floating cards. | Anti-slop: cards-removed-where-not-interactive; denser, more "dashboard instrument" than generic card grid. Cell classes (`.stat-grid > .stat-card`) unchanged so existing tests and typography tokens keep applying. |
| D5 | Add a `MATCHES` / `WIN STREAK` meta row under the metrics when the API returns those fields. | Real, supported fields that were displayed nowhere on Home; increases data density without invention. |
| D6 | New "ELO progression" section: 30-day sparkline from `/v1/snapshots`, delta chip, first/last date, honest empty/single-point/error states. Loaded only after a successful stats response. | The brief lists ELO progression as a homepage component; the endpoint is real and already used by Stats. Gating on stats success keeps session handling and section error-counts predictable. |
| D7 | Sparkline is a small homepage-local component (`EloSparkline.vue`); Stats page chart untouched. | Scope: redesign Home only, no changes to other pages. |
| D8 | Recent matches gain a compact `FORM` strip (W/L pills) derived from real `match.result` values, placed outside `.match-list`. | Classic competitive-dashboard signal, 100% real data; outside the list so existing staggered row animations (`:nth-child`) keep their indices. |
| D9 | Match rows: score inherits win/loss color via `:has(.win/.loss)` scoped to `.dashboard`, plus a subtle `:active` press state. | Visual clarity of results without touching the shared `MatchRow` component. |
| D10 | Section headings get a 3px gold tick (`.dashboard-section h2::before`, empty `content`). | Recurring metallic motif shared with rank card, perf strip and ELO panel; empty content keeps accessible names intact for `getByRole('heading')`. |
| D11 | Player identity: gold diamond before the kicker, gold edge on the avatar frame. Hierarchy (avatar → kicker → name → chevron) unchanged. | Refinement, not restructuring; `.player-intro` contract used by avatar tests preserved. |
| D12 | All new styles are namespaced `.dashboard` (Home-only class) or attached to shared components with no layout change elsewhere. `tactical.css` `.rank-display` base and bottom-nav rules untouched apart from tier additions. | Scope rule: no global changes leaking to other screens. |
| D13 | Motion: keep existing staggered `content-rise` entrances (already reduced-motion guarded), add only `:active` press feedback and link transitions; extend the reduced-motion block. | Purposeful motion only; `prefers-reduced-motion` honored everywhere. |
| D14 | Loading/error/empty states keep the existing `AsyncState` + `FaceitEmpty` pattern; the ELO widget uses inline skeleton / honest message / "Retry" (distinct from section-level "Try again"). | Preserves per-section independence and the exact error semantics the E2E suite asserts. |
| D15 | Bottom navigation, header, catalog promo structure, companion callout: preserved as-is (promo only gains the gold tick motif). | Brief: preserve approved navigation; connection-status callout must not become a fake live indicator. |
| D16 | Type: no font-weight/size overrides on token-owned elements (`.player-identity h1`, `.stat-card strong`, `.rank-level strong`, `.rank-value strong`, `.match-result b`, `.bottom-nav a`). | `typography.css` tokens load last and are asserted by the typography E2E test. |

## Skills used

1. **refero-design** — primary: offline craft references (anti-slop, craft details,
   typography, motion) reviewed before implementation; owns the visual direction.
2. **ui-ux-pro-max** — supplementary: Nuxt/mobile layout and usability patterns
   (section rhythm, touch targets, state design).
3. **design-system / brand / ui-styling** — existing token pipeline respected; no new
   competing token source introduced.
4. **impeccable** — written principles only (no native engine): post-implementation
   critique checklist applied in review (hierarchy, typography, color, spacing,
   component quality, accessibility, motion, generic-pattern scan).
