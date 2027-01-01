# Dependency security audit

## Phase 01 current result — 2027-01-01

Scope: the mobile-web release surface (Nuxt apps + FastAPI backend), based on
`main` `83b5e1dd0bfca20b5b1f025470c1b287ae0406e0`. Method: `pnpm audit --json`
before/after, `pip-audit -r backend/requirements.lock.txt`, then typecheck,
lint, node tests, production builds, Playwright, pytest and OpenAPI checks.

| Ecosystem | Before this Phase 01 change | Current result |
| --- | --- | --- |
| npm (`pnpm audit`) | 24 advisory records: 6 low, 11 moderate, 7 high, 0 critical | **No known vulnerabilities found**; `pnpm audit --audit-level=low` exits 0 |
| PyPI (`pip-audit` on lockfile) | Historical findings were remediated before this phase | **No known vulnerabilities found** with pip-audit 2.10.1 |

The earlier rounds below are retained as historical audit evidence. Their
intermediate “two minimatch advisories” status is not the current result.

## Phase 01 remediation

Targeted overrides in `pnpm-workspace.yaml` replace the previous partial
patches; no direct application dependency or major-version rewrite was made.
`eslint-plugin-import-x` is updated within its existing 4.x line to 4.20.5,
which supports minimatch 11. A blanket minimatch override without that plugin
update was rejected because older import-x releases import the removed
`makeRe` export.

| Package | Previous locked example | Current remediation |
| --- | --- | --- |
| `minimatch` | 10.2.6 / 11.0.19 | 11.0.25 for the vulnerable ranges |
| `@isaacs/nonrecursive-glob-match` | 1.1.9 | override floor 1.1.11; lock resolves 1.1.14 |
| `glob` | 14.0.9 | 15.0.14 for the affected range |
| `js-yaml` | 4.3.2 | 4.3.3 |
| `node-forge` | 1.4.5 | 1.5.0 for the affected range |
| `postcss-selector-parser` | 7.1.6 | 7.1.8 |
| `tar` | 8.1.10 | 8.2.2, including the later low-severity advisory |
| `eslint-plugin-import-x` | 4.17.1 | 4.20.5 (compatible minimatch 11 consumer) |

CI now runs `pnpm audit --audit-level=low` and pinned
`pip-audit==2.10.1` against `backend/requirements.lock.txt`. Packaging also
runs for pull requests and includes `pnpm-workspace.yaml` in its path filters.

## Archived production-exposure analysis (2026-12-20)

The following sections through Round-4 are historical evidence from earlier
reviews, not a claim about the current dependency tree.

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

## Current residual risk (documented, not hidden)

- “No known vulnerabilities found” is a point-in-time result from the two
  audit tools, not a guarantee that no vulnerability exists. Re-run both
  audits after dependency or lockfile changes.
- The overrides are a maintenance liability. When a parent release includes
  a patched range, review and remove the corresponding override rather than
  carrying it indefinitely. The minimatch override required the compatible
  import-x upgrade; do not revert only that plugin update.
- Most flagged frontend packages are build/test tooling rather than browser
  runtime code. This is an exposure observation, not a reason to skip the
  audit or to claim that backend production dependencies are risk-free.
- Local PostgreSQL-gated tests and Docker Compose execution remain
  unexecuted in this sandbox; their CI results must be checked on the final
  pushed head. No live Steam/FACEIT requests or physical-device tests were
  performed.

## Current verification evidence — Phase 01 working tree

- `pnpm audit --audit-level=low`: **pass, no known vulnerabilities**.
- `pip-audit -r backend/requirements.lock.txt` (pip-audit 2.10.1): **pass, no
  known vulnerabilities**.
- `pnpm typecheck && pnpm lint && pnpm test`: **pass; 40/40 unit tests**.
- `pnpm build`: **pass** for mobile static generation and website SSR.
- Playwright using the temporary local Chromium runner: **119 passed**;
  the inventory grid test also passed **20/20 repeats**. The temporary
  runner is not committed; CI uses the portable Playwright configuration.
- Backend `pytest -q -rs`: **547 passed, 23 skipped** (the skips require
  PostgreSQL test URLs). Python compilation and the standalone OpenAPI
  contract tests passed; generated OpenAPI matched `docs/openapi.json`.
- Disposable SQLite Alembic `upgrade head → downgrade base → upgrade head`:
  **pass**, current head `0008`. This is not a PostgreSQL migration result.

The historical CI commands and results above are archived and must not be
represented as execution on this Phase 01 head.
