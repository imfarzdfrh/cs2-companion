# API and persistence

Interactive documentation is generated at `/docs`; OpenAPI JSON is at `/openapi.json`. The committed `openapi.json` is generated from this branch.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Database liveness check |
| `GET /v1/capabilities` | Provider availability and unsupported acceptance state |
| `GET /v1/auth/steam` | Begin browser-bound Steam OpenID login (sets HttpOnly `cs2_login` cookie + hashed short-lived `login_states` row, redirects to Steam) |
| `GET /v1/auth/steam/callback` | Validate and atomically consume `state` against `cs2_login` cookie, verify OpenID 2.0 signature with Steam, rotate old session, set HttpOnly `cs2_session` cookie and redirect to `MOBILE_URL/`. Failures redirect to `MOBILE_URL/welcome?auth_error=<code>` (`invalid`, `expired`, `cancelled`, `failed`, `unavailable`) without creating a session |
| `GET /v1/me` | Current identity, Steam profile state (`profileAvailable`, `profileSyncedAt`) and CSRF token |
| `POST /v1/me/profile/refresh` | Re-read the real Steam `personaname`/avatar for the verified SteamID64; 502 keeps the last valid profile |
| `POST /v1/auth/logout` | Revoke active session |
| `POST, DELETE /v1/accounts/faceit` | Resolve public association / unlink |
| `GET /v1/stats` | Normalized FACEIT lifetime statistics and current ELO |
| `GET /v1/snapshots?days=30` | ELO snapshots for the currently linked FACEIT account only; 0 means all; empty when no account is linked |
| `GET /v1/matches?offset=0&limit=20` | Paginated FACEIT history |
| `GET /v1/matches/{id}` | Normalized match and player performance |
| `GET /v1/catalog` | Curated skin catalog (requires Steam session; `owned: false`, `price: null` — no owned/priced claims) |
| `GET /v1/favorites` | User-owned favorites |
| `PUT, DELETE /v1/favorites/{id}` | Idempotent favorites mutations |
| `PUT /v1/settings` | Validated appearance/notification preferences |
| `GET /v1/notifications` | Latest 100 user-owned notifications |
| `POST /v1/notifications/{id}/read` | Owner-only read status |
| `POST /v1/webhooks/faceit` | Provider-secret-authenticated event intake |

Steam profile names: `users.nickname` stores the last valid Steam `personaname` fetched server-side from the Steam Web API (the API key never leaves the backend). Migration 0003 clears legacy fabricated placeholders (`Player`, `Steam player`, `Private player`) only when the stored avatar is also empty (a real Steam lookup always stored `avatarfull` alongside the name, so a real user whose persona name equals one of those strings keeps it), widens `nickname` to 255 characters and adds `profile_synced_at`. `/v1/me` reports `profileAvailable` (false until a real name has been observed) and `profileSyncedAt`; `POST /v1/me/profile/refresh` updates the name/avatar when the Steam persona changes, returns 502 on Steam failure without touching the stored profile, and requires the session and `X-CSRF-Token`. The frontend keeps one shared identity source and renders the last valid name, a skeleton while loading, or an explicit error with retry — never a fabricated name.

Authenticated browser requests use `credentials: 'include'` (HttpOnly `cs2_session` cookie) and `X-CSRF-Token` (the `csrf` value from `/v1/me`) for writes. Every `/v1` user-data endpoint — including `/v1/catalog` and `/v1/favorites` — requires a valid session and returns `401` without one. `/health`, `/v1/capabilities` (which reports `steam`, `faceit`, `inventory`, `push`, `matchCompanion` — no `demo` flag), `/v1/auth/steam` and `/v1/auth/steam/callback` do not require a session; `/v1/webhooks/faceit` uses `X-Faceit-Secret`. Provider keys never appear in frontend runtime configuration. Error responses use FastAPI `detail`; 401 auth, 403 CSRF, 404 missing record, 409 missing account association, 422 validation, 429 local throttling, 502/503 provider errors.

Tables: users, sessions (token hashes), login_states (hashed short-lived state), favorites, snapshots, notifications. Foreign keys, identity uniqueness, favorite composite keys and notification deduplication constraints are defined in immutable Alembic revision 0001. Revision 0002 attributes each snapshot to the FACEIT account it was observed for (`faceit_id`) and adds a unique per-account interval `dedupe_key`, so concurrent recording cannot create duplicates and history never mixes accounts after a relink. Recording re-validates the linked account at insertion time inside the same atomic transaction (PostgreSQL row lock; SQLite `BEGIN IMMEDIATE`). Pre-0002 snapshots keep `faceit_id=NULL` (owner unknown): their values and timestamps are preserved, but they are never attributed to any account, never shown in the chart, and never counted by interval checks — attribution is never guessed, including from whoever happens to be linked at migration time. The 0002 downgrade drops the attribution metadata (`faceit_id`, `dedupe_key`) permanently while preserving rows; run downgrades only on disposable databases. PostgreSQL is configured for deployment; SQLite is the local/test fallback.

Phase 02-B M1 (flag `DETECTOR_DEVICES_ENABLED`, default off): revision `0004` adds `devices`, `device_tokens` (hash-only), and `device_pairing_challenges` (hashed QR secret + typed code). All `/v1/devices/*` routes return `404` while the flag is off. Event ingestion, SSE, and push are not implemented (M2–M4). Local setup must not overwrite an existing `backend/.env`: create it only if absent (`cp -n .env.example backend/.env`, then append `DETECTOR_DEVICES_ENABLED=true` manually). Not present: delivery-log tables, account deletion/export API, Redis/distributed cache, user-authorized FACEIT OAuth tokens. See release gaps.
