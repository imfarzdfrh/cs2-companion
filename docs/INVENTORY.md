# Steam inventory

The Inventory screen (`/inventory`) shows the CS2 items of the signed-in Steam account. The curated skin catalog and favorites moved to `/inventory/catalog`.

## Where the data comes from

```text
GET https://steamcommunity.com/inventory/{SteamID64}/730/2?l=english&count=2000[&start_assetid=…]
```

This is the JSON interface behind Steam's own inventory page. It is **not** part of the documented Steam Web API: it takes no API key, has no published limits and can change without notice. The backend reads it anonymously, with the SteamID64 of the verified session. No Steam password, Steam cookie or Steam Guard code is used, so only public inventories can be read. Review Valve's terms for this use before a public launch.

### Checked against live responses (2026-12-22, two public inventories)

These were read with a separate fetch tool, not by this backend.

- `start_assetid` is exclusive: a page starts after that asset. `last_assetid` and `more_items` are absent on the last page.
- A page can hold fewer items than `count` and still not be the last one. Only `more_items` ends the retrieval.
- An inventory of 307 items arrived in one page with `count=2000`.
- `assets` join `descriptions` on `classid` + `instanceid`. IDs and `amount` are strings.
- `asset_properties` can hold the pattern template (1), wear rating (2) and item certificate (6). Inspect links refer to them, for example `%propid:6%`.
- `CSGO_Type_` tags seen: `Pistol`, `SMG`, `Rifle`, `SniperRifle`, `MusicKit`, `Spray`, `Collectible`.

### Not checked live

- Private inventory: third parties report `403` with body `null`. That reply was **not** observed live by this project, so the code treats only an exact `null` body as the private case and every other 403 as `inventory_refused_unknown`; both paths are verified with fixtures, not live calls. Rate limiting (`429`), server errors, and the 2,000 items-per-page maximum are likewise fixture-verified only.
- The type tags of knives, gloves, agents, stickers, cases, keys, charms, patches, tools and passes. Unknown tags fall back to Steam's English label and then to "Other"; an item is never dropped.
- The image URL form `https://community.fastly.steamstatic.com/economy/image/{icon}/360fx360f`.

## API

Both endpoints need the session cookie and always use the session's own SteamID. The refresh also needs `X-CSRF-Token`. Schemas are in [`openapi.json`](openapi.json).

| Endpoint | Behaviour |
| --- | --- |
| `GET /v1/me/inventory` | Cached data at once if there is any (`stale: true` when old), otherwise a first retrieval |
| `POST /v1/me/inventory/refresh` | Reads Steam again. If that fails and older data exists: `200` with the old data and `lastError` |

Errors have the form `{"detail": "…", "code": "…", "retryAfter": 120}`, plus a `Retry-After` header when a wait is known.

| Status | `code` |
| --- | --- |
| 409 | `inventory_private` (only for the exact `null`-body reply; everything else unknown, see below) |
| 429 | `refresh_cooldown` |
| 502 | `steam_invalid_response`, `steam_payload_too_large`, `inventory_incomplete` (as `lastError`) |
| 503 | `provider_disabled`, `inventory_refused_unknown`, `steam_rate_limited`, `steam_unavailable`, `steam_timeout`, `server_busy`, `daily_budget_exhausted` |

`status: "partial"` means retrieval stopped before Steam's last page; `partialReason` says why. `hiddenCount` is the difference when Steam's own total is higher than its complete list. A value Steam did not send is `null`.

## Requests, cache and limits

