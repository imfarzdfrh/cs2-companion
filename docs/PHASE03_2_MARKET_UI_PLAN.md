# Phase 03.2 — Premium Market UI: implementation plan (not implemented)

**Status:** plan only. No UI code exists for the market surface; nothing in this
document has been built.
**Depends on:** `docs/PHASE03_1_MARKET_PRICING.md` §9 (contract, limits, states).
**Blocked on owner approval** for: enabling a provider, any real price display,
and any real skin imagery (§3).
**Must not touch:** Steam auth, FACEIT, Detector, Notification Center, Home
dashboard, Inventory screens, the approved bottom navigation, Barlow Condensed,
the amber/navy palette, dark/light themes.

---

## 1. Scope

A premium skin market surface for the mobile app, built against the
already-published `/v1/market/*` contract:

- browse the catalog with real pagination, search, filters and sorting
- premium skin cards with rarity treatment and restrained motion
- a details bottom sheet with listing prices and rolling sales aggregates
- honest empty/disabled/stale/error states that never fabricate a price
- dark **and** light theme parity, 44 px targets, reduced-motion support

Out of scope: trading, purchasing, watchlists with price alerts, charts of
individual sales (the provider only publishes rolling aggregates), push
notifications for price changes, and any client-side call to a provider.

---

## 2. Design language (fixed, from the approved system)

| Element | Source of truth | Rule |
|---|---|---|
| Typeface | `packages/ui/fonts`, `packages/ui/typography.css` | Barlow Condensed only, weights **400–800**, self-hosted `woff2`, `font-display: swap`. Skin names 500–600, prices 600–700 with `font-variant-numeric: tabular-nums`, kickers 700 at 10 px / 1.5 px tracking |
| Accent / surfaces | `packages/ui/tokens.css` (`--cs2-amber: #f2a633`, `--cs2-blue`, `--cs2-gold`, `--cs2-focus`, `--cs2-touch-target: 44px`) and `app/assets/tactical.css` (`--bg`, `--surface`, `--panel`, `--text`, `--muted`, `--border`) | No ad-hoc hex values. Market tokens are added to `tokens.css`, never inlined |
| Themes | `:root` (dark navy) + `:root[data-theme='light']` | Every new surface ships both palettes in the same commit; a market-only theme variable is a review blocker |
| Motion | `prefers-reduced-motion` blocks already in `inventory.css` / `bottom-nav.css` | Restrained by default, zero motion under reduced-motion |
| Shared components | `InventoryCard.vue`, `InventoryImage.vue`, `InventoryDetails.vue` | Reuse the patterns (`--rarity` custom property, `<dialog>` bottom sheet, safe URL helper) instead of inventing parallel ones |

**New tokens** (additive, no renames): `--market-card-radius`, `--market-rarity-glow` (dark alpha ≤ 0.12, light ≤ 0.08), `--market-price-size`, `--market-sheet-max-height`, `--market-skeleton-shimmer` (used only when motion is allowed).

---

## 3. Imagery: "real authorized skin imagery" needs a decision first

The current contract has **no image field** — `MarketPricePoint` carries
`itemPage`/`marketPage` (validated `https://skinport.com/...`) but no artwork.
That is deliberate: forwarding a provider image URL is the same redistribution
question as forwarding prices.

Three tiers, in order of preference:

