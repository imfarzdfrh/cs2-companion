# API and persistence

Interactive documentation is generated at `/docs`; OpenAPI JSON is at `/openapi.json`. The committed `openapi.json` is generated from this branch.

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Database liveness check |
| `GET /v1/capabilities` | Provider availability and unsupported acceptance state |
| `GET /v1/auth/steam` | Begin browser-bound Steam OpenID login |
| `GET /v1/auth/steam/callback` | Validate and consume callback state, issue session |
| `GET /v1/me` | Current identity and CSRF token |
| `POST /v1/auth/logout` | Revoke active session |
| `POST, DELETE /v1/accounts/faceit` | Resolve public association / unlink |
| `GET /v1/stats` | Normalized FACEIT lifetime statistics and current ELO |
| `GET /v1/snapshots?days=30` | ELO snapshots for the currently linked FACEIT account only; 0 means all; empty when no account is linked |
| `GET /v1/matches?offset=0&limit=20` | Paginated FACEIT history |
| `GET /v1/matches/{id}` | Normalized match and player performance |
| `GET /v1/catalog` | Original concept catalog, no owned/priced claims |
| `GET /v1/favorites` | User-owned favorites |
| `PUT, DELETE /v1/favorites/{id}` | Idempotent favorites mutations |
| `PUT /v1/settings` | Validated appearance/notification preferences |
| `GET /v1/notifications` | Latest 100 user-owned notifications |
| `POST /v1/notifications/{id}/read` | Owner-only read status |
| `POST /v1/webhooks/faceit` | Provider-secret-authenticated event intake |

Authenticated browser requests use credentials and `X-CSRF-Token` for writes. Provider keys never appear in frontend runtime config. Error responses use FastAPI `detail`; 401 auth, 403 CSRF, 404 missing record, 409 missing account association, 422 validation, 429 local throttling, 502/503 provider errors.

Tables: users, sessions (token hashes), login_states (hashed short-lived state), favorites, snapshots, notifications. Foreign keys, identity uniqueness, favorite composite keys and notification deduplication constraints are defined in immutable Alembic revision 0001. Revision 0002 attributes each snapshot to the FACEIT account it was observed for (`faceit_id`) and adds a unique per-account interval `dedupe_key`, so concurrent recording cannot create duplicates and history never mixes accounts after a relink. Recording re-validates the linked account at insertion time inside the same atomic transaction (PostgreSQL row lock; SQLite `BEGIN IMMEDIATE`). Pre-0002 snapshots keep `faceit_id=NULL` (owner unknown): their values and timestamps are preserved, but they are never attributed to any account, never shown in the chart, and never counted by interval checks — attribution is never guessed, including from whoever happens to be linked at migration time. The 0002 downgrade drops the attribution metadata (`faceit_id`, `dedupe_key`) permanently while preserving rows; run downgrades only on disposable databases. PostgreSQL is configured for deployment; SQLite is the local/test fallback.

Not present: device registration/delivery-log tables, account deletion/export API, Redis/distributed cache, user-authorized FACEIT OAuth tokens. See release gaps.
