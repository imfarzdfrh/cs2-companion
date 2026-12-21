# Verification report — 2026-12-21 (Steam-only sessions, demo mode removed)

Branch: `arena/588c7b3a-cs2-companion`. This section is the verification result for this branch's changes. The original 2026-10-19 report is preserved at the bottom as historical context; its test counts, CI run links and notes (such as PostgreSQL being unavailable locally) describe that older commit, not this branch.

## Summary of changes on this branch

- Removed demo mode end-to-end: no demo/guest route or screen, no `store.demo` / `startDemo` / `demoMatches` state, no `cs2-demo` or `cs2-favorites` localStorage persistence, no `DEMO_MODE` / `demo_mode` backend setting, and no `demo` flag in `/v1/capabilities` (capabilities are now `steam`, `faceit`, `inventory`, `push`, `matchCompanion`). Skin concept catalog items are explicitly non-owned, unpriced game renders.
- Steam OpenID with a server-verified HttpOnly `cs2_session` cookie is the single sign-in path. Global middleware (`apps/mobile/app/middleware/auth.global.ts`) and a global `auth.global` route gate guard all app screens and redirect anonymous/expired sessions (`401`) to `/welcome`. `/welcome` offers only **Continue with Steam**, allowlisted `auth_error` messages (never raw query strings or tokens), and duplicate-click protection while handing off.
- Session state is verified via `/v1/me` (`stores/companion.ts`); `localStorage` only stores `cs2-theme` (`dark`/`light`/`system`). All favorites server mutations require CSRF and are fenced by `sessionEpoch` so logout, account switch or starting Steam login cancels in-flight and queued favorites writes from the previous session. Failed logout (`5xx`/network) or rejected CSRF (`403`) keeps the user signed in with an honest toast; mid-session `401` expires once with a single toast and redirect to `/welcome`.
- Network/5xx failure while checking `/v1/me` at startup shows a session verification error screen (`role="alert"`) with **Try again** instead of silently signing in or redirecting to login.
- Honest FACEIT states: `409` (or `faceitId: null` where applicable) shows `FaceitEmpty.vue` ("Connect your FACEIT account", link to `/profile`); empty history `{items: []}` shows an empty state with 0 `.match-row`; provider `5xx`/network errors show section-local error messages with **Try again**, never substitute numbers.
- Preserved dark charcoal/navy + amber/gold palette, Barlow Condensed typography and self-hosted weights, `BrandMark` logo (`CS2 Companion logo`), and viewport-fixed bottom navigation without horizontal overflow at 320–430px. Kept all honest product limitations (not affiliated with Valve/FACEIT; no Steam inventory ownership/pricing; no remote match acceptance or native push; no verified public APK; browser-only Steam OpenID).
- Two real client rendering bugs were caught by the new Playwright suite and fixed:
  1. `app.vue` gated the shell on `useRoute()` (`nuxtApp._route`), which Nuxt 4 delays until `<NuxtPage>` mounts the new page. When the splash hid `<NuxtPage>` after an auth redirect, route sync deadlocked on the splash screen. `app.vue` now gates on `router.currentRoute.value`.
  2. With `ssr: false`, Nuxt mounts Vue only after initial async middleware resolves, so `<div id="__nuxt">` was blank during a slow `/v1/me` check. Added `apps/mobile/app/spa-loading-template.html` with the same branded `.brand-splash` markup so cold starts show the brand splash (and `CS2 Companion logo`) immediately, replaced cleanly on mount.

## Executed locally (2026-12-21)

Sandbox environment: Node `v22.22.3`, pnpm `11.25.0`, Python `3.11` virtualenv (`/tmp/cs2-backend-venv`), disposable local PostgreSQL instance (`/tmp/pgdata`, pgserver), and a locally available Chromium `141` binary (`/tmp/chromium-local/dist/chromium`). Playwright's online browser installer (`playwright install`) could not download browsers due to sandbox network restrictions, so the 55 browser tests below were executed against the local Chromium executable with a temporary runner config under `/tmp` (repo `playwright.config.ts` remains portable and unchanged).