1. **v1 — no artwork (default, ships disabled).** Cards are typographic and
   geometric: rarity-tinted edge, weapon/exterior kicker, name, price. This is
   fully buildable with today's contract and looks intentional rather than
   broken (see `InventoryImage.vue`'s "No image" state for the tone).
2. **Provider artwork, if the authorization covers it.** Add an optional
   `imageUrl` to `MarketPricePoint` **and** `capabilities`; validate it in the
   backend adapter against an explicit host allowlist (same helper style as
   `_safe_external_url`), never pass through arbitrary provider strings. The
   client then uses a `MarketSkinImage` wrapper that mirrors `InventoryImage`:
   fixed 4:3 box, `loading="lazy"`, `decoding="async"`,
   `referrerpolicy="no-referrer"`, and a graceful fallback to tier 1.
3. **Self-hosted artwork, if a licence is bought.** A licensed asset pipeline
   (icon by `market_hash_name` → asset ID) with the same fallback. Highest
   quality, needs budget and storage — explicitly not assumed.

**Not allowed at any tier:** scraping or hotlinking Steam Community CDN images
in production without a licence/terms check, deriving artwork from a third
party, or showing a placeholder that implies a specific skin's appearance.

---

## 4. Data contract the UI is built against

| Endpoint | Use |
|---|---|
| `GET /v1/market/capabilities` (public) | Gate the whole surface. `state`: `active` \| `disabled` \| `unauthorized` \| `misconfigured`; also `defaultCurrency`, single-entry `supportedCurrencies`, `catalogRefreshSeconds`, `salesRefreshSeconds`, `maxStaleSeconds`, `storageMode: "memory"`, `limiterMode`, `decoderAvailable`, `note` |
| `GET /v1/market/catalog?currency&page&page_size&search` | Paged catalog (`page ≤ 500`, `page_size ≤ 100`, `search ≤ 120` chars) |
| `GET /v1/market/items/{skin_key}` | Single price point (used by the details sheet when opened from a deep link) |
| `POST /v1/market/prices/batch` | One call for a visible page (≤ 100 canonical keys) |
| `GET /v1/market/items/{skin_key}/sales` | Rolling 24h/7d/30d/90d aggregates (`isAggregatedOnly: true`, always) |

Client-facing rules that come straight from §9 of the backend document:

- **One enabled currency.** If `supportedCurrencies.length !== 1` the state is
  `misconfigured` and the surface shows the configuration panel — no currency
  switcher in this phase.
- **`limiterMode` is displayed in diagnostics only.** `memory` while
  `state === "active"` is a contradiction the UI reports as an error state.
- **Money is integer minor units** (`…Minor`), `null` when the provider did not
  send it. Rendering: `Intl.NumberFormat(locale, { style: 'currency',
  currency }).format(minor / 100)` — never `parseFloat` of a provider string,
  never a float round-trip, `null` renders `—`.
- **`status`** is `fresh` \| `stale` \| `unavailable`. `stale` is a first-class
  badge carrying `lastSyncAt`; `unavailable` means "the provider has no price
  for this key", never "0".
- **`variantAmbiguous`** (bare Doppler/gem family) must show the variant picker
  built from sibling keys; it must never render a generic price as that phase's.
- **`isAggregatedOnly`** is always true: the sales block is a table of rolling
  aggregates with the period labels, not a line chart.

---

## 5. Work breakdown

### 5.1 Pure logic (unit-testable, no DOM)

`app/utils/market.ts`

- `formatMinorUnits(minor: number | null, currency: string, locale): string`
- `marketStateCopy(capabilities): { tone, title, body, action }` — one table for
  `disabled` / `unauthorized` / `misconfigured` (currency vs provider) /
  `decoder_missing` / `active`
- `errorCopy(code, retryAfter)` — `provider_rate_limited`, `provider_pacing`,
  `api_rate_limited`, `limiter_unavailable`, `provider_timeout`,
  `provider_unavailable`, `unsupported_currency`, `invalid_skin_key`,
  `payload_too_large`, `invalid_request`
- `applyFilters(items, filters)` and `sortItems(items, sort)` — pure, memoized
  by input identity
- `skinKeyParts(key)` → `{ name, variant }`, `phaseLabel(variant)`
- `wearLabel`, `stattrak/souvenir` badge flags — derived from the key only, no
  guessing from the name

### 5.2 State

`app/stores/market.ts` (Pinia, same conventions as the existing stores)

- `capabilities` (cached per app session; refetched on focus, not on a timer)
- `query { search, page, pageSize, filters, sort }`
- `pages: Map<number, MarketPricePoint[]>`, `total`, `status`
- `AbortController` per in-flight request; abort on filter change/unmount
- no price persistence in `localStorage`; nothing is written that could be shown
  after the provider is switched off

### 5.3 Components

| Component | Responsibility |
|---|---|
| `pages/market/index.vue` | Skins tab: search bar, filter/sort buttons, result count (`aria-live="polite"`), grid/list, pagination, state panels |
| `MarketSkinCard.vue` | Premium card: 4:3 stage, rarity edge + restrained glow, StatTrak™/Souvenir badges, exterior, price with tabular numerals, `stale` clock, keyboard-openable |
| `MarketSkinImage.vue` | Tier 1 fallback + tier 2 artwork when authorized (mirrors `InventoryImage`), fixed box to prevent layout shift |
| `MarketPrice.vue` | Minor-unit formatting, currency, `—` for `null`, stale glyph, optional compare-to-median line (only from data the API returns) |
| `MarketSearchBar.vue` | 250 ms debounce, clear button, `maxlength=120`, IME-safe |
| `MarketFilterSheet.vue` | Bottom sheet: category, exterior, StatTrak™/Souvenir, price range (minor units), rarity; applies as chips |
| `MarketSortSheet.vue` | Price ↑/↓, name, quantity; reflects current sort |
| `MarketSkinDetails.vue` | Native `<dialog>` sheet: sticky header (name, rarity, price), listing min/median/suggested, quantity, aggregate sales table, source timestamps, `item_page`/`market_page` links only when the API returns validated URLs (external via `Browser.open`, `rel="noopener noreferrer"`) |
| `MarketVariantPicker.vue` | Phase/gem chips for `variantAmbiguous` keys; each chip refetches `/items/{key}` |
| `MarketStatePanel.vue` | Full-surface honest states: disabled, unauthorized, misconfigured, decoder missing, empty search, first-load failure with retry |

### 5.4 Styles

`app/assets/market.css`: card grid (2 columns ≥ 360 px, 1 column below), stage
gradient using `--rarity`, skeleton shimmer (motion-gated), sheet geometry
`max(60vh, 420px)`, light-theme overrides, `content-visibility: auto` on card
bodies, focus-visible rings from `--cs2-focus`.

### 5.5 Navigation

The approved bottom navigation is **unchanged** in this phase. Entry points:
a card on Home ("Skins") and a direct route `/market`. Extending the bottom
navigation needs explicit approval and a separate navigation audit — flagged
here so it is not smuggled in with the market work.

---

## 6. Interaction specification

- **Search**: debounce 250 ms → reset to page 1 → single `catalog` request.
  Empty result → `empty search` panel with the query echoed, never a spinner
  that never resolves.
- **Filters/sort**: applied client-side over the fetched page *plus* the
  server's `search`; when filters are active and the visible page is
  filtered below a threshold (e.g. < 20 items) the store prefetches the next
  page up to `page ≤ 5` and stops, so a filter can never trigger an unbounded
  fan-out of requests.
- **Pagination**: "Load more" button (no infinite scroll) so the 50 000-item
  ceiling stays a deliberate act; `total` comes from the server response.
- **Details sheet**: 250 ms slide-up (motion-gated), focus trap by the native
  `<dialog>`, Escape/backdrop close, focus returns to the card, sticky price
  header while scrolling, sales table scrolls internally.
- **Refresh**: a manual pull-to-refresh (throttled to `catalogRefreshSeconds`
  via the server's `provider_pacing` handling) — no polling loop, because the
  provider budget is shared by every user of the deployment.
- **Rate limiting**: `provider_rate_limited` / `api_rate_limited` render an
  inline countdown from `retryAfter` and disable the refresh affordance —
  never a silent retry storm.

---

## 7. Rarity effects (restrained by construction)

- 1 px inner border tinted from `--rarity`, a 12 %-alpha radial glow behind the
  weapon silhouette (8 % in light theme), no particles, no blur above 8 px.
- One transition per card (`transform: translateY(-2px)` on press-release),
  120–160 ms, `ease-out`; disabled entirely under `prefers-reduced-motion`.
- Rarity is never signalled by colour alone: the rarity name is in the card
  copy and in the sheet facts table.
- No animated gradients on scroll, no per-frame JS; effects must stay inside
  the 60 fps budget on a mid-range Android device (measured with the existing
  Playwright UI-audit harness in devtools throttling mode).

---

## 8. Accessibility and theming checklist

- 44 × 44 px minimum targets; card is a single `<button>` with `aria-haspopup="dialog"`.
- Visible focus ring (`--cs2-focus`) in both themes; sheet returns focus to the opener.
- `role="alert"` for errors, `aria-live="polite"` for result counts and refresh outcomes.
- Contrast: 4.5:1 for text, 3:1 for the rarity edge (checked in both themes).
- Safe-area insets respected (`env(safe-area-inset-bottom)`), no horizontal scroll at 320 px.
- Skeleton geometry matches the loaded card to avoid layout shift.

---

## 9. Test plan

| Layer | What is covered |
|---|---|
| Vitest (unit) | `formatMinorUnits` (null, 0, round, large BIGINT-safe values), `marketStateCopy` for all five states, `errorCopy` for every disclosed code, filter/sort purity, `skinKeyParts`, phase labels, "no generic price for an ambiguous family" |
| Playwright (component/E2E, mocked API) | one spec per state: active grid, stale badge, unavailable price, disabled, unauthorized, misconfigured (single-currency), decoder missing, rate limited with countdown, empty search, details sheet with aggregate table, variant picker, light theme, 320 px, reduced motion |
| Accessibility checks | axe pass on the market tab and the sheet; tab order through card → sheet → close; focus return asserted |
| UI audit artifacts | extend the existing `ui-audit.spec.ts` screenshot set with the market tab (dark + light) so regressions are visible in CI artifacts |

All fixtures are static JSON — **no live provider request in any test**, and no
test asserts a price that did not come from a fixture.

---

## 10. Delivery milestones

1. **M1 — shell + states (safe now).** Route, store, `MarketStatePanel`, search
   bar, cards in tier-1 (no artwork), money formatting, disabled/unauthorized
   states. Buildable and shippable today with both flags `false`.
2. **M2 — browsing.** Pagination, filters, sorting, skeletons, empty/error
   states, Playwright state matrix.
3. **M3 — details.** Bottom sheet, aggregate sales table, variant picker,
   external links (validated URLs only), stale timestamps.
4. **M4 — polish.** Rarity treatment, motion budget, light-theme parity, UI
   audit screenshots, performance pass.

Milestones 1–4 are all implementable with the provider **disabled** (fixtures in
tests, honest panels in the app). Showing real prices, and any tier-2 artwork,
requires the owner's authorization decision from
`PHASE03_1_MARKET_PRICING.md` §6 — not a code change.

---

## 11. How the design skills are used

UI UX Pro Max and the installed design skills are used as **review inputs**, not
as generators of a new visual language:

- an audit pass of the three card variants (tier-1 typographic, rarity-edge,
  rarity-glow) against `tokens.css` / `typography.css` before code;
- a typographic-scale check that the market surface uses only the approved
  Barlow Condensed weights and the existing size ramp;
- a motion budget review (one transition per card, 120–160 ms) and a
  reduced-motion pass;
- a state-coverage review against §9's table, so "premium" never means
  "hides the fact that data is missing".

Any recommendation that conflicts with the approved palette, typography or
navigation is rejected by default — those are owner-approved constraints.

---

## 12. Definition of done

- Every state in §9 has a test and a screenshot in CI artifacts.
- No component contains a raw hex colour, a raw font size outside the ramp, or a
  non-token radius.
- Money is rendered from integer minor units only; `null` never becomes `0`.
- No request is made while `state !== "active"`, and the disabled surface is
  complete and calm.
- 60 fps interactions on a mid-range Android profile; no layout shift on image
  or price load.
- The approved navigation, Home, Inventory, FACEIT, Detector and Notification
  Center are byte-for-byte unchanged (Playwright already protects them).
