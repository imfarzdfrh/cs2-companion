# API and persistence

Interactive documentation is generated at `/docs`; OpenAPI JSON is at `/openapi.json`. The committed `openapi.json` is generated from this branch.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Database liveness check |
| `GET /v1/capabilities` | Provider availability and unsupported acceptance state |
| `GET /v1/auth/steam` | Begin browser-bound Steam OpenID login (sets HttpOnly `cs2_login` cookie + hashed short-lived `login_states` row, redirects to Steam) |
| `GET /v1/auth/steam/callback` | Validate and atomically consume `state` against `cs2_login` cookie, verify OpenID 2.0 signature with Steam, rotate old session, set HttpOnly `cs2_session` cookie and redirect to `MOBILE_URL/`. Failures redirect to `MOBILE_URL/welcome?auth_error=<code>` (`invalid`, `expired`, `cancelled`, `failed`, `unavailable`) without creating a session |
| `GET /v1/me` | Current identity and CSRF token |
| `POST /v1/auth/logout` | Revoke active session |
| `POST, DELETE /v1/accounts/faceit` | Resolve public association / unlink |
| `GET /v1/accounts/faceit` | Linked account's `faceitId` and public `nickname`: one FACEIT player lookup, no database write; 409 when unlinked |
| `GET /v1/stats` | Normalized FACEIT lifetime statistics and current ELO |
| `GET /v1/snapshots?days=30` | ELO snapshots for the currently linked FACEIT account only; 0 means all; empty when no account is linked |
| `GET /v1/matches?offset=0&limit=20` | Paginated FACEIT history; each item has `playerSide` (see below) |
| `GET /v1/matches/{id}` | Normalized match and player performance, with `playerSide`; empty `players` when FACEIT has no statistics |
| `GET /v1/catalog` | Curated skin catalog (requires Steam session; `owned: false`, `price: null` — no owned/priced claims) |
| `GET /v1/favorites` | User-owned favorites |
| `PUT, DELETE /v1/favorites/{id}` | Idempotent favorites mutations |
| `PUT /v1/settings` | Validated appearance/notification preferences |
| `GET /v1/notifications` | Latest 100 user-owned notifications |
| `POST /v1/notifications/{id}/read` | Owner-only read status |
| `POST /v1/webhooks/faceit` | Provider-secret-authenticated event intake |

Authenticated browser requests use `credentials: 'include'` (HttpOnly `cs2_session` cookie) and `X-CSRF-Token` (the `csrf` value from `/v1/me`) for writes. Every `/v1` user-data endpoint — including `/v1/catalog` and `/v1/favorites` — requires a valid session and returns `401` without one. `/health`, `/v1/capabilities` (which reports `steam`, `faceit`, `inventory`, `push`, `matchCompanion` — no `demo` flag), `/v1/auth/steam` and `/v1/auth/steam/callback` do not require a session; `/v1/webhooks/faceit` uses `X-Faceit-Secret`. Provider keys never appear in frontend runtime config. Error responses use FastAPI `detail`; 401 auth, 403 CSRF, 404 missing record, 409 missing account association, 422 validation, 429 local throttling, 502/503 provider errors.

Tables: users, sessions (token hashes), login_states (hashed short-lived state), favorites, snapshots, notifications. Foreign keys, identity uniqueness, favorite composite keys and notification deduplication constraints are defined in immutable Alembic revision 0001. Revision 0002 attributes each snapshot to the FACEIT account it was observed for (`faceit_id`) and adds a unique per-account interval `dedupe_key`, so concurrent recording cannot create duplicates and history never mixes accounts after a relink. Recording re-validates the linked account at insertion time inside the same atomic transaction (PostgreSQL row lock; SQLite `BEGIN IMMEDIATE`). Pre-0002 snapshots keep `faceit_id=NULL` (owner unknown): their values and timestamps are preserved, but they are never attributed to any account, never shown in the chart, and never counted by interval checks — attribution is never guessed, including from whoever happens to be linked at migration time. The 0002 downgrade drops the attribution metadata (`faceit_id`, `dedupe_key`) permanently while preserving rows; run downgrades only on disposable databases. PostgreSQL is configured for deployment; SQLite is the local/test fallback.

## Match scores

`score` is passed through from FACEIT unchanged: an object keyed by `faction1` and `faction2` (or `null` / `{}` when FACEIT sends none). `playerSide` is the key that belongs to the signed-in player, or `null`. It is derived only from team membership (`players` in history, `roster` in match records) and is `null` when the player is on neither or both sides. Clients must not infer it from the numbers or the winner: a forfeit can be won with the lower score. With `playerSide: null`, show the score in `faction1 : faction2` order without attributing either number to the player. `result` is `Victory`/`Defeat` only when `playerSide` is known and FACEIT names `faction1` or `faction2` as winner; otherwise `null`, which is not a loss.

`playerSide` is an added field: clients that ignore it keep working. Match detail `players[]` also carries `mapNumber` (1-based position of the map in a series, so a repeated map stays separate), and its statistics are strings or `null` — a blank provider value is `null`, not `0`.

Not present: device registration/delivery-log tables, account deletion/export API, Redis/distributed cache, user-authorized FACEIT OAuth tokens. See release gaps.