| Check | Result |
| --- | --- |
| Backend `pytest -q` (with `PG_TEST_DATABASE_URL` and `SEEDED_PG_DATABASE_URL` set to the local PostgreSQL instance) | **PASS — 132 passed** (includes real-PostgreSQL concurrency tests, seeded PostgreSQL migration test, a real `uvicorn` subprocess HTTP test on SQLite verifying startup/logging without leaking secrets, 9 Steam session-flow tests and 2 OpenAPI contract tests). One upstream Starlette `TestClient` deprecation warning. |
| Python syntax check (`python -m compileall -q app alembic tests`) and lint (`ruff check --select E9,F`) | **PASS** |
| PostgreSQL `alembic upgrade head` → `downgrade base` → `upgrade head` on a fresh disposable database (dropped afterwards) | **PASS** |
| `docs/openapi.json` equals `app.openapi()` (also asserted by `backend/tests/test_openapi_contract.py`, which pins the exact public/auth route set and capabilities keys) | **PASS** |
| `pnpm typecheck` (`nuxt typecheck` in both `@cs2/mobile` and `@cs2/website`) | **PASS** |
| `pnpm lint` (`eslint .` in both apps) | **PASS** |
| `pnpm test` (`node --test tests/*.test.ts`) | **PASS — 19 tests** (13 pre-existing API-client/map/pagination tests + 6 new tests in `tests/session-auth.test.ts` covering protected-route matching, allowlisted `auth_error` copy, FACEIT `409` detection and static/runtime zero-demo, `cs2-theme`-only storage and config/type cleanliness) |
| `pnpm build` (mobile static `nuxt generate` + website SSR `nuxt build`) | **PASS**. Verified `apps/mobile/.output/public/index.html` and `200.html` include the initial `brand-splash` markup; minified production JS chunks contain zero `cs2-demo`, `startDemo`, `demoMatches` or `demo_mode` strings. |
| Browser Playwright suite (repo specs in `tests/e2e/`, running against local dev servers on ports 3000 and 3001 with intercepted `/v1/*` HTTP responses, using Pixel 7 device profile from repo config) | **PASS — 55 passed** |
| Repo-wide `demo`/`دمو`/`cs2-demo` sweep and `localStorage` audit | Runtime (`apps/*/app`, `packages`, `backend/app`, `backend/alembic`) has **zero** `demo` references; only negative test assertions and explicit "no demo/guest mode" notes in docs mention the word. Runtime `localStorage` usage is only `cs2-theme` (`cs2-theme` persistence verified across reload in dark/light modes). |

Playwright breakdown (55 passed, zero `waitForTimeout` calls anywhere in `tests/e2e` — concurrency tests use deferred promises resolved by intercepted route handlers):

