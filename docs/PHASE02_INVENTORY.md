# Phase 02 — Inventory recovery, hardening & premium UI

Branch: `arena/inventory-phase02-hardening` → Draft PR against `main`.
**Not merged.** PR #17 remains open and untouched. The inventory provider
ships **disabled by default** and fails closed.

## Commits

| Role | SHA |
|---|---|
| Base (`origin/main` at branch creation) | `ec5d59844edadb466fc1a9b4ebde96c929290642` |
| Integration — reviewed PR #17 commits `a5fe643` + `d8670a5` cherry-picked onto latest main, conflicts resolved additively, OpenAPI regenerated | `6a96da67c5066ad4a2eb9746676e8329aea7d182` |
| Backend hardening (F-1…F-7, F-10) | `42f40626c97cd0ff24d82f4ad1fc8f598f016892` |
| Premium UI + honest states (F-5, F-8, F-9) | `fdc38a42f66d6d1c66e114cb2fb94eb903ed3c3d` |
| This document + screenshots | HEAD of this branch (see PR) |

Reviewed source commits from PR #17: `a5fe643`, `d8670a5`
(PR #17 head verified unchanged at `d8670a5eb0cfafe43145f2d832ba7bdc6ca79a19`).

## Provider authorization gate (F-1)

The Steam Community Inventory endpoint is **undocumented** — it is not an
official Steam Web API, and the Steam Web API Terms do not cover it. The
Subscriber Agreement (§4.C) additionally restricts bots/automation.
Private deployment or owner consent alone does not establish authorization.

Therefore:

- `inventory_provider_state()` in `backend/app/core/config.py` returns
  `disabled` unless **all** of: provider explicitly enabled, authorization
  explicitly recorded, and a single-worker deployment. Any other state
  (`unauthorized`, `multi-worker`) also blocks.
- Both the service gate and the HTTP client raise `provider_disabled`
  (503) before any upstream request is attempted.
- `/v1/capabilities` exposes the state string so operators can verify.
- No demo mode, no simulated ownership, no real upstream requests in any
  test — fixtures only. No Steam passwords, cookies or Steam Guard secrets
  are ever requested or stored.
- Activating the provider requires a separate owner authorization decision
  (see UAT blockers). Authorized alternatives (documented Steam Web API
  surfaces, or a licensed third-party inventory provider) remain an open
  investigation for the owner; this phase does not silently switch to one.

## Findings → fixes matrix (Phase 01 audit)

| ID | Finding | Fix in this branch | Evidence |
|---|---|---|---|
| F-1 | Legal: undocumented endpoint treated as usable provider | Fail-closed gate (above); honest copy in UI and docs; provider state in `/v1/capabilities` | 6 gate tests in `tests/test_inventory.py`; E2E provider-disabled state |
| F-2 | No per-account cap (50k items ≈ 394 MB; ×200 accounts unbounded) | 5,000-item per-account cap; global cache budgets — 200 entries / 100,000 items / 128 MB — with LRU eviction; 8 MiB per-page byte cap enforced while streaming | Cap, page-limit, LRU (entries/items/bytes), oversized-page and 5,000-item-size tests |
| F-3 | Process-global 429 cooldown; N workers multiply traffic silently | Provider-wide pacing lock + minimum fetch interval (2 s), upstream concurrency 2, daily budget 2,000 requests/UTC day; multi-worker deployment refuses to activate the provider | Pacing, concurrency, daily-budget and gate tests; 429 exercised only via controlled fixtures |
| F-4 | Any 403 heuristic → "private" | 403 is `inventory_private` **only** for Steam's JSON-`null` body; every other refusal is `inventory_refused_unknown` (503) | Blocked-server and empty-body tests |
| F-5 | `partialReason` computed but never shown | `describeCaveat()` distinguishes **truncated** (this server's cap; new `truncated: true` contract field), **partial** (Steam stopped early) and Steam-**hidden** items, each with its own message and retry where useful | Backend cap-reason tests; E2E caveat assertions |
| F-6 | Private `_parse_retry_after` imported from FACEIT client | Shared `backend/app/core/http_retry.py` (`parse_retry_after`, `retry_delay`); FACEIT client aliases it unchanged | FACEIT suites pass unmodified (41 tests in the two FACEIT files) |
| F-7 | Single-flight `finally` could pop a newer task | Done-callback cleanup removes only its own task object | F-7 race regression test |
| F-8 | Category chips: clipped horizontal scroll row (U-1) | Chips wrap; overflow behind an operable "+n more" disclosure — nothing clipped or unreachable | E2E disclosure test; screenshots |
| F-9 | Competing live regions; bare result count | One `role="status"` results line with tabular numerals and an honest "first N of your items" note when truncated | E2E thousands/search test |
| F-10 | Committed OpenAPI snapshot stale | `docs/openapi.json` regenerated from the app (36 paths); verified byte-identical to `app.openapi()` | Regeneration check in verification below |

Preserved throughout: session revocation, CSRF, per-account isolation,
stale-response/generation guards, single-flight loading — all covered by
the pre-existing tests, which pass unchanged in intent.

### Resource budgets (defaults, all configurable)

| Budget | Default |
|---|---|
| Items per account | 5,000 |
| Cache entries / items / bytes (LRU) | 200 / 100,000 / 128 MiB |
| Upstream page size cap | 8 MiB (streamed, aborted at cap) |
| Concurrent upstream fetches | 2 |
| Daily upstream request budget | 2,000 / UTC day |
| Minimum interval between fetches | 2.0 s |

## Premium UI (what changed visually)

- **Cards**: rarity-lit stage (Steam's own `rarityColor` drives a floor glow
  and the stage edge — the one lighting idea, used nowhere else), contained
  crisp imagery at 4:3, StatTrak™/Souvenir badges, `×N` quantity, exterior +
  rarity lines, 14 px radius, one restrained entrance stagger (first cards
  only, disabled under `prefers-reduced-motion`).
- **Categories (U-1)**: wrapping pill chips with counts; categories beyond
  the first row sit behind a "+n more" disclosure button. Compared against
  a collapsible `<select>` alternative — wrapping + disclosure keeps counts
  visible and every target ≥ 44 px without a clipped strip.
- **Search/filter/sort**: 250 ms debounced search, computed filtering, focus
  toggle with active-filter count, grid/list layout switch (44 px targets),
  accurate counts ("first N of your items" when the server cap applies).
- **Details sheet**: bottom sheet (native `<dialog>` — focus trap, Escape,
  inert background, focus returns to the card), large 16:10 stage, rarity +
  "verified from Steam" line, wear-rating strip, facts/**only** rows Steam
  actually reported, Steam Market link, Inspect link only when Steam sent a
  valid `steam://` action. One deliberate glass surface: the sticky header.
- **States**: skeleton cards that reserve the real card geometry (no layout
  shift), provider-disabled configuration state (no retry button, `role=
  status` not `alert`), private-inventory guidance, unknown-refusal,
  oversized-payload, daily-budget, rate-limit with countdown, stale,
  partial/truncated/hidden caveats, empty and no-match states with hints.
- **Theming/a11y**: dark and light via existing tokens; amber/navy palette
  and Barlow Condensed preserved; all controls ≥ 44 px; tabular numerals;
  reduced-motion honored globally on this page.

Screenshots (rendered pages, fixture data, 390 px unless noted):
`docs/phase02-screenshots/before-grid-390.png`, `after-grid-390.png`,
`before-details.png`, `after-details.png`, `after-list.png`,
`after-light-390.png`, `after-grid-320.png`, `provider-disabled.png`.

## UI skill usage report

Used as **temporary read-only copies** (no skill branch merged):
`arena/6138413d-cs2-companion` @ `2e322fd46d9a95a5e0fe4ab6cab0d689a3d8cf24`
and `ui/farzad-ui-ux-pro-max` @ `2b43a491b13090c071e6099b1c7c452602037ce9`
(exported via `git archive` to `/tmp`, outside the repo). Skill scripts
(`search.py`, `core.py`) were read before execution: local BM25 search, no
network calls, no code execution side effects.

Skills consulted: **ui-ux-pro-max** (search/filter patterns, modal focus
management, skeleton loading, touch targets), **impeccable** (craft-floor
bans), **design-system / ui-styling** (token discipline), plus
accessibility and animation guidance.

Concrete decisions they informed:

- Chips: flex-wrap + "+n" disclosure instead of horizontal scroll (never
  clip interactive content); 44 px targets, 8 px gaps.
- Modals: focus-in on open, Tab trap, Escape close, focus return to the
  invoking card (native `<dialog>` gives all four).
- Skeletons reserve final geometry (aspect-ratio boxes) — zero CLS.
- Motion: animate 1–2 elements, one authored moment; everything gated by
  `prefers-reduced-motion`.
- Craft floor respected: no gradient text, no glass/blur decoration (one
  justified sticky-header surface only), no one-sided accent bars, no hard
  offset shadows, no emoji icons (Lucide only), body contrast ≥ 4.5:1,
  elevation = border XOR shadow, radii 12–16 px.
- Approved identity untouched: `--cs2-amber`/`--gold` on navy, Barlow
  Condensed scale, global navigation and all other screens unchanged.

## Preservation evidence

No changes to: Steam auth, FACEIT integration (shared retry helpers are
behavior-identical aliases), Home, Match History/Details, Profile, bottom
navigation, notifications, Detector/Match Companion, or any existing API
contract except the **additive** `truncated` field on the inventory
response. The curated skin catalog (`/inventory/catalog`) remains separate
from verified user-owned inventory. Prices, scraping, trading and purchases
are out of scope and absent.

## Phase 02.2 — final release gate (2026-12-26)

Narrow closing review of the provider gate before any owner decision on
enabling it. No contract, capability, UI, or deployment-shape change;
the provider stays disabled and fail-closed by default.

| Review item | Finding → fix |
|---|---|
| Runtime DDL for the limiter table | `DbProviderLimiter` created `inventory_provider_limiter` at first use. Replaced with Alembic migration `0007` (create table / drop on downgrade); the limiter now never issues DDL, and the deploy-time permission note (app user needs `CREATE TABLE` when the image runs `alembic upgrade head`, DML only afterwards) is documented. |
| Fresh + existing database upgrades | Migration test: 0006 → head adds only the limiter table, downgrade removes only it; fresh and 0006-upgraded databases both verified (SQLite locally, PostgreSQL in CI). |
| Synchronous limiter on the event loop | All DB-backed limiter calls on request paths (`reserve`, `pace_slot`, `start_cooldown`, `note_success`) now run via `asyncio.to_thread`; the in-memory limiter (O(1)) runs inline under a lock. `cooldown_remaining()` is served from a locally cached deadline — never touches the database from the loop — while reserve remains the authoritative pre-send check. `requests_today()` stays a synchronous diagnostic with no production callers (tests only). Lock contention now waits inside worker threads, never on the loop. |
| Concurrent response serialization | Items are serialized once per retrieval (`serialize_items` in a worker thread at fetch time, cached on the entry); per-caller render only splices dynamic fields (with a full-dump fallback when the entry is gone/replaced) and is bounded to 2 concurrent encodes. Shared-retrieval callers no longer re-serialize 5,000 items each. |
| Limiter failure handling | Database errors (incl. missing table before migration) raise `LimiterUnavailableError`; the client fails closed as `steam_unavailable` — no request is sent. A missed strike-reset is logged and tolerated (it only lengthens a future cooldown). |
| Concurrent initialization | The id=1 row insert race was already handled (`IntegrityError` → peer wins); the table-creation race is gone now that DDL lives in the migration. Covered by a threaded first-use test. |
| Cooldown persistence | Cooldown/deadline round-trip across limiter instances (processes) verified by test; the daily budget and pacing already shared the same row. |

Verification: backend inventory suite 133 passed (incl. 5 new Phase 02.2
tests + the migration round-trip test); full backend and frontend suites,
Playwright, and builds re-run at this commit (see PR #23).


## Verification results (this branch, final state)

| Check | Result |
|---|---|
| Backend pytest (SQLite) | **364 passed, 16 skipped** |
| Backend pytest (PostgreSQL, all `*_PG*` envs set) | **379 passed, 1 skipped** |
| Inventory tests subset | 106 passed (85 pre-existing + 21 Phase 02) |
| FACEIT suites (F-6 regression check) | 41 passed |
| OpenAPI | `app.openapi()` == `docs/openapi.json` (36 paths) |
| Frontend unit (`npm test`) | 40 passed |
| Frontend lint (`pnpm lint`) | exit 0 |
| Typecheck (`pnpm typecheck`, mobile + website) | exit 0 |
| Production build (`@cs2/mobile`) | exit 0 |
| Playwright E2E | full suite green locally (inventory spec: 26 tests incl. new provider-disabled, caveat, chip-disclosure/list, wear-strip and 3 new failure-code cases); run with sandbox Chromium via a temporary local config (deleted, not committed) — CI re-runs the stock config |
| Responsive/theme/a11y | 320/360/390/430/1280 px + light theme + reduced-motion asserted in E2E; tablet width covered by ui-audit captures (768/1280) |

Synthetic-load measurement (from the Phase 01 audit, now bounded): a
5,000-item inventory is ≈ 5.61 MB JSON / 0.05 MB gzip server-side; the cap
plus cache budgets bound worst-case in-process memory to the configured
128 MiB cache ceiling instead of the previously unbounded ≈ 79 GB.

## Real-account UAT — BLOCKED items

Prepare, do **not** claim success. All require the owner's authorization
decision for the provider gate first:

- [ ] **BLOCKED** — Live read of a public inventory (provider unauthorized)
- [ ] **BLOCKED** — Live private-inventory 403 → `inventory_private` copy check
- [ ] **BLOCKED** — Live unknown-refusal path (never induce Steam limits)
- [ ] **BLOCKED** — Inspect-in-game link on a machine with Steam/CS2 installed
- [ ] **BLOCKED** — Provider authorization decision (documented API or licensed alternative vs. undocumented endpoint risk acceptance)
- [ ] Fixture-only UAT (works today): provider-disabled state, caveats,
  search/filter/list/details at 320–430 px, dark/light, reduced motion

## Local development commands

```bash
# Backend (provider stays disabled unless deliberately authorized + configured)
cd backend && .venv/bin/python -m pytest -q
DATABASE_URL="postgresql+psycopg://…" .venv/bin/python -m pytest -q   # PG suite

# Frontend
pnpm install
pnpm --filter @cs2/mobile dev        # http://localhost:3000
pnpm lint && pnpm typecheck && npm test
pnpm --filter @cs2/mobile build
npx playwright test                  # full E2E (downloads browsers in CI)
```

## Phase 02.1 — independent review fixes

Each finding was first reproduced with a failing test on the reviewed
HEAD (`8a29221`), then fixed. 21 regression tests were added
(`tests/test_inventory.py`, "Phase 02.1" section): 18 failed before the
fixes, 3 already passed (marked below).

| # | Finding | Verdict | Fix / evidence |
|---|---|---|---|
| 1 | Daily budget check-then-count race; timeouts/failures uncounted | **Confirmed, fixed** | Atomic `reserve()` before every send (`provider_limiter.py`); concurrency + timeout + transport counting tests |
| 2 | Pacing bypassed by simultaneous starters | **Confirmed, fixed** | Reserved start slots (`pace_slot`); concurrent pacing test |
| 3 | Cooldown not re-checked before attempts during waits | **Confirmed, fixed** | `reserve()` re-checks cooldown synchronously before send; dedicated test |
| 4 | Retry-After shortened to the 30-min cap | **Confirmed, fixed** | `cooldown_delay` raises backoff to the requested value, never lowers it; existing `999999` case updated |
| 5 | Byte cap applied only to HTTP 200 | **Confirmed, fixed** | `_send_bounded` streams every status; overflow bodies discarded (`overflowed` flag) so a capped 403 can never mimic the `null` reply |
| 6 | Unbounded accumulated descriptions/properties/payload | **Confirmed, fixed** | Distinct descriptions/properties ≤ item cap, property lists ≤ 128, cumulative payload ≤ `STEAM_INVENTORY_MAX_TOTAL_BYTES` (32 MiB) |
| 7 | Cache budgets violable by one oversized entry; insertion-order eviction | **Confirmed, fixed** | Strict budgets (lone oversized entry dropped, response still served); access-based LRU (`move_to_end` on read) with tests |
| 8 | Byte accounting counted characters, conflated with RSS | **Confirmed, fixed** | UTF-8 byte counting (`estimate_entry_size`); serialized-size vs RSS distinction documented; peak-RSS/tracemalloc test under 3× concurrent 5,000-item loads |
| 9 | Unbounded pending retrievals | **Confirmed, fixed** | `STEAM_INVENTORY_MAX_PENDING_RETRIEVALS` (8) → `server_busy`; blocking-transport test |
| 10 | Exactly-5,000 inventory misreported truncated | **Confirmed, fixed** | Truncation only on cap overflow or more pages beyond the cap; exact-cap and +1 tests at 5,000 |
| 11 | Private/unknown wording overstated unverified behavior | **Confirmed (wording), fixed** | Narrow exact-`null` mapping kept; docs/code now attribute it to third-party reports, fixture-verified only |
| 12 | Multi-worker/replica bypass; unsafe opt-out flag | **Confirmed, fixed** | `steam_inventory_require_single_worker` bypass **removed** (workers ≠ 1 always blocks); production limiter is database-backed with atomic guarded UPDATEs — workers/replicas sharing one DB share budget/cooldown/pacing (thread-atomicity test). Residual: replicas with *separate* databases cannot share state; documented as unsupported while enabled |
| 13 | Disabled provider could serve cache | **Disproven** (already gated) | Gate runs before cache/network; regression test added anyway |
| 14 | `.env.example`/Compose/deployment docs incomplete | **Confirmed, fixed** | All 15 inventory variables documented; Compose defaults provider off + `replicas: 1`; deployment section in `docs/INVENTORY.md` |
| 15 | `/v1/capabilities` consumers | **Verified compatible** | No frontend consumer exists; the four state strings are unchanged |
| 16 | Filter panel consumes mobile viewport | **Confirmed, fixed** | Filters moved to an animated bottom sheet (native dialog: focus trap, Escape, focus return, Done button, safe-area padding); closed by default, active count stays on the toggle, grid/list state untouched. Screenshots: `filter-sheet-320.png`, `filter-sheet-390.png` |

Phase 02.1 verification: backend **SQLite 385 passed/16 skipped**,
**PostgreSQL 400 passed/1 skipped** — the single skip is
`test_elo_recording.py:203` ("SQLite pragmas only apply to the SQLite
engine"), a SQLite-only assertion that is inapplicable by design on
PostgreSQL. Frontend unit 40/40, lint/typecheck exit 0, **both**
production builds (mobile + website) exit 0, full Playwright suite
**117 passed** locally (sandbox Chromium via a temporary, uncommitted
config override — CI runs the committed configuration), OpenAPI
byte-identical (36 paths). `docker` is unavailable in the review
sandbox; `compose.yaml` was validated by YAML parsing (15 inventory
variables, `replicas: 1`) — image builds are exercised by CI.

## Explicit non-actions

PR #17 was not merged or closed. This branch is **not merged to `main`**.
The provider was **not activated**. Phase 03 has **not** begun.
Awaiting explicit owner approval.
