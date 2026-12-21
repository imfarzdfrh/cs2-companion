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

## Residual risk accepted (documented, not hidden)

- **2 moderate `minimatch` advisories remain** in the ESLint dev chain
  (`eslint-plugin-import-x@4.17.1` requires minimatch 10's `makeRe`).
  Impact: ReDoS/glob-pattern issues triggered only by patterns in this
  repository's own trusted lint configuration, executed by developers, never
  shipped. Revisit when `eslint-plugin-import-x` supports minimatch 11.
- Overrides are a maintenance liability: when a parent releases a range that
  includes the fix, remove the corresponding override. Re-run `pnpm audit`
  and `pip-audit` on every dependency change.

## Verification evidence

- `pnpm audit` → "No known vulnerabilities found" was **not** claimed; final
  state is 2 moderate dev-only advisories (above).
- `pnpm typecheck`, `pnpm lint`, `pnpm test` (8 tests), `pnpm build`
  (mobile static + website SSR) — pass locally and in CI.
- `pytest -q` — 75 passed + 1 skipped locally (Python 3.11 sandbox; the
  skip is the PostgreSQL seeded-migration test, which CI runs on 3.12 with
  `SEEDED_PG_DATABASE_URL` set). Includes ELO concurrency, FACEIT cache/
  retry/cancellation, sensitive-logging, CORS/cookie/Steam-callback, a
  real-socket Uvicorn log-hygiene test, and seeded SQLite migration tests.
- CI (`.github/workflows/ci.yml` + packaging workflow): frontend job
  (typecheck/lint/node tests/builds/Playwright E2E), backend job (pytest +
  seeded PostgreSQL migration + alembic round-trip), and Docker Compose
  build/smoke — all green on the PR head before the review fixes; re-run on
  the final head is required before merge (see PR #7 checks). Playwright
  and the browser download cannot run in the local sandbox, so E2E evidence
  is CI's, not local.
