# Steam market — private CS2Cap preview

Stacked on the Phase 03.2 Market UI (PR #26). The existing Skinport provider
and Steam inventory authorization gates are unchanged. The new adapter never
calls unofficial Steam price/inventory endpoints, and it performs no trading.
It queries only the documented CS2Cap endpoints using the **Steam** filter.
Prices are lowest asks, not completed sales, not a quotation from Valve directly.

## Activate locally (only after validating your rights)

1. Create a free personal API key at https://cs2cap.com/ and review
   https://cs2cap.com/terms (and current API limits). Confirm that your intended
   private use, cache retention, and (separately) image use are permitted.
   Public display, redistribution and commercial use need appropriate rights;
   this preview is not a public/commercial implementation.
2. Copy the following values into your **existing** backend/.env file; do not
   overwrite Steam/FACEIT keys, share the token, or commit this file.
   For Compose put values in the existing root .env instead.
   Replace the placeholders locally (SteamID64 is the 17-digit ID returned by
   your signed-in /v1/me profile).

   ```dotenv
   MARKET_PRICING_PROVIDER=cs2cap
   MARKET_PRICING_PROVIDER_ENABLED=true
   MARKET_PRICING_PROVIDER_AUTHORIZED=true
   CS2CAP_PRIVATE_PREVIEW=true
   CS2CAP_PREVIEW_STEAM_ID=YOUR_17_DIGIT_STEAM_ID
   CS2CAP_API_KEY=YOUR_LOCAL_CS2CAP_API_KEY
   CS2CAP_ARTWORK_AUTHORIZED=false
   MARKET_PRICING_DEFAULT_CURRENCY=EUR
   MARKET_PRICING_CURRENCY_ALLOWLIST=EUR
   ```

   Only set CS2CAP_ARTWORK_AUTHORIZED=true after confirming actual artwork
   display rights. This flag gates the metadata request and exposure of
   image URLs; unavailable images have a visible placeholder.
3. Run migrations `cd backend && .venv/bin/alembic upgrade head`, then
   restart backend and app. Sign into Steam as the configured owner.
   Market capabilities should report active/provider cs2cap/persistent.
   Open Market, wait for the first retrieval, check a price against
   the **Open in Steam Market** link, and confirm artwork if authorized.
   Do not attempt to enable Steam Inventory as a side effect.

## Bounds and limitations

- Free-tier read-only preview: first three 100-row pages (up to 300 actual
  non-stale, unsupported-phase-filtered Steam listing results). This is **not**
  the whole market and search only covers the available snapshot.
- One shared DB pacing claim per refresh, no more often than every four hours.
  Each refresh spends at most 4 calls (three price pages + one item catalog
  if imagery permitted). Worst case: 6 refreshes/day × 31 × 4 = 744 requests
  in a 31-day month (plus at most one boundary refresh, still below 1,000).
  Only use this key for this preview; separate deployments/databases using the
  same key are unsupported. No polling, background task or retry.
- Multiple replicas share pacing DB; memory snapshots remain per process.
  Restarts during pacing can yield provider_pacing until the next slot.
  The source can refresh at a different interval. Each card is sourced from
  Steam through CS2Cap; timestamps are displayed in detail. No synthetic price,
  historical chart, transaction, trade automation or owned inventory value.
- Metadata request documented with no limit; strict identity-encoded bytes
  (64 MiB cap), <=70,000 metadata rows, exact ID/name/phase match. It may fail
  if the full provider metadata exceeds the cap or if upstream requires a
  compressed response. Parsing can temporarily allocate much more than the
  payload; run with a >=1 GiB container memory limit, benchmark in live UAT.
- No separate Doppler phase prices are inferred. Generic Doppler quotes are
  marked ambiguous and suppressed rather than shown as a phase-specific quote.
- Only server-authorized HTTPS image URLs on cdn.cs2c.app/images/ are exposed;
  frontend repeats validation. No scraping or downloaded image archive.
- Only the configured SteamID64 can read preview data. Capabilities are public
  but contain no quotes, images, key or SteamID. All flags remain false by
  default. Use a private deployment and dedicated credential; no license
  is granted by a flag or by the presence of a free API key.
- Full coverage, per-item search, buy orders/sales history and commercial
  access need a separate licensed product design and quota calculation.

Provider docs:
- https://cs2cap.com/docs/api-reference/prices
- https://cs2cap.com/docs/api-reference/catalog