- `tests/e2e/auth.spec.ts` — **25 tests**: the 23 numbered areas below plus 2 extra tests (Steam button loading/pending state + 3 rapid clicks triggering `beginSteamLogin` once; browser back after logout staying on `/welcome`).
  1. Startup without session → `/welcome`, Steam link only, no shell, no private API calls, zero `cs2-demo`/`cs2_session`.
  2. Startup with valid session → `/` Dashboard directly (no login flash); visiting `/welcome` redirects to `/`.
  3. Startup with expired cookie (`401` from `/v1/me`) → `/welcome`, no profile or shell.
  4. Steam login button handoff (intercepted OpenID handoff setting mocked HttpOnly `cs2_session` cookie) → `/` with real mocked stats; no token/CSRF in URL or `localStorage`.
  5. Steam login failures (`failed`, `cancelled`, `expired`, `unavailable`, `invalid`) → `/welcome?auth_error=...` with allowlisted `role="alert"` text, Steam link visible, no session; no spinner stuck.
  6. Steam callback result handling (forged `state` rejected → `auth_error=invalid` and no session; valid callback → HttpOnly cookie + `/`; untrusted HTML `auth_error` query renders nothing).
  7. Client-side `router.push` to all protected routes (`/stats`, `/matches`, `/inventory`, `/profile`, `/notifications`, `/companion`) while anonymous → `/welcome`.
  8. Direct URLs to `/`, `/stats`, `/matches`, `/matches/:id`, `/inventory`, `/profile`, `/notifications`, `/companion` while anonymous with pre-seeded fake `localStorage` flags (`cs2-demo`, `cs2-user`, `cs2-auth`) → `/welcome` with no data.
  9. Reloading protected pages with a valid session keeps URL, account nickname, SteamID and stats.
  10. Closing and reopening a tab with session cookie in the browser context (and `localStorage` cleared) restores session; a fresh context without cookie still goes to `/welcome`.
  11. Logout revokes on server (CSRF header verified), redirects straight to `/welcome`, clears `profile`, `favorites`, `authStatus` and storage, and protected navigation is blocked afterwards.
  12. Three concurrent `401`s → single expiry, exactly one `/welcome` navigation (`$router.afterEach` counter), one `'Your session expired. Please sign in again.'` toast, no profile left.
  13. Delayed `refreshProfile()` response after logout resolves to `null` and cannot restore nickname/profile.
  14. In-flight favorites PUT and queued toggle during logout are fenced: zero post-logout writes, `favorites: []`.
  15. Switching from account A (stats, favorites, nickname) to account B (no FACEIT linked) leaks nothing: B sees its own SteamID/nickname, `FaceitEmpty`, only its own favorites, never A's ELO/favorites.
  16. Malformed `200` `/v1/me` payloads (missing `steamId` or `csrf`, `{}`) are never accepted as a session → session error + **Try again**.
  17. Network failure (`abort`) during `/v1/me` → brand splash while pending → `role="alert"` "Couldn’t verify your session" + **Try again**, not `/welcome` and not Dashboard.
  18. Network recovery + **Try again** revalidates `/v1/me`, resolves splash, lands on requested `/stats` with real stats and nav.
  19. Missing linked FACEIT (`409` on `/v1/stats`, `/v1/matches` + `faceitId: null`) → `FaceitEmpty` ("Connect your FACEIT account", **Connect FACEIT** → `/profile`); no rank/elo numbers, 0 `.match-row`; partial FACEIT stats render real ELO with `—` for missing metrics.
  20. Empty match history `{items: []}` → honest empty state (`0 of 0 loaded`, `No matches found...`), 0 `.match-row`, no "Load more", no error alert; Dashboard shows honest empty message; Stats shows no snapshot chart when there are 0 snapshots.
  21. `503` stats and matches errors show separate section messages + **Try again** (recovering stats leaves matches error visible, no `1,842` sample values); slow in-flight matches request shows `.skeleton[role="status"]`.
  22. Initial static SPA shell contains only neutral brand splash (no user/demo markup on `/`, `/profile`, `/stats`, `/welcome`); MutationObserver render timeline on delayed `401` goes splash → Steam login (never account content) and on delayed `200` goes splash → account (never Steam login); website (`:3001`) renders real SSR heading with zero hydration console/page errors.
  23. Legacy `cs2-demo` localStorage flag has no effect; no `/demo` route exists (`router.getRoutes()` has none and `router.resolve('/demo').matched` is empty; navigating to `/demo` renders Nuxt's `Page not found: /demo` with no shell/data); store has `demo === undefined`, `startDemo === undefined`, `demoMatches === undefined`.
- `tests/e2e/hardening.spec.ts` — **19 tests**: failed/CSRF-rejected logout retry semantics, `403` never logs out (stats error keeps matches visible and shell intact), mid-session `401` once without loop, independent stats/matches failure recovery, pagination single-flight/dedupe/filter honesty/offset-1000 cap/failed-page retry, delayed favorites hydration queueing, late `refreshProfile` after logout, simultaneous `401` single invalidation, favorites fences on logout (late `204`/`503`), account-switch fences for A's writes before B's session (late `204`/`503`), `beginSteamLogin` cancelling toggles queued during hydration, failed hydration blocking writes, match A/B detail route race (`loadVersion`), pagination dedupe + offset retry.
- `tests/e2e/companion.spec.ts` — **10 tests**: authenticated 5-tab navigation, theme (`cs2-theme`) + server-backed favorites, honest website download page (`No verified public APK is available.`, source instructions, no demo text), 320–430px horizontal-overflow checks across pages and themes, viewport-fixed bottom nav and welcome outside shell (`/welcome/` trailing slash too), welcome content reachable on short viewports, inventory preview modal fixed to viewport, defensive handling of non-object `settings` in profile, brand splash leading only to Steam login, real dashboard metrics (`Performance`, `.match-row`, snapshot chart link, `1.20` real mocked KD).
- `tests/e2e/typography.spec.ts` — **1 test**: Barlow Condensed self-hosted fonts only, exact 2 font preloads, computed font-family and weights across `.player-identity h1` (700), `.stat-card strong` (700), `.rank-level strong` (800), `.rank-value strong` (800), `.match-result b` (800), `.bottom-nav a` (600), and Barlow Condensed on Nuxt 404 `.font-sans` fallback with zero page/console errors.

Dev-server preview note: `vite.server.allowedHosts` includes `'.e2b.app'` in both `apps/mobile/nuxt.config.ts` and `apps/website/nuxt.config.ts` so Arena's `*.e2b.app` HTTPS previews are accepted (verified HTTP 200 locally with an `e2b.app` `Host` header on ports 3000 and 3001). GitHub-hosted Actions status for this commit is reported on the pull request checks (the exact commands listed in the updated `.github/workflows/ci.yml` were verified locally above).

## NOT verified live (important limits)

- **No live Steam or FACEIT network calls were made.** The sandbox has no real `STEAM_API_KEY`/`FACEIT_API_KEY` or user account authorization, and browser E2E ran with all `localhost:8000/v1/*`, `http://localhost:8000/v1/auth/steam` handoff and callback responses **intercepted locally in Playwright**. Real `steamcommunity.com/openid/login` redirect flow with a live Steam account, real callback URL registration/domain, and live `open.faceit.com` stats/history/detail responses (including real account-level rate limits and partial data) remain **untested live** — backend Steam OpenID verification tests likewise mock Valve's verification response.
- **Production cookie/SameSite behavior on HTTPS cross-site or cross-subdomain deployment** is not verified live (tested with mock cookies on local origins; `SECURE_COOKIES=false` locally).
- **Live FACEIT webhook deliveries from FACEIT servers** were not received (only local secret/header handling and unit tests).
- **Native Android/iOS execution, WebView Steam login, push notifications and remote match acceptance** were not run. Android source exists, and an archived historical debug APK built in an older CI run exists, but **no verified public APK is available for download** and no APK/device or emulator run was performed here. Steam login works in the browser (Steam OpenID); native in-app WebView Steam login is **not** claimed to work.
- Physical-device QA, screen-reader accessibility audit and pixel-accurate design comparison were not performed; browser layout checks cover 320–430px viewports in Chromium.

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
| Catalog | Three original concepts, categories, search, local/server favorites, honest 2D preview | Authorized actual skin metadata/assets, collections/rarity/wear facets, legitimate price adapter and actual inventory ownership |
| Notifications | Authenticated allowlisted webhooks, participant lookup, deduplication, persisted read state, sync alerts | Push token/device registrations, transactional delivery/outbox logs, FCM dispatch, delivery tests, foreground sound/vibration |
| Match acceptance | Explicit unsupported state and feasibility report | Only revisit with documented authorization and real end-to-end proof |
| Native | Android source, vector icon/splash, safe-area CSS, back handling, navigation deep link | Device test, secure native login, push, distribution signing |
| Operations | Migrations, Dockerfiles/Compose, CI definitions, environment examples | Distributed rate limiting/cache, worker locking, cleanup jobs, ingress limits, backups/restore tests, observability |

The SVG illustrations follow the color/layout direction but are not pixel-accurate substitutes for the supplied cinematic reference art. No UI screenshots have been manufactured or labeled as captured screens.

## Repository audit

Canonical repository was empty and a minimal main README baseline was created. All implementation belongs to `feat/full-platform-foundation`. The old `cs2-companion-site` returned 404 through the owner's connected account; its contents could not be audited or reused. No old-repository changes were made.

