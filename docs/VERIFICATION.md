# Verification report — Phase 01 engineering stabilization — 2027-01-01

Current working branch: `arena/5027ab0b-cs2-companion`, based on `main`
`83b5e1dd0bfca20b5b1f025470c1b287ae0406e0`. The complete evidence, PR
inventory and readiness verdict are in
[PHASE_01_ENGINEERING_STABILIZATION.md](reports/PHASE_01_ENGINEERING_STABILIZATION.md).

## Phase 01 executed checks

- Frontend typecheck, lint, 40/40 unit tests and both production builds passed
  after the targeted dependency remediation.
- Playwright: **119 passed** with the temporary local Chromium runner; the
  inventory grid check passed **20/20 repeats**. The portable committed
  Playwright config was not changed.
- Backend: **547 passed, 23 skipped** (PostgreSQL test URLs unavailable);
  compilation and 2/2 OpenAPI contract tests passed, and generated OpenAPI
  matched `docs/openapi.json`.
- Alembic head is **0008**; a disposable SQLite upgrade/downgrade/re-upgrade
  round trip passed. PostgreSQL and Docker Compose were not executed locally.
- `pnpm audit --audit-level=low` and `pip-audit -r backend/requirements.lock.txt`
  both reported no known vulnerabilities.

No live Steam/FACEIT request, production deployment, physical-device test,
Android build, or remote game-input automation was performed. Historical CI
links below are not evidence for this branch's final head.

## Archived report — 2026-12-21 (PR #12)