- Pages are read one after another, 1 second apart, at most 25 pages and 45 seconds per inventory. At most two inventories load at a time, and at most 8 distinct account retrievals may be pending (further callers get `server_busy`).
- Timeouts, network errors, `400` and `5xx` are tried three times with exponential backoff and jitter, each time with half the page size. Every attempt — including timeouts and transport failures — spends one unit of the daily budget, reserved atomically before the request is sent.
- `429` pauses **all** inventory requests, because Steam limits the server's IP: 2 minutes at first, doubling up to 30 minutes, or the full provider-requested `Retry-After` when that is longer (a requested deadline is never shortened). The cooldown is re-checked before every outbound attempt.
- Fetches are paced provider-wide: start slots are reserved atomically, so simultaneous requests queue at the configured interval instead of bunching.
- One retrieval per account at a time; concurrent requests share it, also when the first browser disconnects.
- The cache is in process memory, keyed by SteamID64, 200 accounts at most, 24 hours at most. A restart empties it. Cache budgets (entries, items, serialized UTF-8 bytes) are strict and evict least-recently-used accounts first; an entry that alone exceeds a budget is not retained. The byte budget measures serialized size, not Python process memory (RSS), which is higher per object and bounded by the item cap.
- Accumulated payload across all pages of one fetch is capped (32 MiB default), as are retained descriptions and asset properties (at most one entry per capped item). An inventory ending exactly at the 5,000-item cap is complete; one item more is reported `truncated`.
- Complete data is not replaced by a newer incomplete answer.
- After a failure the same answer is returned for 15 seconds without asking Steam.
- Logs contain page and item counts, duration and error codes, but no SteamID and no item.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STEAM_INVENTORY_PROVIDER_ENABLED` | false | Master switch. Off = fail closed, no upstream requests |
| `STEAM_INVENTORY_PROVIDER_AUTHORIZED` | false | Owner authorization recorded. Both flags required |
| `STEAM_INVENTORY_MAX_WORKERS` | 1 | Declared worker count. Anything but 1 blocks the provider (no opt-out) |
| `STEAM_INVENTORY_CACHE_TTL` | 900 | Seconds until cached data counts as old |
| `STEAM_INVENTORY_REFRESH_COOLDOWN` | 60 | Seconds between two refreshes of one account |
| `STEAM_INVENTORY_PAGE_SIZE` | 2000 | Items per request, 250–2000 |
| `STEAM_INVENTORY_MAX_ITEMS` | 5000 | Per-account item cap (exactly at the cap is complete) |
| `STEAM_INVENTORY_CACHE_MAX_ITEMS` | 100000 | Cache budget across accounts (items) |
| `STEAM_INVENTORY_CACHE_MAX_BYTES` | 134217728 | Cache budget across accounts (serialized UTF-8 bytes) |
| `STEAM_INVENTORY_MAX_UPSTREAM_CONCURRENCY` | 2 | Simultaneous account fetches |
| `STEAM_INVENTORY_MAX_PAGE_BYTES` | 8388608 | Per-page body cap, enforced while streaming, every status |
| `STEAM_INVENTORY_MAX_TOTAL_BYTES` | 33554432 | Accumulated payload cap across all pages of one fetch |
| `STEAM_INVENTORY_DAILY_REQUEST_BUDGET` | 2000 | Upstream requests per UTC day, all accounts together |
| `STEAM_INVENTORY_MIN_FETCH_INTERVAL` | 2.0 | Minimum seconds between fetch starts (reserved slots) |
| `STEAM_INVENTORY_MAX_PENDING_RETRIEVALS` | 8 | Distinct retrievals pending at once |

### Deployment shape (workers and replicas)

- The provider activates only with `STEAM_INVENTORY_PROVIDER_ENABLED=true`,
  `STEAM_INVENTORY_PROVIDER_AUTHORIZED=true` **and**
  `STEAM_INVENTORY_MAX_WORKERS=1`, matching the shipped Docker image
  (uvicorn, one worker). There is deliberately **no bypass flag**: with
  shared limiting unavailable, multi-worker deployments stay disabled
  (`multi-worker` in `/v1/capabilities`). Authorization is a legal
  decision, not a configuration convenience — see `docs/PROVIDERS.md`.
- Budget, cooldown and pacing live in the application database
  (`inventory_provider_limiter` table, atomic guarded updates), so
  workers/replicas **sharing one database** share one daily budget, one
  cooldown and one pacing schedule and cannot silently multiply upstream
  traffic.
- The cache and in-flight retrievals remain process-local: run **one
  backend instance** where possible. Replicas with separate databases do
  not share the limiter and are an unsupported deployment while the
  provider is enabled — their aggregate cache memory scales with the
  replica count even though upstream protections then also multiply.
- The limiter table is created by Alembic migration `0007` (the shipped
  image runs `alembic upgrade head` before uvicorn, as the app user — that
  user needs `CREATE TABLE` at deploy time; at runtime the app needs only
  DML on the table and never issues DDL). Until the migration has run, a
  limiter call fails closed (`LimiterUnavailableError` internally,
  `steam_unavailable` to callers) rather than creating anything. Limiter
  database work runs in worker threads (`asyncio.to_thread`), never on
  the event loop; cooldown reads from the loop use a locally cached
  deadline, while `reserve()` remains the authoritative database check
  before every send.
- Responses are rendered with the items segment serialized once per
  retrieval (cached on the entry) and at most two concurrent renders
  (splice + gzip in worker threads), however many callers shared the
  retrieval.
- A disabled/unavailable provider fails closed before cache or network:
  no cached inventory is served and no upstream request is made.

## What cannot be shown

- Private and friends-only inventories.
- Items inside storage units.
- Items under trade protection. According to third-party reports Steam shows them only to their owner until the protection ends (about 7 days).
- Prices, trade-lock dates and sticker wear. None of these are estimated.

"Inspect in game" is a `steam://` link. It needs a computer with Steam and CS2 and does nothing useful in a phone browser.

