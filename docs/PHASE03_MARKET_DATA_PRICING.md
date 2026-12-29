# CS2 Companion — Phase 03: Skin Market Data & Pricing Engine

**Status:** Research & architecture only — **no live providers activated, no market data fabricated, no trading automation implemented, `main` untouched.**  
**Branch:** `arena/044527d9-cs2-companion`  
**Base commit (`main`):** `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376` (merged PR #23 — `arena/inventory-phase02-hardening`)  
**Research date:** 2026-12-28

---

## 1. Repository Audit

- **Base SHA verified:** `git rev-parse HEAD` = `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376` (`Merge pull request #23`).
- **`AGENTS.md`:** Not present at repository root. Existing governance and constraints were read from `README.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDERS.md`, `docs/INVENTORY.md`, and `docs/PHASE02_INVENTORY.md`.
- **Inventory implementation audited:**
  - `backend/app/services/steam/schemas.py` defines `InventoryItem` with `assetId`, `classId`, `instanceId`, `name`, `marketHashName`, `itemType`, `category`, `weaponType`, `rarity`, `rarityColor`, `rarityRank`, `exterior`, `statTrak`, `souvenir`, `tradable`, `marketable`, `quantity`, `wearRating`, `patternTemplate`, `inspectLink`, `marketUrl`.
  - `backend/app/services/steam/inventory_items.py` produces deterministic, pure transformations with no network calls and no guessed values.
  - **Inventory provider status:** Remains **disabled by default** (`STEAM_INVENTORY_PROVIDER_ENABLED=false`, `STEAM_INVENTORY_PROVIDER_AUTHORIZED=false`, `STEAM_INVENTORY_MAX_WORKERS=1`) and fails closed before cache or network.
- **Preserved unchanged:** Steam OpenID authentication, FACEIT Data API & webhooks, Detector/Match Companion, Notification Center, existing Inventory UI/routes, and `main`.
- **Design tokens audited:** `packages/ui/tokens.css` defines `--cs2-amber: #f2a633`, `--cs2-blue: #5d79ae`, `--cs2-gold: #ccba7c`, `--cs2-orange: #ff7300`, `--cs2-focus: #ffb94f`, `--cs2-touch-target: 44px`, paired with `Barlow Condensed` fonts in `packages/ui/fonts/`.

---

## 2. Market-Data Provider Comparison Matrix

> Note: No existing Steam Web API key grants access to Steam Community Market prices (`ISteamEconomy/GetMarketPrices` requires Valve's publisher key). No undocumented endpoints are recommended for production.

| Criterion | **Steam (Documented Web API)** | **Steam Community Market (Undocumented)** | **Skinport REST API** | **CSFloat API** | **DMarket Trading API** | **CS2Cap Aggregator API** | **PriceEmpire API** |
|---|---|---|---|---|---|---|---|
| **Official Docs** | [steamcommunity.com/dev](https://steamcommunity.com/dev) | *None* (web JSON only) | [docs.skinport.com](https://docs.skinport.com/) | [docs.csfloat.com](https://docs.csfloat.com/) | [docs.dmarket.com/v1/swagger.html](https://docs.dmarket.com/v1/swagger.html) | [cs2cap.com/pricing](https://cs2cap.com/pricing) | [pricempire.com/api](https://pricempire.com/api) |
| **Access / Auth** | Publisher key required (`GetMarketPrices`) — **unavailable** to 3rd parties | No key (`priceoverview`); session cookie required for `pricehistory` | **None** for `/v1/items` & `/v1/sales/history`; optional API key isolates rate limit. Requires `Accept-Encoding: br` | `Authorization: <API-KEY>` (per-user developer tab) | **Ed25519 signed requests** (`X-Api-Key`, `X-Sign-Date`, `X-Request-Sign`) | API key header | UUID v4 API key |
| **Free / Paid Plans** | N/A for CS2 market | Free (unlicensed / unstable) | Free public endpoints | Free (account-based) | Free (account-based) | Free ($0, 1K/mo, non-commercial); **Starter $19/mo** (50K/mo); Pro $79/mo; Quant $179/mo | Free Trader (1K/mo); **API $119.90/mo** (10K/mo); Enterprise $239.90/mo (100K/mo) |
| **Commercial / Redistribution** | N/A | **Restricted** — Steam Subscriber Agreement restricts bots/automation | Permitted for app integration per API docs; **confirm redistribution terms** with Skinport before public launch | **Blocker:** [ToS](https://csfloat.com/legal/terms-of-service) grants *personal, non-commercial* license & prohibits automated harvesting / competing services | [ToS](https://dmarket.com/terms-of-use) allows API trading; confirm redistribution terms for price display | **Explicit commercial license** on all paid tiers ($19+/mo). Raw feed resale prohibited | Paid subscription under [API ToS](https://pricempire.com/api-terms); raw resale prohibited |
| **Rate Limits** | N/A | Unpublished; strict IP 429s; 1 item/req | **8 req / 5 min** shared across `/v1/items` & `/v1/sales/history`; 1,000 req/hr global. 429 extends block window! | Dynamic per-route (`X-RateLimit-*` headers); no published global table | Auth: Market items 10 RPS, Last sales 6 RPS, Fee 110 RPS, others 20 RPS. Unauth: 2 RPS | Free: 20/min; Starter: 40/min; Pro: 100/min; Quant: 300/min | Plan-based monthly quotas + pay-as-you-go overages |
| **Item Coverage** | None for CS2 | All marketable CS2 items (30K+) | All Skinport-listed CS2 items + out-of-stock sales | CSFloat P2P listings | DMarket bot + P2P CS2 listings (`gameId=a8db`) | 41 marketplaces (Steam, CSFloat, Skinport, BUFF, DMarket, etc.) | 40+ marketplaces (Steam, BUFF, Skinport, CSFloat, etc.) |
| **Price Freshness** | N/A | Live website cache | **5-minute** server cache | Live per-request | Live per-request | Continuous; 5-min candles on paid tiers | ~1–2 min (30s for high-volume) |
| **Historical Prices** | N/A | `pricehistory` needs signed-in session (changed in 2026 rebuild) | **Yes** — aggregated 24h / 7d / 30d / 90d min, max, avg, median, volume | Limited / unofficial docs | **Yes** — `last-sales` up to 12 months (limit 20/req) | 30d daily (Free), full candles (Pro $79+), 2013–today (Quant $179+) | Requires **Enterprise ($239.90/mo)** |
| **Currency & Fees** | N/A | Localized display strings (country/currency param); ~13–15% Steam fee | **16 currencies** (EUR default, USD, GBP, etc.) | Integer **USD cents**; 2% seller fee (up to 5% in ToS), 0% buyer fee | **Mixed formats** across endpoints (cents string, decimal string, `{Currency, Amount}`); 2–10% bot / 4% P2P seller fee | USD cents | Multi-currency (USD default) |
| **Listing vs. Completed Sales** | N/A | Lowest listing + summary median/volume | **Both** (`/v1/items` listings + `suggested_price`, `/v1/sales/history` completed aggregates) | Active listings + Float Appraiser reference | **Both** (`/v2/offers` listings + `/v1/last-sales` completed sales) | Listings, buy orders, & recent sales (Pro+) | Both |
| **Steam Inventory ID Compatibility** | N/A | Exact `market_hash_name` | **`market_hash_name` + `version`** (critical for Doppler phases/gems!) | `market_hash_name` + `def_index` / `paint_index` | `title` (= `market_hash_name`) | Unified `market_hash_name` | Unified `market_hash_name` |

---

## 3. Recommended Provider Strategy & Justification

### Primary Recommendation (Phase 03.1 MVP): **Skinport REST API** (single-bulk catalog + sales aggregates)
- **Why:**
  1. **Zero marginal cost** to start while keeping the backend 100% compliant and documented.
  2. **Bulk snapshot design:** A single request to `GET /v1/items?app_id=730&currency=USD` and one to `GET /v1/sales/history?app_id=730&currency=USD` every **10–15 minutes** (well inside the 8 req / 5 min limit) refreshes the entire CS2 catalog in memory/DB without per-user or per-item upstream calls.
  3. **Both listing and completed-sale data:** Provides `min_price`, `max_price`, `mean_price`, `median_price`, `suggested_price`, and 24h/7d/30d/90d sales aggregates.
  4. **Exact identifier compatibility:** Uses `market_hash_name` plus explicit `version` (for Doppler phases/gems), preventing silent price corruption on knives.
  5. **Native multi-currency:** Supports EUR, USD, GBP, and 13 other currencies cleanly.
- **Prerequisite before production:** Obtain/record Skinport API key (to isolate rate-limit quota from shared cloud IPv4 `/24` blocks) and confirm commercial display terms in writing.

### Recommended Secondary / Commercial Upgrade Path: **CS2Cap Starter ($19/mo) or Pro ($79/mo)**
- **Why:** Once the app launches publicly or needs **cross-marketplace comparison**, **buy orders**, **explicit commercial licensing**, and **candlestick history**, CS2Cap provides an explicit commercial license at a fraction of PriceEmpire's cost ($19/mo Starter vs. $119.90/mo PriceEmpire API / $239.90/mo Enterprise).

### Explicitly Deferred / Rejected for Now
- **Steam undocumented `priceoverview`:** Rejected due to lack of official API terms, single-item-per-request scaling, localized string parsing fragility, and 2026 rebuild instability.
- **CSFloat API:** Deferred until written commercial permission is granted (current ToS explicitly restricts to personal, non-commercial use).
- **PriceEmpire API:** Overkill for Phase 03.1 MVP ($119.90–$239.90/mo), though cleanly supported later via the multi-provider adapter interface.

---

## 4. Expected Operating Costs

| Stage | Provider Stack | Est. Monthly API Cost | Notes |
|---|---|---|---|
| **Development / Phase 03.1** | Skinport (bulk poll every 10–15 min, ~192 req/day) | **$0 / mo** | Fits inside 8 req / 5 min; zero per-user scaling |
| **Public MVP (Commercial)** | Skinport + CS2Cap Starter (batch/fallback + commercial license) | **$19 / mo** | 50K req/mo; ~1,666 req/day |
| **Growth (Charts + Sales)** | Skinport + CS2Cap Pro | **$79 / mo** | 500K req/mo, candlesticks, recent sales, liquidity |
| **Enterprise / Multi-market** | Skinport + PriceEmpire Enterprise or CS2Cap Quant | **$179 – $240 / mo** | Full historical series, 40+ markets, SSE feeds |

Infrastructure overhead for PostgreSQL snapshots (1 snapshot/item/day for ~25K active items ≈ 25K rows/day ≈ ~3 MB/day raw, ~1.1 GB/year before retention compression) is negligible on the existing PostgreSQL instance.

---

## 5. Technical Architecture — Modular FastAPI Pricing Engine

```
backend/app/services/pricing/
├── __init__.py
├── contracts.py        # Pydantic DTOs: PriceQuote, SkinKey, ValuationSummary, etc.
├── money.py            # Integer minor-unit Money helpers (zero floats for currency!)
├── normalize.py        # market_hash_name + variant/exterior/StatTrak/Souvenir parser
├── cache.py            # In-memory TTL cache + single-flight request deduplication
├── limiter.py          # DB/in-memory rate limiter, cooldowns, circuit breaker
├── repository.py       # SQLAlchemy persistence for catalog & historical snapshots
├── engine.py           # Orchestrator: provider routing, fallback, batch lookup, staleness
└── providers/
    ├── base.py         # MarketProvider Protocol (fetch_catalog, fetch_sales_history)
    ├── disabled.py     # Default fail-closed provider (Phase 03.1 safe default)
    ├── skinport.py     # Skinport REST adapter (Brotli, composite version key)
    ├── dmarket.py      # Optional future adapter (Ed25519 signing)
    └── cs2cap.py       # Optional future adapter (commercial multi-market)
```

### Key Architectural Guarantees
1. **Unified Skin Identifier (`skin_key`):**
   - Canonical string: `{market_hash_name}` when `variant` is null, or `{market_hash_name}::{variant_slug}` (e.g., `★ Talon Knife | Doppler (Minimal Wear)::black-pearl`).
   - Structured attributes parsed and indexed: `weapon`, `skin_name`, `exterior`, `rarity`, `is_stattrak`, `is_souvenir`, `variant`.
2. **Currency-Safe Monetary Representation:**
   - All monetary values stored as **BIGINT minor units** (`amount_minor`, e.g., `2601` = `26.01 USD`) alongside ISO-4217 `currency` (`USD`, `EUR`, etc.). Floating-point arithmetic is prohibited in pricing math.
   - `price_kind` distinguishes `listing_min`, `listing_median`, `listing_mean`, `suggested`, and `sale_median_24h` / `7d` / `30d` / `90d`.
3. **Explicit States (Never Fabricated Zeros):**
   - Every quote carries `status: "ok" | "stale" | "unavailable" | "provider_disabled"`.
   - Out-of-stock or missing items return `amountMinor: null`, never `0`.
4. **Caching & Single-Flight Deduplication:**
   - L1 in-process cache keyed by `(skin_key, currency, provider)` with configurable TTL (`PRICING_CACHE_TTL_SECONDS=900`).
   - L2 PostgreSQL snapshot table survives restarts and backs batch lookups & historical charts.
   - Single-flight coalescing ensures concurrent inventory loads trigger at most one upstream refresh.
5. **Rate Limiting, Cooldowns & Failure Isolation:**
   - Per-provider pacing and circuit breaker (`closed` → `open` → `half_open`).
   - For Skinport specifically: a `429` **must** pause all requests for a full **5+ minutes** (sending requests during a block extends the penalty window).
   - Provider failure never breaks `/v1/me/inventory`; inventory items simply render with `priceStatus: "unavailable"`.
6. **Decoupled from Live Inventory Availability:**
   - Pricing Engine accepts arbitrary `list[str]` of `marketHashName` values (or `InventoryItem` projections) via batch lookup. It works identically for the curated catalog, watchlist, Marketplace, and future live inventory.
7. **Server-Side Secret Protection:**
   - Provider API keys live solely in backend environment variables (`SKINPORT_CLIENT_ID`, `SKINPORT_CLIENT_SECRET`, `CS2CAP_API_KEY`, etc.), never exposed to Nuxt clients or logs.

---

## 6. Proposed API Contracts & Database Schema

### REST Endpoints (`/v1/market/...`)
| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /v1/market/prices?names=...&currency=USD` | Session | Batch current prices (max 100 names/req) |
| `POST /v1/market/prices/batch` | Session + CSRF | Batch valuation for large lists (e.g., inventory up to 5,000 items) returning per-item quotes + `ValuationSummary` |
| `GET /v1/market/items/{skin_key}` | Session | Skin detail, current multi-source quotes, 24h/7d/30d/90d aggregates |
| `GET /v1/market/items/{skin_key}/history?range=30d&currency=USD` | Session | Historical price snapshots for charts |
| `GET /v1/market/status` | Public/Ops | Provider health, last sync timestamp, stale flag (no secrets) |

### Database Schema (Alembic migration `0008_market_pricing.py` in Phase 03.1)
1. **`market_items`**: `id` (PK), `skin_key` (UNIQUE), `market_hash_name` (INDEX), `variant`, `weapon`, `exterior`, `is_stattrak`, `is_souvenir`, `rarity`, `updated_at`.
2. **`market_price_quotes`**: `id` (PK), `market_item_id` (FK), `provider`, `currency` (`CHAR(3)`), `price_kind`, `amount_minor` (`BIGINT`, nullable), `quantity` (`INT`, nullable), `source_updated_at`, `fetched_at`. Unique index on `(market_item_id, provider, currency, price_kind)`.
3. **`market_price_snapshots`**: `id` (PK), `market_item_id` (FK), `provider`, `currency` (`CHAR(3)`), `bucket_date` (`DATE`), `min_minor`, `max_minor`, `avg_minor`, `median_minor`, `volume` (`INT`). Unique index on `(market_item_id, provider, currency, bucket_date)`.
4. **`market_provider_state`**: `provider` (PK), `enabled`, `circuit_state`, `cooldown_until`, `last_success_at`, `last_error_code`, `requests_today`.

---

## 7. Security & Compliance Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Commercial ToS violation (e.g., CSFloat / Steam scraping) | **High** | Fail-closed provider gate; only documented & authorized providers enabled; owner sign-off required before activation |
| Skinport 429 block extension on retry | **Medium** | Strict 5.5-min minimum cooldown after any 429; zero immediate retries |
| Shared cloud IPv4 `/24` rate-limit exhaustion on Skinport | **Medium** | Always configure a Skinport API key in production |
| Doppler/phase mispricing (knife priced as base phase) | **High** | Composite `skin_key = market_hash_name + version`; surface `priceConfidence: "variant_ambiguous"` when Steam inventory lacks phase info |
| API key leakage to frontend | **High** | Backend-only env vars; no key fields in Pydantic response schemas; redact headers in error logs |
| Float rounding errors in portfolio totals | **Medium** | `BIGINT` minor units everywhere; explicit currency code; no silent cross-currency summing |

---

## 8. Future Premium UI Plan

All future UI work preserves **Barlow Condensed**, **amber (`#f2a633`) / navy** tokens, **light & dark themes**, **44 px touch targets**, **reduced-motion compliance**, and the **existing bottom navigation**.

1. **Current Skin Prices on Inventory Cards (`InventoryCard.vue`):** Single right-aligned tabular-numeral price badge beneath the rarity/exterior line; subtle amber accent only for priced items, muted `--text-muted` `"—"` when unavailable, small clock dot when `stale`.
2. **Premium Skin Previews (`InventoryDetails.vue`):** Keep the rarity-lit 16:10 stage; add a clean **Market Value** row showing `listing_min`, `suggested_price`, source label (e.g., *"Skinport · 4m ago"*), and a muted *"Prices are estimates"* disclaimer.
3. **Inventory Value Summary (above Inventory grid):** Compact single-row card with total estimated value (tabular numerals), priced/unpriced item count (`"128 of 142 priced"`), currency selector, and staleness indicator.
4. **Price History Charts (in Details sheet / dedicated view):** Minimal SVG/canvas sparkline & 7d/30d/90d range tabs using `--cs2-amber` stroke, subtle navy/translucent fill, and accessible tabular fallback values.
5. **Marketplace Browsing (future tab/route):** Reuse Inventory's filter bottom-sheet, search debounce, and rarity-lit card system with price-range & wear sorting.
6. **Watchlist & Price Alerts (future):** Reuse the existing Notification Center pipeline (`/v1/notifications`) with threshold alerts (`target_minor`, `direction: "below" | "above"`) and deduplicated in-app alerts.

---

## 9. Implementation Plan — Phase 03.1

1. **PR 1 — Core Contracts & Disabled Engine:** Add `backend/app/services/pricing/` module (`money.py`, `normalize.py`, `contracts.py`, `providers/base.py`, `providers/disabled.py`, `engine.py`), Alembic migration `0008_market_pricing.py`, `/v1/market/*` endpoints, and unit tests using fixtures only.
2. **PR 2 — Skinport Adapter (Fixture-Verified):** Implement `providers/skinport.py` with Brotli decoding, composite `version` keys, 5.5-min 429 cooldown, and background bulk-sync worker (`app/workers/market_sync.py`). Feature-flagged **off** by default.
3. **PR 3 — Inventory Pricing Integration:** Add optional batch valuation hook to mobile Inventory store (`useInventoryStore`) and render honest `ok` / `stale` / `unavailable` states on `InventoryCard`, `InventoryDetails`, and the summary header.
4. **PR 4 — Owner-Authorized Live Activation:** Enable `PRICING_PROVIDER_ENABLED=true` with production Skinport key (and optional CS2Cap key) after owner sign-off.

---

## 10. Required Owner Decisions

Before Phase 03.1 implementation begins, please confirm:
1. **Primary provider approval:** Approve **Skinport REST API** (bulk poll, $0/mo) as the Phase 03.1 primary provider, or go straight to **CS2Cap Starter ($19/mo)** for an explicit commercial license from day one?
2. **Base currency default:** Default display currency (`USD` vs `EUR`), and whether to support user-selectable currency conversion in Phase 03.1?
3. **Commercial terms verification:** Whether you want to email Skinport to confirm commercial redistribution terms before public launch.
4. **Inventory provider status:** Confirm `STEAM_INVENTORY_PROVIDER_ENABLED` stays `false` until separately authorized.
5. **Phase 03.1 scope:** Confirm starting with **PR 1 (Core Contracts + Disabled Engine + Migration)** only, without activating any live external API calls.

---

## Addendum (Phase 03.1.1, 2026-12-28): decisions that changed after implementation review

This research document recommended a normalized persistent store (`market_items`, `market_price_snapshots`, `market_sales_aggregates`). After the Phase 03.1.1 adversarial review, that recommendation is **deferred, not implemented**:

- Skinport's terms do not establish database-storage or redistribution rights for its price data (§6 of `PHASE03_1_MARKET_PRICING.md`), so no provider data is written to the database in this phase. Migration `0008` creates only `market_provider_limiter` and `market_provider_pacing`.
- Snapshots are held in process memory only, expire after `MARKET_PRICING_CACHE_MAX_STALE_SECONDS`, and disappear on restart. `GET /v1/market/capabilities` states `storageMode: "memory"` so nothing implies otherwise.
- The persistent tables remain the right shape for a later phase *if* storage is authorized: `BIGINT` minor units (never floats), composite `skin_key` uniqueness, `(provider, currency)` snapshots and `(…, period)` aggregates. They should ship with their own migration and their own deletion/retention policy at that point.
- The documented provider quota is enforced by a shared counter (`8 requests / 5 minutes` across datasets, currencies, workers and replicas) with an independent refresh slot per dataset, because a single global pacing value made the second dataset unrefreshable.
- `EUR` is the only enabled currency by default; enabling another currency multiplies upstream traffic and is an explicit owner decision (`MARKET_PRICING_CURRENCY_ALLOWLIST`).
