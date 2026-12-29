# CS2 Companion — Phase 03.1 / 03.1.1: Market Data & Pricing Engine

**Branch:** `arena/044527d9-cs2-companion` (session branch; PR #25 targets `main`)
**Phase 03.1 reviewed HEAD:** `5e0f07c8079b1c431eb089a88bcbebb10610dccc`
**Phase 03.1.1 code HEAD:** `63eb669b38a72c27c8124c12f12e7ad0b43ccd56`
**Phase 03.1.2 reviewed HEAD:** `15d5c0e60996d3e40561148cdeffd64a64b8e170`
**Approved base (`main`):** `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376`
**Provider state:** **disabled, unauthorized and fail-closed by default** — `MARKET_PRICING_PROVIDER_ENABLED=false`, `MARKET_PRICING_PROVIDER_AUTHORIZED=false`
**Steam Inventory provider:** unchanged and still disabled (`STEAM_INVENTORY_PROVIDER_ENABLED=false`, `STEAM_INVENTORY_PROVIDER_AUTHORIZED=false`)
**Status:** PR #25 stays **Draft**. Not merged, no live provider request, no trading automation, Phase 03.2 not started.

---

## 1. Phase 03.1 — what shipped, and what this document corrects

The pricing engine lives in `backend/app/services/pricing/` and is decoupled from the Steam Inventory provider:

| Module | Responsibility |
|---|---|
| `money.py` | `Decimal` → integer minor units; strict currency validation; BIGINT-safe bounds; missing values stay `None` |
| `identity.py` | Composite `skin_key` (`market_hash_name` or `market_hash_name::variant-slug`); StatTrak™/Souvenir/exterior/weapon without inference |
| `errors.py` | Typed `MarketError` (`code`, `detail`, `status_code`, `retry_after`) and the code→status table |
| `schemas.py` | Pydantic contracts for `/v1/market/*` |
| `limiter.py` | Persistent provider limiter: shared quota, monotonic cooldown, per-dataset pacing; memory mirror for tests |
| `cache.py` | Single-flight snapshot cache with validation, bounded stale retention and bounded memory |
| `service.py` | Orchestrator: currency policy, per-dataset refresh, variant ambiguity, fail-closed gates |
| `providers/base.py` | `MarketProvider` protocol + immutable snapshot types with precomputed indexes |
| `providers/disabled.py` | Default fail-closed provider |
| `providers/skinport.py` | Documented Skinport REST adapter (`/v1/items`, `/v1/sales/history`) |

**Corrections to the Phase 03.1 report.** Three claims in the original delivery report were not accurate and are withdrawn here:

1. *"Migration adds `market_items`, `market_price_snapshots`, `market_sales_aggregates` …"* — nothing ever wrote to those tables. Migration `0008` now creates only `market_provider_limiter` and `market_provider_pacing`; provider data storage is not authorized (§6) and snapshots are **memory-only** (`storageMode: "memory"`).
2. *"Bounded Brotli decompression"* — the decoder called `brotli.Decompressor.finish()`, which does not exist in `brotli 1.1.0`, so **every** valid Brotli response was rejected as malformed. The provider could never have returned a price.
3. *"Verification status: syntax compilation"* — that was not sufficient. The OpenAPI contract test failed in CI because the committed schema was not regenerated (CI run `52340607260`), and the migration/limiter tests were never executed locally. Both are fixed and executed now (§2, §7).

---

## 2. Repository and CI verification

| Item | Value |
|---|---|
| `origin/main` at review start | `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376` (no upstream advance between review start and this commit) |
| PR #25 head at review start | `5e0f07c8079b1c431eb089a88bcbebb10610dccc` |
| Working tree on review start | byte-identical to `5e0f07c` (verified file-by-file, then reset onto the commit) |
| `AGENTS.md` | **does not exist** in this repository (checked at root and within 3 levels) |
| Phase architecture docs read | `docs/PHASE03_MARKET_DATA_PRICING.md`, `docs/ARCHITECTURE.md`, `docs/PROVIDERS.md`, `docs/API.md`, `docs/PHASE02_INVENTORY.md`, `docs/INVENTORY.md` |
| Failed workflow | `Platform checks`, run `52340607260`, job `backend` (`161882675127`) |

### Root cause of the CI failure

Step 6 (`Backend syntax check and OpenAPI contract check`) failed; steps 7 (pytest) and 8 (Alembic) were skipped because the job aborts on the first failing step.

- `python -m compileall -q app alembic tests` **passes** (compilation never imports the Brotli decoder).
- `pytest -q tests/test_openapi_contract.py` **fails 2 tests**:
  - `test_committed_openapi_matches_running_app` — `docs/openapi.json` was never regenerated after the five `/v1/market/*` routes were registered.
  - `test_expected_api_surface_and_public_capabilities_contract` — the pinned route set was not updated.
- Reproduced locally before changing anything: `2 failed in 0.78s`, same assertion (`Extra items in the left set: /v1/market/...`).

Because step 7 never ran, three further failures were also hidden and are fixed here: `test_detector_events_migration.py::test_single_alembic_head_is_0007` (head is now `0008`) and `test_inventory_limiter_migration.py::test_limiter_migration_fresh_and_existing_sqlite` (the exact-table-set assertion compared against `head`, so `0008`'s tables broke it). The Inventory test keeps its strength: it now pins its upgrade target to `0007` — the revision it is actually testing — instead of weakening the assertion.

CI was **not** simply re-run: the schema was regenerated with the repository's generator (`app.openapi()` → `docs/openapi.json`), the contract's route set was updated for the five new routes, and the migration tests were corrected.

---

## 3. Findings (adversarial review of `5e0f07c`)

Reproduced before any fix. Every item below has a regression test named after it.

| ID | Severity | Finding | Reproduction (before fix) |
|---|---|---|---|
| **F1** | **Critical** | `DbMarketLimiter.reserve` did `SELECT` then an unconditional `UPDATE`, so simultaneous callers all passed the quota check | 16 threads, `budget=3` → **16 allowed**, stored `window_used=1` |
| **F2** | **Critical** | `start_cooldown` computed `max()` in Python from a possibly stale read → a longer cooldown could be overwritten by a shorter one | interleaved statements: 3600 s deadline → final **1010** s |
| **F3** | **Critical** | `brotli.Decompressor.finish()` does not exist in `brotli 1.1.0` → every valid Brotli body raised `provider_invalid_response`; the provider could never work | `_decode_brotli_bounded(brotli.compress(valid))` → `MarketError provider_invalid_response` |
| **F4** | High | One global `next_refresh_at` was shared by catalog and sales history, so a catalog refresh made sales history unrefreshable for a full interval | `reserve(catalog)@1000` then `reserve(sales)@1010` → denied `pacing`, `retry_after=320` |
| **F5** | High | Cancelling one waiting request cancelled the shared refresh (`await task` propagates cancellation) | caller A cancelled → caller B raised `CancelledError` |
| **F6** | High | No validation of `requirements.lock.txt`: CI/Docker install from the lock, which did not contain `brotli` at all | lock/test mismatch; the image would raise `decoder_unavailable` |
| **F7** | High | `to_minor_units` raised `decimal.InvalidOperation` on `1e30`/`1e400` (quantize before any bound check) → unhandled 500 on hostile provider data | `to_minor_units("1e30")` → traceback |
| **F8** | High | Empty or invalid provider payloads replaced a valid snapshot; no maximum stale retention; unbounded entry growth | good snapshot replaced by `"EMPTY-INVALID"`; stale data served forever |
| **F9** | High | `/v1/market/catalog\|items\|batch` were **unauthenticated**; only `/v1/capabilities`-style state should be public | `GET /v1/market/catalog` returned the provider error, not `401` |
| **F10** | High | An unknown `MARKET_PRICING_PROVIDER` reported `state=active` (with `provider="none"`) | `state=active`, `provider=none` |
| **F11** | Medium | Unsupported currencies were silently coerced to EUR (`XYZ` → EUR), mislabelling prices | `?currency=XYZ` accepted |
| **F12** | Medium | No application-side rate limit, no body/key length bounds for market routes | 100 000-char batch key and 5 000-char path key accepted |
| **F13** | Medium | Malformed `version` values (dict/int/empty) degraded to the **generic** key, merging distinct variants; `::` could be smuggled into a name/version making keys ambiguous | `parse_skin_identity(name, {"phase": 2})` → generic key; `"Weird::Name"` → `("Weird","Name")` |
| **F14** | Medium | Provider-supplied `item_page`/`market_page` URLs were forwarded to clients unvalidated (e.g. `javascript:`) | `market_page="javascript:alert(1)"` → returned verbatim |
| **F15** | Medium | Per-item currency was ignored, so a USD payload could be labelled EUR | `currency=USD` body with `?currency=EUR` accepted |
| **F16** | Medium | Conflicting duplicate provider rows resolved by "last writer wins"; no item-count cap | duplicates silently overwrote |
| **F17** | Medium | The whole catalog was re-sorted and re-lowercased for **every** request; Brotli decode + JSON parse ran on the event loop | O(n log n) per request |
| **F18** | Medium | A lost cooldown (limiter failure after a 429) was silently swallowed with `pass`, so the next request walked back into an active block | `_start_cooldown` failure ignored |
| **F19** | Low | `brotli` was imported lazily and never verified; `is_doppler_family` had a redundant clause; migration `0008` created three unused tables | static review |
| **F20** | Low | Provider service was built at import time, so flipping the owner flags at runtime kept the disabled provider while `capabilities()` reported `active` | static review |

---

## 4. Implemented fixes

### 4.1 Persistent limiter (`limiter.py`) — F1, F2, F4, F18
- **Atomic guarded reservation.** `reserve(dataset)` spends a quota unit with one statement: `UPDATE … SET window_used = window_used + 1 WHERE window_used < budget AND cooldown_until <= now`. The window roll is a second single statement. PostgreSQL serialises on the row lock; SQLite serialises writers. **No read-modify-write remains.**
- **Pacing is claimed last, in the same transaction.** `UPDATE pacing SET next_refresh_at = now + interval WHERE next_refresh_at <= now`; if the claim loses, the transaction rolls back and **returns the quota unit** — a refused refresh never burns provider budget.
- **Per-dataset pacing.** `market_provider_pacing` is keyed `(provider, dataset)`, so catalog and sales history refresh independently while the quota stays provider-wide (8 requests / 5 min across datasets, currencies, workers and replicas).
- **Monotonic cooldown in SQL.** `start_cooldown` is one statement computing `max(existing_deadline, now + backoff_expr)` with a `CASE`-based backoff (330 s doubling, capped at 3600 s) and is always raised — never lowered — to a `Retry-After` value. Strikes are incremented in the same statement and reset on success.
- **Configuration cannot weaken documented limits.** `Field(..., ge=300)` for windows and `le=8` for the budget, plus `effective_limits()` clamps again (`min(budget,8)`, `max(window,300)`), plus a 330 s floor on pacing. `Settings` rejects `MARKET_PRICING_MAX_REQUESTS_PER_WINDOW=50` outright.
- **Fail closed.** Any database error → `MarketLimiterUnavailable` → the request is **not sent**. No runtime DDL: a missing table fails closed and works again once `0008` has run. All calls are dispatched through `asyncio.to_thread` by the service.
- **No quiet cooldown loss.** If a cooldown cannot be persisted, the request is abandoned with `503 limiter_unavailable` instead of proceeding.

### 4.2 Refresh scheduling (`service.py`, `schemas.py`) — F4, F11, F20
- Separate caches, freshness windows and pacing slots per dataset (`MARKET_PRICING_CATALOG_REFRESH_SECONDS`, `MARKET_PRICING_SALES_REFRESH_SECONDS`, both ≥ 300 s).
- Authorization **and** cooldown are re-read immediately before the upstream call, not only at the start of the request.
- `EUR` stays the default; `MARKET_PRICING_CURRENCY_ALLOWLIST` (default `EUR`) decides what is resolvable, and anything else is rejected with `400 unsupported_currency` — never coerced. Additional currencies therefore cannot multiply upstream traffic unless the owner opts in.
- The service resolves its provider through a factory, so `capabilities()` reports the state the next request would actually use.

### 4.3 Skinport adapter (`providers/skinport.py`) — F3, F7, F14, F15, F16, F17
- **Correct Brotli API**: `Decompressor.process()` + `is_finished()`; a stream that ends before `is_finished()` is truncated (rejected), and trailing bytes after a finished stream are rejected. Verified against `Brotli 1.2.1` and `1.1.0` (identical API surface).
- **Bounded streaming**: compressed cap enforced chunk-by-chunk while reading (`16 MiB` default) and decompressed cap enforced before every buffer extend (`64 MiB` default). Decode + JSON parse run in a worker thread (`asyncio.to_thread`).
- **Encoding allowlist**: only `br` or identity; `gzip`, `deflate`, `zstd`, `br, gzip` and unknown tokens are rejected with `provider_encoding_unsupported` instead of being handed to the JSON parser.
- **Decimal-aware JSON**: `json.loads(body, parse_float=Decimal)`; money never touches binary floats. Values above `10^15` minor units, non-finite values and exponent abuse (`1e400`) return `None` — never an exception.
- **Payload validation**: must be a non-empty array; unusable entries are skipped (never merged onto a generic key); conflicting duplicates for one identity are rejected; `max_items` caps memory; per-entry currency must match the requested currency or the snapshot is refused.
- **URL allowlist**: only `https://skinport.com/…` (the documented hosts for `item_page`/`market_page`), no userinfo, max 512 chars; everything else becomes `null`.
- **429 handling**: cooldown = `max(330 s, Retry-After)` capped at 3600 s, never retried inline; every attempt is counted at reservation time — including timeouts and transport failures, because the unit is spent before the request is sent.

### 4.4 Cache and snapshots (`cache.py`) — F5, F8, F17
- Shared refreshes are awaited through `asyncio.shield`, so a cancelled caller only cancels its own wait.
- `validate` runs before the store: an empty/invalid payload can never replace a good snapshot (and the old one is served as **stale**, with `lastSyncAt` from the original fetch).
- `max_stale_seconds` bounds how long last-known-good data may be served; beyond it the error is surfaced.
- Bounded entries (evicting the oldest non-in-flight snapshot) and a semaphore bounding concurrent refreshes.
- Sorting/lowercasing happen **once** per snapshot (`ordered`, `ordered_lower`, `variant_prefixes`); requests only index into them.

### 4.5 Skin identity (`identity.py`) — F13
- `is_valid_market_hash_name` / `is_valid_variant` reject the `::` separator, control characters, empty values and over-long strings.
- A `version` that is present but unusable raises `InvalidSkinIdentity`; provider rows are **skipped**, never collapsed onto the generic key.
- `is_valid_skin_key` is idempotent on the canonical form, so client input cannot address a key the provider would never emit.
- Generic-vs-variant: a bare family key returns the generic row only if one exists, flagged `variantAmbiguous` when sibling variants exist; a requested phase that the provider did not quote is `unavailable` (and not "ambiguous"). Sales aggregates follow the same rule — no aggregate is invented for an unverified phase identity.

### 4.6 API security (`api/market.py`, `main.py`) — F9, F10, F11, F12, F18
- **Access model decided and documented:** `GET /v1/market/capabilities` is public (state/policy only, no market data); every price/sales route requires a Steam session. Rationale: provider data is paid for out of one shared, rate-limited budget.
- **Application-side rate limit** per account (`MARKET_PRICING_API_RATE_LIMIT_PER_MINUTE`, default 120/min, process-local) on top of the existing global 120/min/IP middleware guard.
- **Bounds**: `skin_key` ≤ 200 chars and shape-validated; batch ≤ 100 keys with per-key validation and deduplication; category body cap of 16 KiB for `/v1/market` writes (`413 payload_too_large`); `page ≤ 500`, `page_size ≤ 100`, `search ≤ 120`; currency ≤ 8 chars before strict validation.
- **Consistent typed errors**: one body shape `{detail, code, retryAfter}` for every market failure, including a market-scoped `RequestValidationError` handler (`422 invalid_request`) so structurally malformed input does not fall back to FastAPI's list-shaped body — other routes keep their existing shape.
- **Unsupported provider names** resolve to `misconfigured` (never `active`), and `capabilities.provider` reports `none` for them.
- **Capabilities reflect reality**: state, enabled currencies, both refresh intervals, stale ceiling, item counts, `storageMode: "memory"`, `decoderAvailable`.

---

## 5. Verification

### 5.1 Exact test counts (local, SQLite, Python 3.11)

| Suite | Result |
|---|---|
| `tests/test_market_pricing.py` (money, identity, parsers, snapshots, limiter mirror, cache, service) | **55 passed** |
| `tests/test_market_pricing_http.py` (adapter HTTP integration, fixture transport) | **27 passed** |
| `tests/test_market_pricing_api.py` (auth, validation, rate limit, typed errors, defaults) | **28 passed** |
| `tests/test_market_pricing_limiter_db.py` (SQLite atomicity, cooldown, pacing, fail-closed, cross-process, event loop) | **18 passed** |
| `tests/test_market_pricing_limiter_pg.py` (PostgreSQL concurrency) | **5 skipped** locally (`PG_TEST_DATABASE_URL` unset) — run in CI |
| `tests/test_market_pricing_migration.py` (Alembic `0008`, single head) | **4 passed, 1 skipped** locally (PostgreSQL case runs in CI) |
| `tests/test_requirements_lock.py` (lock sync, Brotli API pinning) | **6 passed** |
| `tests/test_market_pricing_release_gate.py` (Phase 03.1.2: chunked bodies, lost cooldowns, revocation, cross-process cooldown, currency policy, limiter mode, resource bounds) | **18 passed** |
| **Full backend suite** | **547 passed, 23 skipped** (Phase 03.1 baseline: 401 passed, 4 failed) |
| `python -m compileall -q app alembic tests` | pass |
| `ruff check --select E9,F` (new/changed backend files) | pass |

### 5.2 Frontend and packaging

| Check | Local | CI (`52340607260` → `52543706116`) |
|---|---|---|
| `pnpm typecheck` | pass (both apps) | pass |
| `pnpm lint` | pass (both apps) | pass |
| `pnpm test` | **40 passed** | pass |
| `pnpm build` (mobile SPA + website) | pass | pass |
| Playwright (`pnpm exec playwright test`) | **not run** — the browser binary cannot be downloaded in this sandbox (`Failed to download Chrome for Testing … Download failure`) | **pass** (117 tests, `pnpm exec playwright install --with-deps chromium`) |
| PostgreSQL test suite | **not run** — no PostgreSQL in this sandbox | **pass** (`postgres:17-alpine` service) |
| Alembic `upgrade head && downgrade base && upgrade head` on PostgreSQL | **not run** | **pass** |
| OpenAPI contract check | pass | **pass** (this was the failing step in `52340607260`) |
| `pip install -r requirements.lock.txt` in a clean container | verified in a throwaway venv | **pass** |
| Docker / compose packaging (`packaging.yml`) | **not run** — no Docker in this sandbox | **pass** |

CI run `52543706116` (pull_request, commit `63eb669`): `backend` **success** — every step green, including the previously failing "Backend syntax check and OpenAPI contract check" and the steps that had been skipped after it (pytest, Alembic). `frontend` **success**, including `playwright install` and `playwright test`. `packaging.yml` run `52543690186` on the same commit: **success**. Individual log lines could not be downloaded from this sandbox (the log archive redirects to a host outside its network allowlist), so CI's own pytest summary line is quoted as a step result rather than a count; the local counts in §5.1 stand.

### 5.3 Toolchain and dependency decisions

- `Brotli==1.2.1` (upstream API `process`/`is_finished`, cp312 manylinux wheel verified by `pip download --python-version 312`). `1.1.0` also ships a cp312 wheel; `1.2.1` was chosen as the current release of an attacker-facing decoder. `requirements.txt` and `requirements.lock.txt` are now kept in sync, and `tests/test_requirements_lock.py` fails if they ever drift again.
- Regenerating the lock from scratch today would also pull three unrelated transitive patch bumps (`annotated-types 0.8.0→0.9.0`, `Pygments 2.21.0→2.21.1`, `python-dotenv 1.2.4→1.2.5`). Those were **not** taken in this hardening change; the lock diff is exactly one added line. Re-run the workflow below when a dependency refresh is intended:
  ```bash
  cd backend && pip install -r requirements.txt && pip freeze | sort -f > requirements.lock.txt
  ```

---

## 6. Provider authorization status

- **Installed:** the two documented Skinport endpoints, `GET /v1/items` and `GET /v1/sales/history` (`app_id=730`), mandatory `Accept-Encoding: br`, optional HTTP Basic API key.
- **Documented terms of use of the endpoints:** no authorization required, 5-minute cache, 8 requests / 5 minutes shared by both endpoints (1000/hour global), fixed windows that extend on retry.
- **Not established — and not assumed:** commercial use, public price display, cache retention beyond the 5-minute provider cache, database storage, redistribution. Skinport's Terms of Service (last updated 2024-08-25) govern the marketplace relationship with registered users and do not address the API or reuse of its output; no separate API/data-licence page was found (`/terms`, `/terms-of-service`, `/legal/terms-and-conditions` → 404).
- **Consequences enforced in code:** both flags default to `false`; snapshots are memory-only and expire; no market data is served anonymously; no credentials are committed. See `docs/PROVIDERS.md` for the full assessment and the pre-enable checklist.

---

## 7. Remaining risks

1. **Local-only verification gap, closed by CI.** PostgreSQL, Alembic-on-PostgreSQL, Docker packaging and Playwright cannot run in this sandbox; all four pass in CI on `63eb669` (§5.2). Their logs are not retrievable locally, so the evidence is the green step list on PR #25.
2. **Single-call transient allocation of the Brotli decoder.** The Python binding emits a whole `process()` output at once, so an in-process output ceiling cannot cap one call's peak allocation; the accumulated buffer is capped before every extend, the compressed input is capped (16 MiB) and decompression runs off the event loop. A tighter bound would require decoding in a separate process with an address-space limit — deliberately out of scope here, and documented rather than glossed over.
3. **Multi-replica snapshots.** Quota, cooldown and pacing are shared through the database, so replicas cannot exceed the provider limit; each replica still keeps its **own** in-memory snapshot, so replicas may refresh independently inside the shared budget. Fine for the shipped single-instance compose file; revisit if the deployment scales out.
4. **Process-local API rate limiting.** The per-account budget is in-memory, like the existing global guard. A multi-process deployment multiplies it by the worker count.
5. **Sales history granularity.** Skinport exposes rolling 24h/7d/30d/90d aggregates only. No price series is fabricated; `isAggregatedOnly` is always `true`.
6. **Variant coverage is provider-driven.** A Doppler phase the provider does not quote stays `unavailable` (never a generic price). Phase-specific sales aggregates exist only where the provider supplies a `version`.
7. **Skinport schema drift.** Shapes are pinned by fixtures taken from the documentation; a provider change surfaces as `provider_invalid_response` (fail closed) rather than wrong prices, but no live contract test exists because live requests are not authorized.

---

## 8. Merge readiness verdict

**Engineering work complete and verified; merge still gated on the owner.** Local: 529 backend tests pass (23 environment-gated skips), OpenAPI matches the running app, migration chain has a single head (`0008`) and round-trips on SQLite, the limiter is atomic and fail-closed, both providers stay disabled. CI on `63eb669`: `Platform checks` backend **success** (including the step that failed in `52340607260`) and frontend **success** (typecheck, lint, 40 unit tests, both builds, 117 Playwright tests); `Nuxt and Docker packaging checks` **success**.

Open items before merge, both owned by the user, not by this change:
1. **Provider authorization** (§6) — no written confirmation from Skinport or a licensed aggregator, so both market flags remain `false` and snapshots remain memory-only.
2. **Review** of this document and of the diff by the owner.

PR #25 stays in **Draft**. Nothing is merged, no provider is enabled, and Phase 03.2 is not started.

---

## 9. Phase 03.1.2 — final release gate

Reviewed HEAD `15d5c0e`. Scope: reproduce the six remaining edge cases, bound
resource usage, and separate *technical* merge readiness from *authorization*
to activate the provider. No architecture was restarted and no feature was
added.

### 9.1 Findings — six requested probes, all confirmed

Each item was reproduced against `15d5c0e` **before** the fix; the test named
in the evidence column is the permanent regression test.

| # | Probe | Verdict | Reproduction at `15d5c0e` | Fix |
|---|---|---|---|---|
| **G1** | Oversized **chunked** body without `Content-Length` | **Confirmed** | Both guards only read `Content-Length`. An 8× cap body sent chunked reached FastAPI's parser: the response was `422` (body parsed, then rejected for shape), never `413`, and the whole body was buffered first | New ASGI `RequestBodyLimitMiddleware` (`app/api/body_limit.py`) counts received bytes before the parser, rejects with the typed `413 payload_too_large`, replays bodies within the cap. Declared length is still rejected without reading a byte. Registered inside the per-IP guard (so oversized attempts are still rate limited) and outside CORS (so the 413 carries CORS headers). Evidence: `TestChunkedBodyLimit` (3 tests) |
| **G2** | Cooldown persistence failure after 429, then the database recovers | **Confirmed** | With the limiter tables gone, the 429's `start_cooldown` raised `limiter_unavailable` and recorded nothing. Once the tables were restored, `reserve()` returned **allowed** — the very next request would have walked back into the active provider block | The local deadline is now recorded **before** the database write and consulted before every reservation, so a failed persist still blocks this process for the full backoff. Evidence: `TestCooldownPersistenceFailure::test_send_is_blocked_after_a_lost_cooldown` (provider calls stay at **1** across the failure and two post-recovery attempts) and `::test_lost_cooldown_still_blocks_upstream_after_recovery` (reason `cooldown`, `retry_after >= 300`) |
| **G3** | Authorization revoked while a shared refresh is in flight | **Confirmed** | The gate ran once on entry. A snapshot whose fetch completed *after* `MARKET_PRICING_PROVIDER_AUTHORIZED` was flipped was returned to the waiting caller, and a cached snapshot would have been served the same way | The gate is re-checked after `get_or_refresh`, covering fresh data, the stale fallback and coalesced waiters. Evidence: `TestRevokedDuringRefresh` (in-flight → `503 provider_unauthorized`; cached → `503 provider_unauthorized`) |
| **G4** | Cooldown established by **another process** after our reservation | **Confirmed** | The pre-send check read a process-local cache that only this process updates, so a cooldown recorded by a peer between `reserve()` and the send was invisible and the request went out | The pre-send check is now an **authoritative** store read (`cooldown_remaining(refresh=True)`) and fails closed if the store cannot be read. Evidence: `TestCrossProcessCooldown` (replica B's cooldown aborts replica A's send, provider never called; authoritative read sees 900 s). Residual window documented in §9.4(4) |
| **G5** | Dataset pacing with multiple currencies enabled | **Confirmed** | Pacing is claimed per `(provider, dataset)` while caches are keyed per `(dataset, currency)`. A second currency consumed the only pacing slot, so users of the default currency received `provider_pacing` 503s, and each extra currency silently multiplied upstream traffic | The MVP is explicitly restricted to **one** enabled currency (`market_pricing_configuration_problem() == "multi_currency"`). More than one reports `state: "misconfigured"` with an explanatory note and sends nothing; a single non-default currency (USD only, USD default) remains supported. Evidence: `TestCurrencyPolicy` (2 tests) and the rewritten `test_currency_policy` |
| **G6** | Memory-only limiter retained across disabled → active | **Confirmed** | The service was built once and cached forever. Starting disabled and then enabling the provider kept `MemoryMarketLimiter` while `capabilities()` reported `active` — every worker and replica would have spent the documented quota again | The configuration signature is re-checked on every `get_market_service()`; a mismatch rebuilds the service (disposing the old engine), active state always builds the database limiter, and `capabilities().limiterMode` publishes which one is in use. Evidence: `TestLimiterModeTransition` (2 tests) |

No probe was disproven. Two were narrower than they first appeared: cached
data was already gated for *new* requests (G3's hole was the in-flight path),
and catalog/sales pacing was already independent (G5's hole was the currency
dimension, not the dataset one).

### 9.2 Resource bounds — measured, not assumed

| Measurement (CPython 3.11, `tracemalloc`, this build) | Result |
|---|---|
| Catalog snapshot, retained per item | **≈ 3.0 KiB** (20 000 items → 61.8 MB; parse peak 59.4 MB) |
| Sales snapshot (4 periods), retained per item | **≈ 5.7 KiB** (20 000 items → 115.9 MB) |
| Two concurrent refreshes, 4 000 items each | retained **33.3 MB**, peak **33.4 MB**, 1.0 s (`TestResourceBounds::test_concurrent_max_size_refreshes_are_memory_bounded`) |
| Concurrent upstream retrievals | capped at `MARKET_PRICING_MAX_REFRESH_CONCURRENCY` (2); 6 simultaneous callers ⇒ **peak 2** retrievals (`test_pending_refreshes_are_bounded`) |
| Stale fallback | served within `MARKET_PRICING_CACHE_MAX_STALE_SECONDS`, then the typed error surfaces (`test_stale_fallback_expires`) |
| Brotli decompression bomb | 14 compressed bytes → 8 MiB expansion **rejected** with `provider_payload_too_large`, measured peak **8.4 MB** |

The bomb measurement is the honest version of the documented risk: the
decoder hands back a whole metablock at once, so the configured cap decides
*acceptance*, not the transient allocation (peak ≈ full expansion). Two
consequences are now explicit:

- `MARKET_PRICING_MAX_ITEMS` default lowered **60 000 → 30 000**. At the
  measured per-item costs that bounds a full catalog (~90 MB) plus a full
  sales snapshot (~170 MB) to roughly **260 MB retained**, and a refresh
  transient of the same order. A payload above the cap is rejected (503) and
  the last known snapshot stays in place.
- Deployments should run the backend under an explicit container memory limit
  (≥ 1 GiB recommended for the defaults). Peak allocation for one
  decompression is bounded by the provider's payload, not by the cap; a
  hostile compressed payload can therefore cost roughly one metablock of
  memory before it is rejected.

### 9.3 Production defaults (conservative)

| Setting | Default | Bound it enforces |
|---|---|---|
| `MARKET_PRICING_MAX_REQUESTS_PER_WINDOW` / `..._WINDOW_SECONDS` | 8 / 300 s | Documented Skinport quota; `Field(le=8, ge=300)` and a second clamp in the limiter |
| `MARKET_PRICING_CATALOG_REFRESH_SECONDS` / `..._SALES_REFRESH_SECONDS` | 330 s each | Never below the documented 5-minute window |
| `MARKET_PRICING_CACHE_MAX_STALE_SECONDS` | 3600 s | Upper bound on serving last-known-good |
| `MARKET_PRICING_CACHE_MAX_ENTRIES` | 6 | Snapshot retention |
| `MARKET_PRICING_MAX_REFRESH_CONCURRENCY` | 2 | Simultaneous upstream retrievals |
| `MARKET_PRICING_MAX_ITEMS` | 30 000 | ~260 MB worst-case retained (measured) |
| `MARKET_PRICING_MAX_COMPRESSED_BYTES` | 16 MiB | Streamed body ceiling |
| `MARKET_PRICING_MAX_DECOMPRESSED_BYTES` | 64 MiB | Decoded payload ceiling (acceptance, not peak) |
| `MARKET_PRICING_MAX_BATCH_BODY_BYTES` | 16 KiB | Chunked **and** declared request bodies |
| `MARKET_PRICING_MAX_BATCH_KEYS` / `..._MAX_KEY_LENGTH` | 100 / 200 | Batch size and key shape |
| `MARKET_PRICING_API_RATE_LIMIT_PER_MINUTE` | 120 | Per-account, per-process |
| `MARKET_PRICING_TIMEOUT_SECONDS` | 20 s | Upstream timeout |

### 9.4 Unsupported deployment configurations (explicit)

1. **More than one enabled currency.** Refused as `misconfigured` (G5). Currency-aware pacing under the shared quota is not implemented; a deployment that needs two currencies needs that work first.
2. **Replicas with separate databases.** The limiter fails closed when it cannot reach the store, but two independent stores cannot enforce one provider quota. One shared database is required while the provider is active.
3. **Memory-constrained containers.** No container memory limit ⇒ a hostile compressed payload can allocate up to one metablock before rejection. Run under a limit (§9.2).
4. **The last pre-send race.** A cooldown recorded by another replica in the window between the authoritative read and the provider receiving the request cannot be prevented without a lease/claim protocol; the request that slips through is the one already in flight. What is guaranteed: the cooldown is authoritative at reservation, re-verified immediately before the send, and the shared store blocks every subsequent request. Documented rather than papered over.
5. **A missing Brotli decoder.** `capabilities().decoderAvailable` is `false` and every refresh fails closed (`provider_decoder_unavailable`); no prices are served from an in-process fallback.
6. **Multiple backend workers with the per-account API rate limit.** It is intentionally process-local (like the existing global guard), so N workers multiply it by N. Undocumented before, documented now.
7. **Persistent market data.** Not implemented in any configuration: snapshots remain memory-only and `storageMode: "memory"`.

### 9.5 Provider authorization (unchanged by this phase)

All four flags remain **false** everywhere (`.env.example`, `compose.yaml`, code defaults), and no live Steam Inventory or Skinport request was made during this review:

- `MARKET_PRICING_PROVIDER_ENABLED`
- `MARKET_PRICING_PROVIDER_AUTHORIZED`
- `STEAM_INVENTORY_PROVIDER_ENABLED`
- `STEAM_INVENTORY_PROVIDER_AUTHORIZED`

Technical readiness and authorization readiness are separate decisions: this
document can certify the former, and only the owner can grant the latter. The
open question is unchanged from §6 — written confirmation from Skinport (or a
licensed aggregator) covering commercial use, public price display, cache
retention, database storage and redistribution.

### 9.6 Verification and CI

| Check | Result |
|---|---|
| Backend, SQLite (full suite) | **547 passed, 23 skipped** (`test_market_pricing_release_gate.py` adds 18) |
| `ruff check --select E9,F` on changed backend files | clean (the 12 pre-existing `F401`s in untracked-by-this-change detector files are untouched) |
| OpenAPI contract | regenerated (`limiterMode`, currency-policy note); `docs/openapi.json` diff is additive |
| Frontend `pnpm typecheck` / `lint` / `test` / `build` | pass / pass / **40 passed** / pass (both apps) |
| `packages/types/index.ts` | `MarketCapabilities` gains `limiterMode` and the single-currency rule |
| PostgreSQL suite, Alembic round-trip, Playwright, Docker packaging | not runnable in this sandbox — executed by CI on the exact commit and reported in §9.7 |

### 9.7 CI on the final commit

Commit `46309852306ba956d1904a50d4cab95ffc20af68` (branch head at the time of
writing; `main` is still `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376`).

| Workflow | Run | Result |
|---|---|---|
| `Platform checks` (pull_request) | `52555648978` | **success** — `backend` (lock install, syntax + OpenAPI contract, PostgreSQL pytest, Alembic `upgrade → downgrade → upgrade`), `frontend` (typecheck, lint, 40 unit tests, mobile + website builds, 117 Playwright tests) |
| `Nuxt and Docker packaging checks` | `52555641527` | **success** — `docker-compose` |
| `Platform checks` (push) | `52555641766` | `backend` success; `frontend` is the same, older-cached job definition and completes independently |

The PostgreSQL suite, the Alembic round-trip, Playwright and the Docker build
therefore pass on this exact commit — the checks this sandbox cannot run
locally (no PostgreSQL, no Docker, Playwright browsers cannot be downloaded
here).

### 9.8 Merge-readiness verdict

**Technically merge-ready** (pending the CI run recorded above), **not
authorized to activate**. The implementation is internally consistent: the
six probes are closed with regression tests, resource use is measured and
bounded, defaults are conservative, unsupported configurations are refused
instead of degraded, and both providers remain disabled with no persisted
provider data. Merging the *disabled* implementation is an owner decision that
does not depend on the external authorization; enabling the provider does.

The PR stays in **Draft**; nothing is merged, no provider is switched on, and
Phase 03.2 remains unimplemented.

---

## 10. Phase 03.2 — Premium Market UI (planned, not implemented)

The implementation plan lives in [PHASE03_2_MARKET_UI_PLAN.md](PHASE03_2_MARKET_UI_PLAN.md).
It depends on the contract published here (`/v1/market/capabilities` with
`limiterMode` and the single-currency rule), keeps the approved design
language, and starts only after explicit owner approval.