## Acceptance test with a real account

Automated tests use a simulated Steam. These steps need a person with a real account.

### Start

```bash
[ -f backend/.env ] || cp .env.example backend/.env   # then set STEAM_API_KEY
cd backend && python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.lock.txt && alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the repository root:

```bash
pnpm install --frozen-lockfile && pnpm dev:mobile
```

Before starting, check that this computer reaches Steam. Replace the ID with your own SteamID64:

```bash
curl -s -o /dev/null -w '%{http_code}\n' 'https://steamcommunity.com/inventory/YOUR_STEAMID64/730/2?l=english&count=250'
```

`200` is good, `403` is private or refused, `429` is rate limited.

### Steps

| # | Do | Expect |
| --- | --- | --- |
| 1 | Open `http://localhost:3000`, choose **Continue with Steam** | You sign in on steamcommunity.com and return to the app |
| 2 | Open **Inventory** | Placeholder cards, then your items |
| 3 | Compare the total with your CS2 inventory on steamcommunity.com | Same number, except for the items listed under "What cannot be shown" |
| 4 | Tap every category chip | Counts add up to **All**; note any item under **Other** that belongs elsewhere |
| 5 | Scroll through the whole list | Pictures load; there are no gaps or repeated items |
| 6 | Search for part of a name, combine filters, try every sort order | Results change at once; the Network tab shows no new request |
| 7 | Open a skin, a sticker and a medal | Details match Steam. **Steam Market** opens the right item. **Inspect in game** works on a computer with CS2 |
| 8 | Tap refresh, then look at the button | "Synced just now"; the button stays disabled for a minute |
| 9 | Set the browser's Network tab to a slow profile and reload | Placeholders, then after 6 seconds a note that Steam is slow |
| 10 | Set the Steam inventory to **Private**, restart the backend, reload | "Steam didn't share your inventory", with the reason and steps |
| 11 | Set it back to **Public**, wait a minute, tap **Try again** | Your items return |
| 12 | Sign out, then sign in with a second account | Nothing of the first account is visible at any moment |

If a category is wrong or a picture is missing, note the item name and the **Steam tags** shown in its details.
