# Phase 03.2 — Market UI implementation

## Status and scope

Implemented the mobile-first `/market` screen on branch `arena/b45d16f3-cs2-companion`.

- **Base commit:** `a7229e992803d9e7f19e5544b5d43544d86c3422` (the branch's `main` base).
- **Scope:** Market UI, its Pinia store, the existing backend Market contracts, isolated tests, screenshots, and delivery documentation.
- **Not in scope:** provider activation, trading actions, persistent provider-data storage, watchlists, price alerts, rarity inference, external skin-image scraping, or changes to the approved bottom navigation.
- The final commit SHA, Draft PR URL, and CI result are assigned after this document is committed. They are recorded in the PR and the delivery response; a commit cannot contain its own final SHA.

The screen is read-only. It uses the existing backend Market API and the shared TypeScript contracts; it does not call Skinport, Steam Inventory, or any other provider directly.

## Design-skill discovery and design-system use

A search of the repository, `/home/user`, `/tmp`, `/opt`, and visible `SKILL.md` locations found no project-owned skill for **UI UX Pro Max**, **Design System**, **UI Styling**, **Impeccable**, or **Refero Design**. The search did find third-party package skills under `node_modules` (for example `nostics`, `dotenv`, `fast-npm-meta`, and `@unhead/vue`); those are dependency documentation, not installed project design skills, and were not used to make design decisions.

Accordingly, no named external design skill is claimed as used. The implementation instead reuses the approved design system already present in the checkout:

- self-hosted **Barlow Condensed** typography and the existing type scale;
- dark charcoal/navy surfaces, warm amber accents, and existing light/dark tokens;
- the existing mobile shell, safe-area behavior, bottom navigation, and native-feeling interactions;
- additive Market tokens only in `packages/ui/tokens.css` and `apps/mobile/app/assets/market.css`.

Home, dashboard, Profile, Match History, Inventory, FACEIT, Detector, and Notification Center were not redesigned. The five approved bottom tabs are unchanged. The only navigation addition is a **Market prices** link in the existing Inventory catalog at `apps/mobile/app/pages/inventory/catalog.vue`, pointing to `/market`.

## Screens and components

### Screen

- `apps/mobile/app/pages/market/index.vue` — authenticated/protected `/market` route, capability states, search, local filters/sorting, grid/list layouts, bounded pagination, details deep links, refresh/retry, and responsive layout.

### Reusable Market components

- `MarketSkinImage.vue` — lazy-loading, stable-aspect-ratio image hook with an intentional typographic/geometric fallback. Production callers do not authorize an external source.
- `MarketPrice.vue` — integer-minor-unit money formatting and explicit unavailable/ambiguous states.
- `MarketSkinCard.vue` — grid/list card with verified metadata, status, quantity, and an accessible name derived from its visible content.
- `MarketSearchBar.vue` — 250 ms debounced search and accessible labeling.
- `MarketStatePanel.vue` — complete capability, loading, empty, and error states.
- `MarketFilterSheet.vue` — native dialog for verified exterior, StatTrak, Souvenir, weapon, and minor-unit price-range filters.
- `MarketSortSheet.vue` — native dialog for catalog order and verified local price/name/quantity ordering.
- `MarketVariantPicker.vue` — selection only among variants actually returned by the API.
- `MarketSkinDetails.vue` — bottom-sheet details, listing prices, rolling sales aggregates, safe external links, and keyboard focus management.

Supporting files are `apps/mobile/app/assets/market.css`, `apps/mobile/app/utils/market.ts`, and `apps/mobile/app/stores/market.ts`.

## Contract and API integration

The implementation uses the existing contracts in `packages/types/index.ts`, including `MarketCapabilities`, `MarketCatalog`, `MarketPricePoint`, `MarketSalesHistory`, and `MarketBatchResponse`.

Only these backend routes are used:

| Route | Use |
| --- | --- |
| `GET /v1/market/capabilities` | Public capability/policy gate; never treated as price data. |
| `GET /v1/market/catalog` | Authenticated catalog search and bounded pages. |
| `GET /v1/market/items/{skin_key}` | Authenticated exact-item/details lookup. |
| `POST /v1/market/prices/batch` | One bounded visible-price reconciliation on explicit refresh. |
| `GET /v1/market/items/{skin_key}/sales` | Authenticated rolling 24h/7d/30d/90d aggregates. |

`packages/api-client/index.ts` now accepts an optional caller `AbortSignal` and distinguishes caller cancellation from timeout. `apps/mobile/app/stores/companion.ts` exposes a 25-second Market API with the existing session epoch/CSRF handling. `apps/mobile/app/utils/session.ts` protects `/market` like the other authenticated screens.

No backend route or shared contract was changed. All four provider flags remain false in `.env.example` and the backend defaults:

- `MARKET_PRICING_PROVIDER_ENABLED=false`
- `MARKET_PRICING_PROVIDER_AUTHORIZED=false`
- `STEAM_INVENTORY_PROVIDER_ENABLED=false`
- `STEAM_INVENTORY_PROVIDER_AUTHORIZED=false`

### Capability gate

Prices and sales are requested only when the session is authenticated and the capability state is usable. The client fails closed for `disabled`, `unauthorized`, `misconfigured`, missing decoder, unsupported currency configuration, and a non-persistent limiter. An active capability also requires the expected memory-only storage policy. Capabilities refresh failure discards the old gate and provider values rather than requesting with stale authorization.

## Data, search, pagination, and session behavior

- Search is debounced by **250 ms**, limited to **120 characters**, and sent to the catalog endpoint.
- Catalog pages contain **20 items**; the client retains at most **5 pages**. Batch refresh is capped at **100 keys**. The exact-item key bound matches the backend's **282-character** maximum.
- Server search covers the catalog. Filters and sorting apply only to loaded results and are labeled as such; the UI does not claim global sorting or trigger unbounded prefetching.
- Filters use only verified `weapon`, `exterior`, `isStatTrak`, `isSouvenir`, and minor-unit listing-price fields. There is no rarity or comprehensive category filter.
- Money is formatted from integer minor units. `null` or malformed values render as unavailable, never as zero.
- Sales are rolling **24h/7d/30d/90d aggregates**, not a historical chart.
- Missing prices, stale values, unavailable values, empty results, rate limits, and provider errors have distinct states. A rate-limit countdown cannot be bypassed by a new search or clear action.
- The Pinia store keeps provider values in memory only. Generation guards, abort controllers, exact-key/currency checks, and session checks prevent late responses from replacing newer state.
- Logout, route unmount, and account switches abort pending work and clear details/provider state. The browser tests verify that Alice's late response cannot overwrite Bob's state and that no Market price keys are persisted.
- Variant selection never substitutes a generic family quote for an unverified phase. Deep links fetch the exact item and sales rather than manufacturing a placeholder point.

## Image, rarity, and external-link limitations

`MarketPricePoint` has **no `imageUrl` and no `rarity` field**. The UI therefore does not invent artwork, rarity, provider metadata, or rarity colors. No external skin imagery is scraped or hotlinked.

`MarketSkinImage.vue` is the reusable future hook: it supports lazy loading, a stable aspect ratio, and graceful fallback. An image is rendered only when an explicit authorized source and host allowlist are supplied; the current Market callers use the intentional fallback.

External item/market links are rendered only after HTTPS and host/path validation. There are no purchase, sell, watchlist, alert, or trading automation actions.

## Responsive, theme, and accessibility verification

The existing `tests/e2e/ui-audit.spec.ts` harness now includes Market captures and safe-area assertions. The Market browser suite additionally checks:

- 320, 360, 390, 430, and 768 px layouts with no horizontal page overflow;
- 44 px minimum visible targets, keyboard focus, dialog focus containment, Escape handling, and focus return;
- dark/light parity, safe-area insets, reduced motion, and semantic labels;
- supplemental axe-core 4.14.1 scans of catalog and details in both themes, with **zero violations** after the card accessible-name correction.

The card label correction removed a custom `aria-label` override so visible card content forms the accessible name. This was found by the supplemental scan and is covered by the final browser run.

### Rendered screenshot evidence

All screenshots below were produced by real Playwright rendering, not by generating imagery. They use isolated, explicitly labeled **non-production fixture** responses (`non-production-fixture`); they are not production prices or authorization.

- Dark catalog: `artifacts/market-active-390.png`
- Light catalog: `artifacts/market-light-390.png`
- Details: `artifacts/market-details.png`
- Rolling sales: `artifacts/market-sales.png`
- Responsive captures: `artifacts/market-320.png`, `artifacts/market-360.png`, `artifacts/market-390.png`, `artifacts/market-430.png`, `artifacts/market-768.png`
- Other states: `artifacts/market-list.png`, `artifacts/market-rate-limited.png`, `artifacts/market-disabled.png`, `artifacts/market-unauthorized.png`, `artifacts/market-misconfigured.png`, `artifacts/market-decoder-missing.png`, `artifacts/market-limiter-unavailable.png`
- Existing UI-audit captures: `artifacts/ui-audit/current/390/market.png`, `artifacts/ui-audit/current/390/market-light.png`, and `artifacts/ui-audit/current/390/market-details.png`

`artifacts/` is intentionally ignored by Git and is uploaded by the existing CI workflow as `ui-check-artifacts`.

## Verification evidence

Final local results:

| Check | Result |
| --- | --- |
| `pnpm typecheck` | Passed for all workspace packages |
| `pnpm lint` | Passed |
| `pnpm test` | **49/49 passed** |
| `node --test tests/market.test.ts` | **9/9 passed** |
| `pnpm build` | Passed for mobile and website; `/market` prerendered |
| Full Playwright suite | **140/140 passed** |
| Market Playwright spec | **23/23 passed** (included in the full run) |
| Existing UI audit | **5/5 passed** (included in the full run) |
| Backend Python compilation | Passed |
| OpenAPI + Market backend selection | **152 passed, 1 skipped** |
| Full backend `pytest -q` | **547 passed, 23 skipped** |
| Supplemental axe scan | **0 violations** for catalog/details in dark and light themes |

The full browser run used a temporary, test-only Chromium fallback because the sandbox's standard browser download failed with TLS `ECONNRESET`. The fallback and its configuration were not added to the application or committed. CI uses the repository's normal Playwright installation command.

`tests/e2e/hardening.spec.ts` received a four-line test-harness correction: an intentionally pending `page.evaluate` now handles the expected context-destruction rejection when the test navigates away. Its write assertions are unchanged; both affected hardening tests pass in the final **140/140** run.

## Performance findings

- The final mobile production build emitted the Market stylesheet at **21.43 kB (4.42 kB gzip)**.
- Images are lazy by default and have stable dimensions; the current fallback avoids external image requests entirely.
- Catalog caching is bounded to five in-memory pages, and batch refresh is bounded to 100 keys. There is no infinite-scroll request loop or persistent price cache.
- No Lighthouse performance score was measured in this sandbox, so no performance score is claimed.

## Changed files

### Market implementation

- `apps/mobile/app/pages/market/index.vue`
- `apps/mobile/app/assets/market.css`
- `apps/mobile/app/stores/market.ts`
- `apps/mobile/app/utils/market.ts`
- `apps/mobile/app/components/Market{SkinImage,Price,SkinCard,SearchBar,StatePanel,FilterSheet,SortSheet,VariantPicker,SkinDetails}.vue`

### Integration

- `apps/mobile/app/pages/inventory/catalog.vue`
- `apps/mobile/app/stores/companion.ts`
- `apps/mobile/app/utils/session.ts`
- `packages/api-client/index.ts`
- `packages/ui/tokens.css`

### Tests and documentation

- `tests/market.test.ts`
- `tests/e2e/market.spec.ts`
- `tests/e2e/support/market.ts`
- `tests/e2e/ui-audit.spec.ts`
- `tests/e2e/hardening.spec.ts` (test-harness rejection handling only)
- `docs/PHASE03_2_MARKET_UI_IMPLEMENTATION.md`

## Blockers and owner review

- Live provider pricing is intentionally unavailable while the four provider flags remain false. The UI's active/data states are verified with isolated automated fixtures, not production provider data.
- No production demo mode or direct provider integration was added.
- The owner should visually review the Market UI and approve it before merge. This branch is delivered as a **Draft PR**; do not merge until that review is complete.
- CI status and the final head SHA are reported in the PR/delivery response after the checks finish.

## Local preview and reproduction

From the repository root:

```bash
pnpm install --frozen-lockfile
pnpm dev:mobile:lan
```

Open `http://localhost:3000/market` with an authenticated session. The sandbox preview host checked during delivery was `https://3000-i11bnwttnrfw3obct7tl3.e2b.app/market` (HTTP 200 for the app shell); `/market` requires the normal Steam session and does not invent one.

For the standard checks:

```bash
pnpm typecheck
pnpm lint
pnpm test
pnpm build
pnpm exec playwright install --with-deps chromium
pnpm exec playwright test
```

Backend checks, from `backend/` with the locked dependencies installed:

```bash
python -m compileall -q app alembic tests
pytest -q tests/test_openapi_contract.py
pytest -q
```
