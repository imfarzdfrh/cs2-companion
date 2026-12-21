# Dependency security audit — 2026-12-20

Scope: the mobile-web release surface (Nuxt apps + FastAPI backend). Method:
`pnpm audit --json` before/after, `pip-audit -r backend/requirements.lock.txt`
before/after, then typecheck/lint/node tests/production builds (frontend) and
the pytest suite (backend, Python 3.11 locally; CI uses 3.12).

## Before → after

| Ecosystem | Before | After |
| --- | --- | --- |
| npm (`pnpm audit`) | 77 advisories: 3 critical, 33 high, 30 moderate, 11 low | **2 moderate** (both `minimatch`, dev-only, see below) |
| PyPI (`pip-audit` on lockfile) | 18 findings in `starlette`, `certifi`, `pytest` | **No known vulnerabilities found** |

## What was actually exposed in production before the fix

Severity counts alone overstate production risk for this repo, because most
flagged packages never run in production:

- **Mobile web (production)** is a static export served by nginx. Vite, Nuxt
  dev tooling, `ws`, `node-forge`, `tar`, `glob`, ESLint and Capacitor native
  code are build-time only and are not present in `apps/mobile/.output`.
- **Website (production)** SSR output was inspected:
  `apps/website/.output/server/package.json` contains Vue/Nitro runtime
  packages only — no `vite`, `node-forge`, `listhen` or `ws`.
- **The real production exposure was the Python backend**: `starlette 0.46.2`
  (via FastAPI 0.115.12) had multiple advisories with fixes in 0.47.2–1.3.1,
  and `certifi 2026.7.22` was behind its fix. Those run on every request.

## Changes made

### Frontend (pnpm)

- `nuxt 4.6.2 → 4.6.4` in both apps: the last patch of the current minor line,
  covering the patched thresholds (4.6.3/4.6.4) of the `@nuxt/nitro-server`,
  `@nuxt/vite-builder`, `@nuxt/vite-server` and `@nuxt/schema` advisories.
  Nuxt 4.7.1 was deliberately **not** adopted now (minor line with additional
  Rolldown peer changes); revisit separately.
- Vite is transitive via Nuxt/Tailwind. Parent ranges (`^8.3.5`) allowed the
  patched line but resolution still landed on 8.3.4, so an override pins the
  vulnerable range to `8.4.4` (fixes the dev-server RCE advisory, GHSA-p4f5-76q4-ffq7
  class). This matters because `dev:lan` binds `0.0.0.0` for phone testing.
- Capacitor suite updated within the 8.x line (`8.2.0 → 8.7.1`, app `8.1.2`,
  browser `8.0.5`) to clear GHSA-rvm3-566m-v7fv (patched ≥ 8.3.5). No APK work
  was done in this phase; the bump only keeps the lockfile patched.
- `@nuxt/cli 4.0.3` via override (non-security): cli 4.0.1 crashes
  `nuxt dev` when `@nuxt/schema` 4.6.4 resolves `devServer.host` to `{}`
  with no `HOST` env (`options.hostname.toLowerCase is not a function`);
  4.0.3 adds the `typeof === "string"` guard. Found via the Playwright
  `webServer` startup failure in CI; both dev servers verified locally
  after the bump (HTTP 200).
- `pnpm-workspace.yaml` **overrides** force patched releases for transitive
  packages whose parent ranges exclude the fix: `cross-spawn 7.1.2`,
  `esbuild 0.28.2`, `semver 7.8.6` / `6.3.2`, `serialize-javascript 7.1.5`,
  `terser 5.51.4`, `ws 8.23.4`, `node-forge 1.4.5`, `glob 14.0.9`,
  `tar 8.1.10`. Each override uses a version selector so already-patched
  instances are untouched. A global `minimatch 11` override broke ESLint
  (`eslint-plugin-import-x` imports `makeRe`, removed in minimatch 11), so it
  is scoped to `@eslint/config-array>minimatch` only.

### Backend (pip)

Updated within existing major lines where possible, then re-locked:
`fastapi 0.115.12 → 0.168.3` (pulls `starlette 1.11.2`), `uvicorn → 0.58.0`,
`sqlalchemy → 2.0.59`, `pydantic-settings → 2.16.4`, `psycopg → 3.2.13`,
`certifi → 2026.11.20`, `pytest → 9.2.0`, `pytest-asyncio → 1.5.0`.
`alembic`, `httpx` unchanged. All backend tests pass on the new lockfile;
OpenAPI generation verified (18 paths).

## Post-review corrections (independent review, same day)

An independent review of this PR requested corrections before merge; they are
recorded here so the audit matches the final head. Dependency-relevant items:

- The `@nuxt/cli 4.0.3` override above (dev-server crash found by CI's
  Playwright `webServer`) is part of the lockfile audit surface: re-running
  `pnpm audit` after it still shows only the 2 residual `minimatch`
  advisories below.
- `pip-audit` was re-run against the rebuilt lockfile after the backend bump
  and after every subsequent change in this PR: no known vulnerabilities.
