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

- Private inventory (reported by third parties as `403` with the body `null`), rate limiting (`429`), server errors, and the 2,000 items-per-page maximum.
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
| 409 | `inventory_private` |
| 429 | `refresh_cooldown` |
| 502 | `steam_invalid_response`, `inventory_incomplete` (as `lastError`) |
| 503 | `steam_rate_limited`, `steam_unavailable`, `steam_timeout`, `server_busy` |

`status: "partial"` means retrieval stopped before Steam's last page; `partialReason` says why. `hiddenCount` is the difference when Steam's own total is higher than its complete list. A value Steam did not send is `null`.

## Requests, cache and limits

- Pages are read one after another, 1 second apart, at most 25 pages and 45 seconds per inventory. At most two inventories load at a time.
- Timeouts, network errors, `400` and `5xx` are tried three times with exponential backoff and jitter, each time with half the page size.
- `429` pauses **all** inventory requests of the process, because Steam limits the server's IP: 2 minutes at first, doubling up to 30 minutes, longer if `Retry-After` asks for it.
- One retrieval per account at a time; concurrent requests share it, also when the first browser disconnects.
- The cache is in process memory, keyed by SteamID64, 200 accounts at most, 24 hours at most. A restart empties it. Several backend workers would each have their own cache and limits.
- Complete data is not replaced by a newer incomplete answer.
- After a failure the same answer is returned for 15 seconds without asking Steam.
- Logs contain page and item counts, duration and error codes, but no SteamID and no item.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STEAM_INVENTORY_CACHE_TTL` | 900 | Seconds until cached data counts as old |
| `STEAM_INVENTORY_REFRESH_COOLDOWN` | 60 | Seconds between two refreshes of one account |
| `STEAM_INVENTORY_PAGE_SIZE` | 2000 | Items per request, 250–2000 |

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
