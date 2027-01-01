# Architecture

The two Nuxt applications share TypeScript contracts, a fetch-based typed client and base color tokens, but own their pages, layouts and styles. The mobile application is a client-rendered, phone-first Nuxt web app intended to run in a mobile browser. The website is an independent SSR Node build. The mobile app does not require Android Studio to develop or test.

FastAPI isolates Steam identity verification from FACEIT public data. The browser receives an opaque HttpOnly `cs2_session` cookie (never accessible to `localStorage` or JavaScript). Only SHA-256 token hashes, expiry, CSRF token and user id are stored server-side in `sessions`; `login_states` holds SHA-256 hashes of short-lived one-time OpenID state bound to an `cs2_login` HttpOnly cookie. A callback state is atomically deleted (consumed) before provider signature verification, so expired, forged, cancelled or replayed callbacks never create sessions and redirect back to `MOBILE_URL/welcome` with an allowlisted `auth_error` code. Successful login revokes any previous `cs2_session` cookie presented on the callback, issues a new session and lands on Dashboard (`/`).

In the mobile client, Pinia store `companion` holds the single client auth state (`authStatus`: `checking | authenticated | anonymous | error`, plus `profile` and `csrf`) populated only from `/v1/me`. A global route middleware (`app/middleware/auth.global.ts`) gates every protected route and `/welcome` via a coalesced `ensureSession()` check; `localStorage` only stores the non-sensitive `cs2-theme` appearance preference. `app.vue` renders an identical loading splash while `checking`, shows the Dashboard shell only when `authenticated` and `profile` are present, renders Steam-only login on `/welcome` for `anonymous`, and shows a session verification error with **Try again** for `error`. Mid-session 401s clear private state once (epoch-guarded, coalesced), redirect to `/welcome` and show a toast; `403` (CSRF) never logs the user out. Logout revokes the server session and clears cookies and local state only on a confirmed response (keeping the session and an honest message on failure). An epoch counter (`sessionEpoch`) fences off in-flight profile, favorite and mutation work across logout and account switches.

Session hashes and CSRF tokens live in the database. FACEIT uses a server-side bearer key, 10-second timeouts, bounded retries and a 60-second process-local cache. Public lookup uses the verified SteamID, never a client-provided nickname as proof of ownership.

The worker snapshots observed ELO hourly. It cannot reconstruct historical ELO before collection started. Period controls filter snapshots; lifetime cards remain explicitly lifetime metrics.

## Notification pipeline

Implemented: provider callback header verification → allowlisted event → provider-side participant lookup → local account association → unique notification record → authenticated notification center → user read acknowledgment.

The synchronization worker also creates in-app notifications after successful snapshots. The notification center reads only authenticated `/v1/notifications` records belonging to the signed-in user. No match-found signal is fabricated.

Pending push architecture: authenticated device enrollment, token rotation/revocation, platform token encryption/access restrictions, transactional outbox with unique event/device keys, FCM dispatcher, retry/dead-letter handling and delivery logs. These components are not claimed as operational. Current sound/vibration settings are persisted preferences only.

## Boundaries and operations

- A single worker is assumed. Multi-worker locking and distributed throttling are release work.
- Provider failure never switches a live account into invented metrics.
- Concept catalog favorites are not ownership or trading transactions. Owned items come only from the Steam inventory ([INVENTORY.md](INVENTORY.md)), are held in memory and are never written to the database.
- The `/art/*.svg` files are original development illustrations. Brand, banner, map and skin assets are separate bundled assets; no screenshot asset extraction was performed in Phase 01.
- Alembic head is `0009`: `sessions.steam_accounts` remembers the OpenID-verified SteamIDs for one browser session's lifetime (bounded by `STEAM_ACCOUNTS_MAX_PER_SESSION`, default 5) so Profile can switch between them. Switching, adding and removing all consume the presented session exactly once and rotate to a new token/CSRF with the original expiry preserved; the collection is never accepted from the client and dies with the session on logout.
- External provider and detector/market gates remain disabled by default. No live provider request or remote game-input automation is part of the normal test suite.
- Monetization is intentionally undecided. There is no billing schema or payment flow.
- Production privacy, account deletion/export, ingress limits, observability and live provider testing are outstanding.