- No new runtime dependencies were added by the review fixes; the seeded
  migration tests and the real-Uvicorn integration test use only packages
  already in the lockfiles (subprocess `alembic`/`uvicorn`, stdlib
  `sqlite3`/`socket`).

Non-dependency review fixes shipped alongside (details in commit messages):
honest ELO backfill policy (legacy rows `faceit_id=NULL`, owner captured in
`users.legacy_faceit_id`), explicit PostgreSQL lock release and SQLite
WAL/busy-timeout handling, strict ELO/skill-level validation, atomic
snapshot+notification writes, short FACEIT TTLs for unfinished matches,
cancellation-safe request coalescing, full `Retry-After` parsing
(delta-seconds and HTTP-date), CORS/`Secure`-cookie/Steam-callback tests,
a real-socket Uvicorn no-secret-in-logs test, seeded migration tests on
SQLite (locally) and PostgreSQL (CI), and a merge of `main` (PR #6 tactical
redesign) preserving that design byte-for-byte.

## Round-2 remediation (second independent review)

The second review returned BLOCK on the previous head; the findings and
their fixes (same PR, no UI redesign, no new dependencies):

- **Historical attribution (P1):** the `users.legacy_faceit_id` mechanism
  was removed entirely. The account linked at migration time is not
  evidence for rows recorded earlier (the user may have switched accounts
  before the migration). Pre-0002 snapshots keep `faceit_id=NULL` forever:
  preserved in the database, never shown in an account chart, never
  counted by interval checks. Migration 0002 no longer creates the column;
  its downgrade drops attribution metadata permanently and is documented
  as disposable-databases-only (the release checklist's earlier
  downgrade-based rollback advice was replaced with restore-from-backup).
- **SQLite atomicity (P1):** WAL/busy-timeout/retry alone did not make
  check-then-insert atomic (reproduced: recording for the previous account
  after a relink, and pairs one second apart across dedupe-bucket
  boundaries). Recording now starts with an explicit `BEGIN IMMEDIATE` on
  a fresh session — link validation, interval check, insertion and the
  companion notification write share one write transaction — while
  PostgreSQL keeps its per-user `SELECT ... FOR UPDATE` (now with a
  bounded `lock_timeout`) and the unique `dedupe_key` remains as a
  secondary safeguard. Deterministic regression tests use independent
  connections with barriers/events: unlink during recording, relink
  during recording, adjacent-bucket race, API-style vs worker-style
  simultaneous recording, notification-failure rollback, and retry after
  lock contention; mirrored against real PostgreSQL in CI.
- **Event-loop blocking (P1):** `/v1/stats` no longer runs synchronous DB
  recording on the event loop. It offloads to a worker thread with its
  own properly scoped session (never shared with the request session),
  bounded by a 10s wait; the thread always closes its session, releasing
  locks on every path. Recording remains best-effort and can never break
  the stats response.
- **FACEIT cache completeness (P2):** the 1-hour TTL is now gated on
  payload completeness, not just on the caller's FINISHED claim. A
  finished match whose statistics are still publishing (HTTP 200 with
  empty/partial rounds) is cached at most 60s; the long TTL applies only
  once rounds/maps/players are actually present. The gate is intrinsic to
  the resource, so concurrent short- and long-TTL callers sharing one
  coalesced fetch store identically. `Retry-After` beyond the 30s inline
  cap now fails fast with 503 instead of clamped early retries.
- **Sensitive-data completion (P2):** SQLAlchemy engine/pool loggers are
  pinned to WARNING, engines are created with `echo=False` and
  `hide_parameters=True`, and a global `SQLAlchemyError` handler returns a
  generic 500 while logging only the exception class name — parameter-
  bearing exception text (which embeds bound CSRF/session-adjacent values)
  no longer reaches responses or logs. Covered by failure-injection tests
  (direct handler + through a real endpoint) alongside the existing
  real-Uvicorn log-hygiene test. The release checklist now also mandates
  reverse-proxy access-log query-string redaction for the Steam callback,
  since application-level redaction cannot cover the proxy's own logs.
- **Audit documentation (P2):** residual-risk section above corrected
  (minimatch chains, build-time-only evidence); `pnpm audit` and
  `pip-audit` re-run on the round-2 head (2 moderate minimatch, backend
  clean). No unrelated dependency upgrades were made.

## Round-3 remediation (focused review)

Four remaining findings on the round-2 head; fixes preserve all accepted
round-1/2 behaviour:

- **Pool starvation (R3-F01):** `/v1/stats` now captures immutable
  primitives (`user.id`, linked FACEIT id) and rolls back the request
  session — releasing its pooled connection — *before* any network awaits
  or the recording worker thread. Previously each concurrent stats
  request held its auth connection while its recording thread waited for
  a second one from the same pool. A new PostgreSQL API-level regression
  squeezes the pool to one connection across 4 concurrent requests and
  asserts bounded latency plus exactly one recorded snapshot.
