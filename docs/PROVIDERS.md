# Provider setup and boundaries

Research date: 2026-10-18. No provider credentials were supplied or used for live verification.

## FACEIT Data API v4

Sources: [authentication and public data](https://docs.faceit.com/docs/data-api/), [endpoint reference](https://docs.faceit.com/docs/data-api/data/), [developer portal](https://developers.faceit.com/).

1. Create an application in App Studio and obtain a **server-side** Data API key.
2. Put it only in backend `FACEIT_API_KEY`.
3. Sign in with Steam, then select Connect FACEIT. The backend resolves public CS2 player data using the verified SteamID via `GET /players?game=cs2&game_player_id=...`.
4. Inspect statistics and history. Keep not-found/private/unavailable states visible.
5. Opening Home or Stats records an ELO observation at most once per 55 minutes. Run the worker to collect snapshots hourly even while the app is closed. At least two observations are needed for a chart; no backfilled or per-match ELO is invented.

Implemented upstream endpoints: player lookup and profile; `/players/{id}/stats/cs2`; `/players/{id}/history`; `/matches/{id}`; `/matches/{id}/stats`. Pagination, timeouts, bounded retry, cache and normalized errors are implemented. History enriches up to 20 matches per response with played maps from match statistics, with bounded concurrency and a timeout; unavailable maps remain unknown. Pydantic validates player, lifetime statistics and history DTOs. Match detail normalization is intentionally tolerant of missing fields.

Public SteamID association is **not** FACEIT OAuth consent. FACEIT Connect credentials are reserved in `.env.example`, but OAuth code/token flows are not implemented. [FACEIT Connect](https://docs.faceit.com/getting-started/authentication/oauth2/) requires an application consent screen, client, redirect URI and authorization-code/PKCE implementation before user-authorized scopes are used.

## FACEIT webhooks

Source: [official webhook reference](https://docs.faceit.com/docs/webhooks/).

Choose an available User/Organizer/Game subscription appropriate to your application. Configure callback `https://YOUR_API/v1/webhooks/faceit` and custom header `X-Faceit-Secret` with the same randomly generated value as `FACEIT_WEBHOOK_SECRET`. The provider documents configurable callback authentication, not a universal HMAC scheme; this code therefore uses constant-time header-secret verification.

Only `match_status_ready`, `match_status_finished`, and `match_status_cancelled` are processed. Participants are re-resolved through the server-side Data API. Notifications go only to associated local users and deduplicate by user + event type + match ID. This may collapse repeated legitimate transitions of the same type; do not use it as a complete event audit stream.

HTTPS, restricted ingress, secret rotation and a real provider delivery test are required before enabling this in production. Match-ready status is not native queue-ready detection. Delivery is in-app only; FCM is not configured.

## Steam

Sources: [Steam community API and OpenID](https://steamcommunity.com/dev), [Steamworks authentication](https://partner.steamgames.com/doc/features/auth).

Steam OpenID uses the provider endpoint and server-side `check_authentication` verification. This application checks endpoint/namespace, identity consistency, signed fields, exact return URL, a short nonce age and a single-use browser-bound login state. Session tokens are stored hashed; cookies are HttpOnly and SameSite=Lax, Secure when configured. CSRF tokens protect mutations.

Set `APP_BASE_URL` to your backend origin and `MOBILE_URL` to the mobile web origin. A Web API key is needed for profile summaries, but not to make up a Steam password flow. Missing profile data does not invalidate a successfully verified identity.

No publisher-only inventory/ownership API access is assumed. The CS2 inventory comes from the public JSON interface of steamcommunity.com, which is not a documented Steam Web API; see [INVENTORY.md](INVENTORY.md) for its limits and what was verified.

## Skinport market data API (Phase 03.1 — installed, **disabled**)

Sources: [getting started](https://docs.skinport.com/), [items](https://docs.skinport.com/items), [sales history](https://docs.skinport.com/sales/history), [rate limits](https://docs.skinport.com/introduction/rate-limits), [authentication](https://docs.skinport.com/introduction/authentication), [api key](https://docs.skinport.com/introduction/api-key), [terms of service](https://skinport.com/tos) (last updated 2024-08-25).

Implemented endpoints: `GET /v1/items?app_id=730&currency=EUR&tradable=0` and `GET /v1/sales/history?app_id=730&currency=EUR`, nothing else. Both are documented as **not requiring authorization**, `Accept-Encoding: br` is mandatory (otherwise `406`), responses are cached by Skinport for 5 minutes, and both endpoints share one limit of **8 requests per 5 minutes** (plus 1000/hour globally). Without an API key the limit is counted per IPv4 `/24` block; with HTTP Basic credentials (`clientId:clientSecret`) it is counted per key. Fixed windows: retrying while blocked extends the block, so this code cools down for at least 330 s (raised by `Retry-After`) and never retries inline.

**Authorization status: NOT established.** What exists is a technical allowance to call two documented public endpoints; it is not a license to display prices publicly, to redistribute them, to store them in a database, or to use them commercially. The Skinport Terms of Service (2024-08-25) govern the marketplace relationship with registered users and say nothing about the API, its output, caching or data reuse; no separate API terms or data-licence page was found on `skinport.com` (the `/terms`, `/terms-of-service`, `/legal/terms-and-conditions` paths return 404). Therefore, in this phase:

- `MARKET_PRICING_PROVIDER_ENABLED` and `MARKET_PRICING_PROVIDER_AUTHORIZED` both stay `false`; the provider fails closed and makes no upstream request.
- No market data is persisted: snapshots are in process memory only, live at most `MARKET_PRICING_CACHE_MAX_STALE_SECONDS`, and are dropped on restart.
- No market data is exposed anonymously: every price/sales route requires a Steam session.
- No credentials are committed. An API key is optional (it only changes which quota the requests count against) and must be supplied at deploy time via `SKINPORT_CLIENT_ID` / `SKINPORT_CLIENT_SECRET`.

Before either flag is enabled, the owner needs written confirmation from Skinport covering commercial use, public price display, cache retention, database storage and redistribution (or a licensed aggregator such as PriceEmpire/CS2Cap), plus a decision on whether persistent storage is allowed at all. Nothing in this repository assumes that API access implies redistribution rights.

If a different provider is authorized later, implement it behind `app/services/pricing/providers/base.py` (`MarketProvider`) and register its name in `MARKET_PRICING_PROVIDERS`; an unknown name resolves to `misconfigured`, never `active`.