Branch: `arena/588c7b3a-cs2-companion` (PR #12). This report describes that historical branch after merging latest `origin/main` (`40f1cf0`, which advanced past our branch point `b793f63` with PR #10's F-01..F-08 hardening work).

Evidence sources are kept strictly separate:
1. **Manual live testing performed by Farzad** (real Steam account, real FACEIT API).
2. **Automated tests run by the coding agent** locally in the sandbox (local PostgreSQL instance and Playwright with **mocked/intercepted** `/v1/*` and Steam auth responses — the agent itself did not make live Steam/FACEIT API calls).
3. **GitHub Actions CI** on PR #12 (results tracked on the pull request checks for the final commit SHA).

## Manually confirmed live by Farzad (with a real Steam account)

Farzad manually performed live integration testing and confirmed all four points:
- **Real Steam authentication works** (live Steam OpenID sign-in succeeds).
- **The application successfully loads the authenticated account** (authenticated profile/session).
- **Real FACEIT API integration works** against the real FACEIT service.
- **Actual FACEIT level, ELO and match statistics are displayed correctly** in the UI.

These manual results confirm live Steam OpenID and live FACEIT provider integration beyond what automated mocks can prove.

## What this branch implements

- **Zero demo mode**: no demo route or UI, no `store.demo` / `startDemo` / `demoMatches`, no `cs2-demo` or `cs2-favorites` storage, no `DEMO_MODE`/`demo_mode` backend setting, no `Stats.source: 'demo'`, and no `demo` in `/v1/capabilities` (keys: `steam`, `faceit`, `inventory`, `push`, `matchCompanion`). Runtime references zero `demo` identifiers across `apps/*/app`, `packages/`, `backend/app` and `backend/alembic` (`localStorage` only persists `cs2-theme`).
- **Steam OpenID server sessions**: global middleware (`apps/mobile/app/middleware/auth.global.ts`) guards all app pages and `/welcome` via `/v1/me`. Anonymous/expired (`401`) users go to `/welcome` (Steam button only, allowlisted `auth_error` copy, duplicate-click guard). Startup network/`5xx` failure shows a `role="alert"` session error screen with **Try again** instead of fake login or silent redirect. `/welcome` visitors with a valid session go to `/`. Shell gating in `app.vue` uses `router.currentRoute.value` to avoid Nuxt's delayed `_route` deadlock.
- **Initial splash without blank screen**: `apps/mobile/app/spa-loading-template.html` renders the dark brand splash (`role="status"`, `BrandMark` SVG `CS2 Companion logo`) immediately during cold start while `ssr: false` awaits initial middleware.
- **Session/favorites fencing**: `sessionEpoch` fences late `refreshProfile` responses, in-flight/queued favorites writes and session checks across logout, account switch and `beginSteamLogin()`. Concurrent mid-session `401`s expire once (one toast, one `/welcome` redirect). `403` CSRF rejection never logs out. Confirmed logout revokes on server (`POST /v1/auth/logout` with CSRF).
- **`main`'s F-01..F-08 / `sessionUncertain` hardening integrated (demo-free)**:
  - `sessionUncertain` + `uncertainGeneration` fencing: failed logout with unknown outcome (network/`5xx`) shows toast `/session status is unknown/` and a persistent inline `role="alert"` notice on Profile (`Sign-out status unconfirmed…`); it never claims "still active". Pre-uncertain `refreshProfile` responses cannot clear uncertainty; only a validation initiated after the uncertain outcome reconciles it (or a `401` invalidates session -> `/welcome`). A `403` logout rejection keeps the session active (`still active` copy) with no uncertainty notice.
  - Match detail (`matches/[id].vue`) uses `requestedId` + `loadVersion` `isCurrent()` guard and drops previous match data immediately on param change — while preserving `409` FACEIT `FaceitEmpty`.
  - Matches list uses shared `appendUniqueMatches` (`utils/pagination.ts`) preserving raw-page `hasMore` (`MATCH_PAGE_SIZE` = 20, max offset 1000), and renders `main`'s retry button (`aria-label="Load more (retry loading more)"`, text `Retry loading more`) on `moreError` alongside `main`'s F-06 behavior and our `unlinked` FACEIT empty state.
  - `profile.vue` `connect()` reports honestly when `refreshProfile()` was discarded due to session change.
  - `main`'s `F-01`..`F-06` and `sessionUncertain` tests were integrated into `tests/e2e/hardening.spec.ts`. `main`'s demo-based `F-02` was converted to `F-02: a favorite toggle completing after logout and account switch cannot mutate the new session` (real account A → logout → account B in the same SPA session while A's `PUT` is held). All `main` hardening checks pass with **no demo runtime or test flow**.
- **Honest FACEIT states**: `409` (or unlinked `faceitId` handling) shows `FaceitEmpty` ("Connect your FACEIT account" linking `/profile`) without fake stats or `.match-row`; empty `{items:[]}` shows honest empty state; `5xx`/network errors show section-level `role="alert"` errors with Retry.
- **Visual identity preserved**: charcoal/navy + amber palette, Barlow Condensed self-hosted typography and weights, logo/wordmark, `cs2-theme` (`dark`/`light`/`system`) persistence, fixed bottom nav without horizontal overflow at 320–430px. Typography files in `packages/ui` and font assets are untouched relative to `main`.

## Compatibility check against latest `origin/main` (`40f1cf0`)

PR #12 previously reported `mergeable: CONFLICTING` because `main` had advanced (`b793f63` → `40f1cf0`). `origin/main` was merged **into** our branch (never merging into `main`), resolving conflicts in `stores/companion.ts` and `matches/[id].vue`.

| Compatibility surface | Result |
| --- | --- |
| DB models (`backend/app/models`) and Alembic migrations (`backend/alembic`) vs latest `main` | **Identical to `main`** — zero schema change; migration roundtrip on local PostgreSQL `upgrade head → downgrade base → upgrade head` **PASS** |
| OpenAPI (`docs/openapi.json` and `app.openapi()`) vs `main` | Matches `main`'s schema contract (`app.openapi() == docs/openapi.json`, asserted in `test_openapi_contract.py` which pins exact route set and non-`demo` capabilities) |
| `compose.yaml` and `Dockerfile` vs `main` | Identical — no `DEMO_MODE` references |
| Capacitor config (`capacitor.config.ts`), Android project (`apps/mobile/android`) vs base | Identical — `webDir: .output/public`, static `nuxt generate` output builds cleanly |
| `packages/ui` typography, Barlow Condensed fonts, CSS layout rules | Unchanged from current design (verified by `typography.spec.ts` and layout tests) |
| Legacy `DEMO_MODE` in existing operator `.env` or OS environment | Ignored without startup errors (`Settings` `extra="ignore"` verified with `DEMO_MODE=true`) |
| `pnpm-lock.yaml` | **Unmodified** |

## Executed by the coding agent — final merged state

Environment: Node `v22.22.3`, pnpm `11.25.0`, Python `3.11` virtualenv in the sandbox temporary directory, local PostgreSQL instance on a Unix socket in a sandbox temporary directory, and a local Chromium `141` binary (Playwright's online download is blocked by sandbox egress; local runs used an uncommitted runner config outside the repository pointing to that Chromium while repo `playwright.config.ts` stayed unchanged and portable — CI runs the portable config).

| Check | Final local result |
| --- | --- |
| Backend `pytest -q` with `PG_TEST_DATABASE_URL` and `SEEDED_PG_DATABASE_URL` (local PostgreSQL) | **132 passed** |
| PostgreSQL `alembic` upgrade → downgrade → upgrade | **Pass** |
| `python -m compileall -q app alembic tests` and `ruff check --select E9,F` | **Pass** |
| `pnpm typecheck` and `pnpm lint` | **Pass** |
| `pnpm test` (`node --test tests/*.test.ts`) | **20 passed** (19 previous + `main`'s `appendUniqueMatches` F-05 unit test) |
| `pnpm build` (mobile `nuxt generate` + website `nuxt build`) | **Pass** (built SPA HTML includes brand splash; built JS contains zero `cs2-demo`/`startDemo`/`DEMO_MODE` strings) |
| Playwright `tests/e2e` | **62 passed** — `auth.spec.ts` **25**, `hardening.spec.ts` **26** (our 19 + `main`'s `F-01`..`F-06` and `sessionUncertain` 7), `companion.spec.ts` **10**, `typography.spec.ts` **1** |

Timing note: `auth.spec.ts` (all 25 session/auth scenarios) uses only deferred gates and assertions with zero `waitForTimeout`. Two `main`-authored tests (`F-01` and `F-04` in `hardening.spec.ts`) retain `main`'s 700 ms settle delay as written on `main`.

GitHub Actions status for the final commit is reported on PR #12 checks (`.github/workflows/ci.yml` runs `compileall`, OpenAPI contract tests, `typecheck`, `lint`, `pnpm test`, `build`, and Playwright; `packaging.yml` runs Docker Compose checks).

## Security audit notes (independent review on this branch)

Reviewed authentication, OpenID callback and session lifecycle code:

- OpenID flow binds a 5-minute single-use DB `LoginState` row (SHA-256 `token_hash` of `token_urlsafe(32)` state, 256 bits) to an HttpOnly `cs2_login` cookie and compares them with `secrets.compare_digest` on hex digests (non-ASCII-safe). The callback consumes state atomically (`DELETE` + `rowcount == 1`) **before** network verification so a callback can never be replayed. Steam `check_authentication` (`services/steam/auth.py`) enforces `openid.ns`, `openid.mode == id_res` and `openid.op_endpoint == https://steamcommunity.com/openid/login`, requires `openid.return_to` to equal exactly `{app_base_url}/v1/auth/steam/callback?state={state}` (so `return_to` itself binds `state`), requires all six signed fields (`op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle`), requires `openid.claimed_id == openid.identity` matching `https://steamcommunity.com/openid/id/[0-9]{17}` (17-digit SteamID64 path), and enforces nonce timestamp within ±5 minutes. Failures redirect to `{mobile_url}/welcome?auth_error={invalid|expired|cancelled|failed|unavailable}` (fixed 5-code allowlist; never open redirect, never clearing an existing `cs2_session` cookie on an unsolicited forged callback).
- Session rotation on login revokes any previous `cs2_session` row before issuing a fresh `token_urlsafe(40)` token (320 random bits; SHA-256 hashed in `auth_sessions.token_hash`; fresh `csrf` `token_urlsafe(32)`; cookie `httponly`, `samesite=lax`, `secure` controlled by `SECURE_COOKIES`, `max_age=604800`, `path=/`). Login also clears the `cs2_login` cookie (`path=/`). Logout revokes the session's server row and clears `cs2_session` with the same `path=/`.
- CSRF is enforced on all non-`GET`/`HEAD`/`OPTIONS` authenticated endpoints via `X-CSRF-Token` compared with UTF-8-encoded `secrets.compare_digest` (avoids non-ASCII `TypeError` 500s). All 401s (not 403s) invalidate client session once.
- Logs redact Steam callback query strings (`AuthAccessLogFilter` verified by the real `uvicorn` subprocess test) and raise `httpx`/`httpcore` log levels to WARNING so API keys/URLs don't leak; SQLAlchemy errors return generic `Database error` without SQL/parameter leaks.
- FACEIT webhook endpoint checks `X-Faceit-Secret` with constant-time comparison and rejects empty server secret (`401`), caps body at 64 KiB, and resolves participants from the provider API rather than trusting submitted user IDs.
- Remaining documented architectural limits (not changed by this PR): rate limiting is per-process in memory (not distributed), webhook secret uses FACEIT's configurable header (not HMAC), native push delivery is not configured, remote match acceptance is unsupported, and native WebView Steam login is not claimed to work (Steam OpenID is browser-based).

## Still NOT verified live (not claimed)

- Live FACEIT webhook deliveries from FACEIT servers.
- Physical Android/iOS device or emulator runs, Android/iOS release signing, or native in-app WebView Steam login. **No verified public APK is published or distributed.**
- Native push notification delivery and remote match acceptance (both explicitly unconfigured/unsupported and presented honestly in UI/docs).

---

## Archived baseline report — 2026-10-19

This is a tested development foundation and **does not meet the complete production definition of done** in the supplied master brief. Keep the PR in draft until the release gaps below are resolved.

## Executed locally

| Check | Result |
| --- | --- |
| Dependency installation, lockfile | PASS — pnpm 11.25.0, Node 24.19.0 |
| Both Nuxt TypeScript checks | PASS |
| Both Nuxt ESLint checks | PASS |
| Shared API client tests | PASS — 3 tests |
| Backend tests | PASS — 26 tests |
| Mobile static production build | PASS |
| Website SSR production build | PASS |
| SQLite migration upgrade → downgrade → upgrade (disposable test database only) | PASS |
| Backend Python compile / OpenAPI generation | PASS |
| Capacitor Android project generation | PASS |
| Capacitor Android asset/plugin synchronization | PASS |
| Android packaging URL guard | PASS — rejects missing production HTTPS endpoint |

Backend coverage includes authentication requirements, CSRF rejection, favorite persistence/idempotence, settings validation, logout revocation, invalid Steam callbacks, mocked valid Steam verification, provider rejection, FACEIT cache/error/retry handling, normalization, webhook-secret rejection, unknown-notification access and local rate limiting. It does not constitute an independent security audit.

Warnings: Tailwind/Vite emits an SSR source-map warning; build succeeds. Starlette TestClient emits an AnyIO deprecation warning; tests succeed. Neither warning has been represented as an error-free dependency audit.

## Executed in GitHub Actions

[Platform checks run 39235334369](https://github.com/imfarzdfrh/cs2-companion/actions/runs/39235334369) passed both jobs: frontend typecheck/lint, 3 API-client tests, both production builds, Capacitor sync, 3 Chromium Playwright tests, 26 backend tests, and a PostgreSQL migration round trip.

[Captured UI screenshots](https://github.com/imfarzdfrh/cs2-companion/actions/runs/39235334369/artifacts/12179800268) cover mobile themes/pages and desktop/mobile website layouts. Representative captures were visually inspected. This is limited browser QA, not full accessibility, device or pixel-fidelity validation.

[Packaging checks run 39235327425](https://github.com/imfarzdfrh/cs2-companion/actions/runs/39235327425) passed: Gradle debug APK assembly and Docker Compose build/startup with successful HTTP checks for backend, mobile and website.

An archived debug APK from [run 39235327425](https://github.com/imfarzdfrh/cs2-companion/actions/runs/39235327425) was build-verified only on its original historical commit (which used a non-routable placeholder API URL and predates Steam-only session gating). Build current source for a reachable backend; do not use that archived build to judge current behavior. No physical-device or emulator execution was performed for these builds.

## Not executed / unavailable

- Live Steam login and FACEIT API requests: no credentials or user login supplied.
- Live FACEIT webhook subscription delivery: not configured.
- Full accessibility, pixel-comparison and physical-device validation remain pending. Browser E2E and screenshot capture ran remotely as recorded above.
- PostgreSQL is unavailable locally; its migration round trip passed in CI.
- Docker is unavailable locally; Compose startup and HTTP smoke checks passed in CI.
- Android emulator/device run and release signing remain pending. The debug APK was assembled in CI.
- iOS build: no macOS/Xcode.
- Android and Docker packaging checks are tracked separately from the successful platform run above.

## Implemented versus remaining

| Domain | Working foundation | Remaining release work |
| --- | --- | --- |
| Mobile | Dashboard, themes, navigation, stats, history/details, catalog/favorites, profile, notifications | Broader browser QA, pixel fidelity, production artwork, full accessibility/device validation |
| Website | Separate SSR app, original hero/cards, theme preview, download status, FAQ and policy drafts | Broader browser QA, final operator policies and public deployment |
| Steam | Web OpenID verification, browser-bound state, session/CSRF, profile lookup | Real login test, native PKCE handoff/secure storage, account deletion/export |
| FACEIT | Public SteamID association, player/stats/history/detail adapters, caching/retries, snapshots | OAuth2/PKCE user-authorized flow, broader typed match contracts, live provider validation |
| Statistics | Lifetime cards, observed ELO chart, snapshot period filtering, normalized match player performance | Map-performance UI, richer milestones, average kills/KR where available, per-match ELO only with valid source |
| Catalog | Three original concepts, categories, search, local/server favorites, honest 2D preview | Authorized actual skin metadata/assets, collections/rarity/wear facets, legitimate price adapter |
| Steam inventory | Paged public inventory, categories, search/filters, details, private/limited/stale states ([INVENTORY.md](INVENTORY.md)) | Acceptance test with a real account, behaviour under Steam's rate limit, review of Valve's terms |
| Notifications | Authenticated allowlisted webhooks, participant lookup, deduplication, persisted read state, sync alerts | Push token/device registrations, transactional delivery/outbox logs, FCM dispatch, delivery tests, foreground sound/vibration |
| Match acceptance | Explicit unsupported state and feasibility report | Only revisit with documented authorization and real end-to-end proof |
| Native | Android source, vector icon/splash, safe-area CSS, back handling, navigation deep link | Device test, secure native login, push, distribution signing |
| Operations | Migrations, Dockerfiles/Compose, CI definitions, environment examples | Distributed rate limiting/cache, worker locking, cleanup jobs, ingress limits, backups/restore tests, observability |

The SVG illustrations follow the color/layout direction but are not pixel-accurate substitutes for the supplied cinematic reference art. No UI screenshots have been manufactured or labeled as captured screens.

## Repository audit

Canonical repository was empty and a minimal main README baseline was created. All implementation belongs to `feat/full-platform-foundation`. The old `cs2-companion-site` returned 404 through the owner's connected account; its contents could not be audited or reused. No old-repository changes were made.


