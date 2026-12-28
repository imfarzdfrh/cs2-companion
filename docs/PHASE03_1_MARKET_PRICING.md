# CS2 Companion — Phase 03.1: Market Data & Pricing Engine

**Branch:** `arena/044527d9-cs2-companion` (session branch fixed by environment; PR targets `main`)  
**Base commit (`main`):** `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376` (PR #23)  
**Provider state:** **Disabled & fail-closed by default** (`MARKET_PRICING_PROVIDER_ENABLED=false`, `MARKET_PRICING_PROVIDER_AUTHORIZED=false`).  
**Steam Inventory provider:** Remains **disabled** and untouched.

---

## 1. Architecture & Implementation Summary

Created the modular backend pricing engine under `backend/app/services/pricing/`:

- `money.py` — `Decimal`-based parser into integer minor units (`BIGINT`), zero binary float arithmetic, explicit currency codes (`EUR` default, `USD`, `GBP`), missing/invalid prices stay `None` (never `0`).
- `identity.py` — Composite `skin_key` (`{market_hash_name}` or `{market_hash_name}::{variant_slug}`) supporting Doppler phases/gems, StatTrak™, Souvenir, wear exteriors, and weapon prefixes without inferring missing attributes.
- `errors.py` — Typed `MarketError` with explicit HTTP status, `code`, `detail`, and `retryAfter`.
- `schemas.py` — Pydantic v2 DTOs for capabilities, price points, paginated catalog, bounded batch lookup (max 100 keys), and aggregated sales stats (`isAggregatedOnly: true`).
- `providers/base.py` — `MarketProvider` Protocol (`fetch_catalog`, `fetch_sales_history`).
- `providers/disabled.py` — Default fail-closed provider.
- `providers/skinport.py` — Official Skinport REST API adapter (`/v1/items`, `/v1/sales/history`), mandatory `Accept-Encoding: br`, bounded Brotli decompression (16 MiB compressed / 64 MiB decompressed caps), optional Basic auth, 5.5-minute minimum cooldown on HTTP 429.
- `limiter.py` — `MemoryMarketLimiter` and `DbMarketLimiter` (no runtime DDL; fail-closed on DB errors; monotonic cooldown deadlines that are never shortened).
- `cache.py` — Atomic `SnapshotCache` with single-flight request deduplication and last-known-good stale fallback.
- `service.py` — `PricingService` orchestrator decoupled from Steam Inventory. Prevents silently substituting a variant price when a bare Doppler name is queried (`variantAmbiguous: true`).
- `backend/app/api/market.py` — FastAPI router registered at `/v1/market/`.
- `backend/alembic/versions/0008_market_pricing.py` — Migration adding `market_items`, `market_price_snapshots`, `market_sales_aggregates`, and `market_provider_limiter`.

---

## 2. API Contracts (`/v1/market/`)

| Endpoint | Description |
|---|---|
| `GET /v1/market/capabilities` | Provider state (`disabled` / `unauthorized` / `active`), default currency (`EUR`), refresh interval, last sync timestamp, item count |
| `GET /v1/market/catalog?currency=EUR&page=1&page_size=50&search=` | Paginated catalog (max `page_size=100`, `page<=500`), explicit `fresh` / `stale` status |
| `GET /v1/market/items/{skin_key}?currency=EUR` | Individual item price point with composite `skin_key` support |
| `POST /v1/market/prices/batch` | Bounded batch lookup (1–100 keys) returning per-key quotes |
| `GET /v1/market/items/{skin_key}/sales?currency=EUR` | Rolling 24h / 7d / 30d / 90d sales aggregates (`isAggregatedOnly: true`, never presented as a price series) |

---

## 3. Changed Files

- `backend/app/services/pricing/__init__.py`
- `backend/app/services/pricing/money.py`
- `backend/app/services/pricing/identity.py`
- `backend/app/services/pricing/errors.py`
- `backend/app/services/pricing/schemas.py`
- `backend/app/services/pricing/providers/__init__.py`
- `backend/app/services/pricing/providers/base.py`
- `backend/app/services/pricing/providers/disabled.py`
- `backend/app/services/pricing/providers/skinport.py`
- `backend/app/services/pricing/limiter.py`
- `backend/app/services/pricing/cache.py`
- `backend/app/services/pricing/service.py`
- `backend/app/api/market.py`
- `backend/alembic/versions/0008_market_pricing.py`
- `backend/app/core/config.py` (fail-closed `market_pricing_*` settings)
- `backend/app/main.py` (registered `market_router`)
- `backend/requirements.txt` (added `brotli==1.1.0`)
- `backend/tests/test_market_pricing.py`
- `docs/PHASE03_MARKET_DATA_PRICING.md`
- `docs/PHASE03_1_MARKET_PRICING.md`

---

## 4. Provider Permissions & Limitations

- **Skinport REST API:** Only documented `/v1/items` and `/v1/sales/history` endpoints are used. Combined quota is **8 requests per 5 minutes**; default refresh interval is **330 seconds (5.5 min)**. Sending requests during a 429 block extends the block window, so cooldown deadlines are strictly monotonic.
- **Permission note:** Confirm Skinport commercial display/storage terms and register a Skinport API key before enabling `MARKET_PRICING_PROVIDER_ENABLED=true` and `MARKET_PRICING_PROVIDER_AUTHORIZED=true` in production.
- **Future providers:** CS2Cap (explicit commercial license from $19/mo) and DMarket (Ed25519) remain cleanly pluggable via `MarketProvider`. No undocumented Steam Market endpoints are used.

---

## 5. Verification Status (Sandbox Environment)

- Python syntax compilation (`py_compile`) executed on all new/modified backend files.
- Note: The sandbox does not have `backend/.venv` / `fastapi` / `pytest` / PostgreSQL / Docker installed, so full runtime pytest (SQLite & PostgreSQL), OpenAPI regeneration, and Docker/Playwright suites must be run in CI or locally via:

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.lock.txt -r requirements.txt
alembic upgrade head
pytest -q tests/test_market_pricing.py
pytest -q
```

---

## 6. Phase 03.2 Premium Market UI Specification

Preserves **Barlow Condensed**, **amber (`#f2a633`) / navy** tokens (`packages/ui/tokens.css`), **light & dark themes**, **44 px touch targets**, **reduced-motion accessibility**, and the **existing bottom navigation**.

- **Skin cards:** Rarity-lit stage, contained 4:3 image, StatTrak™/Souvenir badges, wear line, tabular-numeral price (`EUR` default, `"—"` when unavailable, subtle clock icon when `stale`).
- **Views & discovery:** Grid/list toggle, 250 ms debounced search, filter bottom sheet (category, exterior, StatTrak/Souvenir, price range), sort by price/name/quantity.
- **Details bottom sheet:** Native `<dialog>` with focus trap & Escape close, 16:10 stage, listing min/median/suggested prices, source timestamp, rolling 24h/7d/30d/90d **aggregated sales summary table** (explicitly labeled as period aggregates, not a time-series chart).
- **Watchlist & alerts:** Future reuse of `/v1/notifications` with threshold rules.
- **States:** Skeleton geometry-preserving cards, `provider_disabled` state (no retry button), empty/no-match, stale, and unavailable states.

---

## 7. Remaining Risks & Next Steps

1. Run full CI suite (pytest SQLite + PostgreSQL, Alembic `0008` upgrade/downgrade, OpenAPI diff, Playwright).
2. Owner confirmation of Skinport API key and commercial display terms before live activation.
3. Proceed to **Phase 03.2** (Market UI) only after PR review and owner approval.