- **Completeness strictness (R3-F02):** `match_stats_complete` now
  requires *every* team in *every* round to have players and *every*
  player to carry a non-empty `player_stats` dict, and `Map` must be a
  non-empty string (malformed values such as numbers are incomplete).
  One populated + one empty team is therefore short-TTL only.
- **Cross-request Retry-After (R3-F03):** the client keeps a bounded
  process-local cooldown (cap 300s, injectable clock): after a 429 with a
  parseable Retry-After, subsequent uncached requests fail fast with a
  generic 503 instead of immediately hitting upstream again; fresh cached
  responses still serve; the next success clears the cooldown. No
  distributed infrastructure added.
- **Migration-test safety (R3-F04):** the seeded PostgreSQL migration
  test no longer deletes rows in the database named by
  `SEEDED_PG_DATABASE_URL`. That URL is now only an admin endpoint: the
  test CREATEs a uniquely named ephemeral database, verifies
  `current_database()` before every destructive step, and DROPs it in
  `finally` (skipping cleanly if it cannot create one).

## Round-4 remediation (rate-limit cooldown hardening)

The round-3 cooldown could still be bypassed (R4-F01): a fetch queued
on the upstream semaphore issued its attempt without rechecking, and a
concurrent success cleared another request's deadline. Fixes in
`faceit/client.py`: the cooldown is rechecked after semaphore
acquisition and before *every* upstream attempt (retries included);
successes no longer clear the deadline (it stands until the clock
passes it); cooldown rejections return a generic 503 with a
`Retry-After` header. Fresh cache hits and coalescing are preserved.
Deterministic regressions cover queued-fetch bypass, concurrent-success
clearing, and retry-vs-concurrent-cooldown interleavings with a
controlled clock and mocked transport.

## Residual risk accepted (documented, not hidden)

- **2 moderate `minimatch` advisories remain** (GHSA-g3hv-75wg-m249,
  GHSA-c859-jr93-m5j4; both against `minimatch@10.2.6`). Correction to the
  original wording: the vulnerable instance is **not** limited to the ESLint
  chain. `pnpm audit` / `pnpm why minimatch` show it under multiple paths,
  including `nuxt > @nuxt/nitro-server > nitropack > archiver > readdir-glob >
  minimatch` (both apps) alongside the ESLint chains
  (`eslint`, `@typescript-eslint/*`, `eslint-plugin-import-x`, …).
  Production presence was verified on the round-2 head: the website SSR
  output (`.output/server/package.json`) contains neither `minimatch`,
  `readdir-glob` nor `archiver`, and neither build output contains the
  chain — it is build-time/tooling only (Nitro's build-time archiver use and
  the lint toolchain), never shipped runtime code. Impact is therefore
  limited to developer machines processing this repository's own trusted
  glob/lint configuration. It is not forced to minimatch 11 because
  `readdir-glob` and `eslint-plugin-import-x@4.17.1` rely on the minimatch
  10 API (`makeRe`, removed in 11) and would break; revisit when both move.
  Re-running `pnpm audit` on the round-2 head still shows exactly these 2
  moderate advisories, and `pip-audit` on the lockfile shows none.
- Overrides are a maintenance liability: when a parent releases a range that
  includes the fix, remove the corresponding override. Re-run `pnpm audit`
  and `pip-audit` on every dependency change.

## Verification evidence

- `pnpm audit` → "No known vulnerabilities found" was **not** claimed; final
  state is 2 moderate dev-only advisories (above).
- `pnpm typecheck`, `pnpm lint`, `pnpm test` (8 tests), `pnpm build`
  (mobile static + website SSR) — pass locally and in CI.
- `pytest -q` — 94 passed + 5 skipped locally (Python 3.11 sandbox). The
  skips are the PostgreSQL-gated tests (seeded migration + 4 concurrency
  tests), which CI runs on 3.12 with `SEEDED_PG_DATABASE_URL` /
  `PG_TEST_DATABASE_URL` set. Includes ELO concurrency/atomicity on
  SQLite, FACEIT cache completeness/retry/cancellation, sensitive-logging
  and DB-error sanitization, CORS/cookie/Steam-callback, a real-socket
  Uvicorn log-hygiene test, and seeded SQLite migration tests.
- Round-2 audits re-run: `pnpm audit` → 2 moderate `minimatch` (GHSA-g3hv,
  GHSA-c859; build-time only, see residual risk); `pip-audit -r
  backend/requirements.lock.txt` → no known vulnerabilities.
- CI (`.github/workflows/ci.yml` + packaging workflow): frontend job
  (typecheck/lint/node tests/builds/Playwright E2E), backend job (pytest +
  seeded PostgreSQL migration + alembic round-trip), and Docker Compose
  build/smoke — all green on the PR head before the review fixes; re-run on
  the final head is required before merge (see PR #7 checks). Playwright
  and the browser download cannot run in the local sandbox, so E2E evidence
  is CI's, not local.
