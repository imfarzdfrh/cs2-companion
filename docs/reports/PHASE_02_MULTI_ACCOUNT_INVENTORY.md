# Phase 02 — Multi-Account Steam Identity & Real Inventory Completion

**Verdict: PHASE 02 IMPLEMENTED — READY FOR INDEPENDENT REVIEW** (pending
exact-head CI on this branch; see §7 — no check below is reported as passed
unless it was actually executed in this session).

## 1. Commits

| | SHA |
| --- | --- |
| Starting point (`origin/main`, Phase 01 merge) | `5337148f958ca6d2bbe0ad173a8573d239cfb010` |
| Final implementation commit (before this report) | `77e3ffc66574c187b3c5e2daac5eaff630139d75` |
| Final HEAD | this report's docs commit on top of `77e3ffc…` (see PR head) |
| Branch | `arena/39fe9b9a-cs2-companion` |
| Phase 02 commits | `5716bf6` (integrate reviewed PR #28) · `513e9ff` (removal/limit/hardening) · `77e3ffc` (review fixes) |

20 files changed vs `main`: +1512 / −22.

## 2. Mandatory audit findings

- `origin/main` fetched and verified at `5337148…`. Phase 01 post-merge CI on
  `main` was green (Platform checks run `53192304295`, Packaging run
  `53192304221`, both success).
- `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/SECURITY_AUDIT.md`, `docs/API.md`,
  `docs/INVENTORY.md`, `docs/PROVIDERS.md` and the Phase 01 reports were read.
  Alembic head on `main` was `0008`.
- Baseline before changes: `pnpm test` 40/40, `pnpm typecheck` pass,
  backend auth+OpenAPI tests 17 passed.

### PR #28 assessment (`feat/profile-account-switcher`, head `65d46fe…`)

Reviewed in full (diff is one commit on parent `a7229e9`). Its model is
sound and was integrated rather than reinvented:

- Session-scoped collection: `sessions.steam_accounts` (JSON) + migration
  `0009` (`down_revision = "0008"` — no collision with the current head),
  `login_states.add_to_session` binds an add-login to the originating
  session's token **hash**.
- Add only through the official OpenID flow; callback consumes the login
  state atomically before verification (replay-safe); switch/remove-style
  rotation consumes the old session via a conditional `DELETE`
  (`rowcount == 1`) and re-issues with the **original expiry**, new token,
  new CSRF.
- Switch returns a uniform `404` for anything outside the presenting
  session's collection (no enumeration oracle); identity always resolves
  from the server-side session; a client-supplied SteamID is never trusted.
- Frontend: Profile switcher, storage-event cross-tab reload, logout
  notification. The patch applies cleanly onto current `main`
  (`git apply --check` exit 0; three-way merge shows no conflicts).

Gaps found in PR #28 that Phase 02 closes:

1. **No removal** of remembered accounts (required).
2. **No bound** on collection size (required limit).
3. Add-callback after the originating session expired mid-login would
   rotate into an already-dead session and surface a raw 401 JSON page.
4. `_accounts()` trusted the stored list verbatim (duplicates / missing
   active identity possible in corrupt or legacy rows).
5. Cross-tab signal used `Date.now()` only — two changes in the same
   millisecond produce an identical value and fire no `storage` event.
6. Mid-session `401` in one tab did not notify other tabs.
7. Its E2E storage assertion (from `main`'s inventory suite) failed against
   the new signal key — this is also why PR #28's frontend CI job was red
   (Platform checks run `52686873461`: backend pass, frontend fail at the
   Playwright step).
8. No Escape/focus handling in the switcher; the trigger was disabled
   while the list loaded, which drops keyboard focus to `<body>`; avatars
   were rendered from any stored URL scheme.

PRs #26 (Phase 03.2 Market UI) and #27 (Phase 03.3 market preview) were
reviewed for compatibility only — both are market-pricing work, untouched.
They target the same `0008`/market surface; Phase 02 adds no market code,
no pricing, and `0009` does not collide with their migrations (verify at
integration time; #26/#27 heads must be re-based onto `0009` if they add
revisions).

## 3. Architecture decisions

- **Keep PR #28's session-scoped collection.** No new tables, no
  client-held account lists, no localStorage identity. Alternatives
  (per-user account table shared across browsers) would change the trust
  model — “remembered by this browser session” is the reviewed PR #28
  semantics and matches “anyone using this session can switch; signing out
  clears them all”, now stated in the UI.
- **Limit: `STEAM_ACCOUNTS_MAX_PER_SESSION` (default 5, 1–25).** Enforced
  authoritatively in the add callback: a *new* identity beyond the bound
  redirects to `/profile?account=limit` with the live session completely
  untouched (no rotation/consumption). Re-verifying a remembered identity
  at the limit is a switch and stays allowed. Concurrent adds cannot
  exceed the bound: each add is bound to the predecessor session hash and
  only one callback can consume it.
- **Removal semantics (deterministic):** inactive removal keeps the active
  identity; removing the active account activates the first remaining
  remembered account (collection order); removing the last one ends the
  session exactly like logout (`{loggedOut: true}`, cookie cleared). All
  paths rotate (consume-once) and preserve expiry. The UI only offers
  removal on inactive rows, with inline two-step confirmation.
- **Cross-tab sync stays reload-based** (PR #28): the originating tab
  notifies with a unique, secret-free signal value; other tabs reload and
  re-validate via `/v1/me`. This is deliberately stronger than in-place
  store resets for screens that fetch only on mount (stats, matches,
  notifications): a reload cannot display the former account under the new
  identity, and theme/language preferences (localStorage `cs2-theme`,
  server `settings`) survive because reload does not clear them. In-page
  generation/epoch guards remain as defence in depth (inventory store,
  profile sync, favorites).
- **Inventory: no backend rewrite.** The merged Phase 02.1/02.2 inventory
  service already keys its cache by verified SteamID, coalesces per
  account, enforces per-account cooldown + provider-wide DB limiter
  backoff, bounds pagination/retries, and re-checks the session token
  after every awaited upstream read — so a rotated-away session receives
  nothing. Phase 02 adds the missing cross-account regression coverage
  (§6) rather than new machinery. Provider gates stay fail-closed; no
  capability flag is bypassed; app ID 730 / context 2 handling is
  unchanged. No pull-to-refresh exists in `main` (searched: only
  `overscroll-behavior: contain`), so none was invented — the existing
  accessible refresh button + background-refresh-on-open remain the single
  refresh system.
- **Item presentation already complete** (audited, unchanged):
  `InventoryCard`/`InventoryDetails` render image (host-allowlisted via
  `safeSteamUrl`, fallback tile on failure), market/display name, type,
  category, rarity + rarity colour, weapon type, exterior, wear rating
  (only when Steam reports it), pattern template, StatTrak/Souvenir
  badges, tradable/marketable, stacked quantity; unknown types fall back
  to category `other` and are never dropped; nothing is fabricated.

## 4. Changes made

Backend (`backend/app/main.py`, `core/config.py`, `.env.example`):

- `GET /v1/accounts/steam`, `POST /v1/accounts/steam/add`,
  `POST /v1/accounts/steam/{steam_id}/switch` (integrated PR #28).
- `DELETE /v1/accounts/steam/{steam_id}` (new): consume-once rotation;
  inactive → same active; active → first remaining; last → logout
  semantics. Uniform `404` outside the collection, `403` without CSRF,
  `409` on lost consume race.
- Account-limit enforcement in the add callback (§3); expired-origin
  session check in the add callback; `_accounts()` de-duplicates and
  guarantees the active identity is a member (legacy NULL rows included);
  plain sign-in revokes the superseded session conditionally without
  failing a raced rotation.
- `docs/openapi.json` regenerated from the app (the contract test compares
  committed vs running schema); `tests/test_openapi_contract.py` surface
  list extended with the new DELETE route.

Frontend:

- `SteamAccounts.vue`: PR #28 switcher + count label (“n of 5”), remove
  buttons on inactive rows (48px) with accessible inline confirmation
  (focus moves to Cancel, pattern matching Profile’s FACEIT unlink),
  `?account=limit|existing|added` outcomes, https-only avatar rendering
  with initial fallback, `role="alert"` errors, Escape collapses and
  returns focus to the trigger; trigger stays enabled while the list
  loads so keyboard focus is never dropped.
- `utils/sessionChange.ts`: unique signal values (timestamp + sequence +
  random UUID); secret-free by construction and unit-tested.
- `app.vue`: storage-event reload (PR #28). `companion.ts`: notify on
  confirmed logout (PR #28) and on mid-session `401` handling. Theme is
  the only other localStorage key; no credentials, SteamIDs, CSRF tokens
  or account data are persisted client-side (guarded by unit + E2E tests).

Database: migration `0009` integrated unchanged from PR #28 (nullable
columns; legacy sessions keep working via the `_accounts()` fallback;
downgrade drops only the two new columns). Migration-head assertions in
`test_detector_events_migration.py` / `test_market_pricing_migration.py`
updated `0008 → 0009` (from PR #28). No data migration is required:
collections start empty and gain identities only through verified
callbacks.

## 5. Security review (adversarial pass)

Verified/tested: session fixation (fresh 40-char token per rotation,
never client-proposed); OpenID state single-use under replay (atomic
consume before network verification; replay test); cookie/state mismatch
does not consume another browser’s state; expired/cancelled/forged
callbacks create no session; CSRF required on add/switch/remove/logout
(old CSRF dies at rotation → 403); stale cookie after rotation → 401;
switch/remove enumeration → uniform 404; IDOR — every protected route
resolves the user from `request.state.session`, inventory uses the
session’s SteamID and re-validates the token after upstream awaits;
concurrent switch consumes exactly once (threaded test: one 200, loser
409/401, repeated 20×); concurrent logout vs profile-refresh/inventory
cannot resurrect data (token re-check after await); delayed responses
from a superseded account are discarded by epoch+generation guards and
never render under the new identity; logout revokes server-side and
clears all protected frontend state (epoch bump drops favorites/profile/
inventory, other tabs reload to Welcome). Provider failures during add
keep the last verified profile and never block identity verification.

Residual risks (documented, pre-existing or accepted): a plain sign-in
racing a switch in another tab can leave one orphaned-but-valid session
row until expiry (the browser keeps whichever cookie lands last; both
rows belong to identities verified in that browser); bfcache-restored
pages in a frozen tab are covered on Profile by the `pageshow` reload
and elsewhere by the storage reload — a tab frozen before either signal
revalidates on its next interaction via 401 handling; the frontend
“n of 5” label mirrors the backend default and would mislabel (not
mis-enforce) if an operator raises the setting.

## 6. Tests added

Backend (`test_steam_session_flow.py`, `test_inventory.py`):

- Limit refusal leaves cookie/account/collection/expiry/CSRF untouched;
  remembered identity at the limit switches (`account=existing`).
- Inactive removal: rotation, expiry preserved, removed identity → 404 on
  switch/remove, pre-rotation CSRF → 403, unknown id → 404, no CSRF → 403.
- Active removal → next account; last removal → logout semantics + 401s.
- Add-callback replay → `invalid`, no rotation; stale tab cookie → 401 on
  me/accounts/switch/remove.
- Expired originating session in add callback → `expired` redirect.
- Concurrent switch (two threaded clients, file SQLite): exactly one 200.
- Inventory cache/failure isolation per account across switch-backs,
  including a private-inventory failure not leaking `lastError` to the
  other account.

Frontend unit (`tests/session-change.test.ts`): signal uniqueness under
identical timestamps; only the signal key is written and it contains no
identity material; no-throw with missing/throwing storage; shell/store
wiring (source-level, same style as existing session tests).

Playwright (`tests/e2e/account-switching.spec.ts`, 5 tests, two distinct
mocked identities with different names, stats, matches, notifications and
inventory items): A→B→A with zero cross-account text on
identity/inventory/stats/matches/notifications at every step; removal
confirmation flow incl. Cancel-without-request, 44px targets and 320px
fit; keyboard operation + Escape/focus restore; second tab follows a
switch via the storage signal with no manual reload; expired session
after switching lands on Welcome with no identity residue. One existing
inventory E2E localStorage assertion was refined to allowlist the two
documented non-sensitive keys while asserting the signal value contains
no SteamID/CSRF (§2 item 7) — its protective intent is unchanged.

UI/UX Pro Max (skill v2.15.0, local searches run): *mobile account
switching* → mobile-first layout, pull-to-refresh restraint (no new
gesture system added); *accessible account selection / loading / error*
→ errors announced via `role="alert"`, every control has an accessible
name, loading uses `role="status"`; *inventory filtering touch targets*
→ ≥44px targets and spacing (switcher/remove verified by bounding-box
assertions in E2E); *internal navigation (nuxtjs)* → external Steam
redirect correctly uses a full navigation, internal routes keep
`NuxtLink`. Approved design preserved: dark charcoal/amber, Barlow
Condensed, existing navigation and dashboard untouched; reduced-motion
media query disables the chevron rotation.

## 7. Verification (actually executed in this sandbox)

| Check | Exact result |
| --- | --- |
| `pnpm install --frozen-lockfile` | Pass |
| `pnpm typecheck` (mobile + website) | Pass |
| `pnpm lint` | Pass |
| `pnpm test` | **44 passed** (40 baseline + 4 new) |
| `pnpm build` | Pass (mobile static + website SSR) |
| `pnpm audit --audit-level=low` | Pass, no known vulnerabilities |
| Full Playwright suite | **125 passed** (baseline 119 + PR #28’s 1 + 5 new), local Chromium via npm `@sparticuz/chromium` because the sandbox blocks the Playwright CDN; CI uses the standard browser install |
| Account-switching E2E `--repeat-each=20` | **100 passed** (5 tests × 20) |
| Backend race regressions ×20 (concurrent switch + replay/stale) | **20/20 runs passed** |
| `python -m compileall -q app alembic tests` | Pass |
| Backend `pytest -q -rs` | **555 passed, 23 skipped** (PG-only tests skip without URLs; 1 Starlette deprecation warning) |
| OpenAPI contract test | Pass (committed `docs/openapi.json` == running app) |
| `pip-audit -r requirements.lock.txt` (2.10.1) | Pass, no known vulnerabilities |
| Disposable SQLite migration round-trip | `upgrade head → downgrade base → upgrade head` Pass; single head `0009`; both new columns present |
| Docker Compose / PostgreSQL local | **Not executed locally** (no Docker/PostgreSQL in sandbox) — exact-head GitHub Actions evidence required; see PR checks |

Not run anywhere in this phase: real two-account Steam validation (no
authorized live accounts/credentials used; all Steam OpenID traffic is
mocked at the transport layer), live inventory/provider requests
(provider flags remain off), Android/device builds. Mocked coverage must
not be read as real-Steam proof — see the Persian Ubuntu owner guide
(`docs/PHASE02_UBUNTU_TESTING_FA.md`) for the supervised live test.

Exact-head CI on implementation `4cf1250…` (draft PR #31), all pass:
Platform checks run `53197962565` — frontend job `164738264535` (4m22s,
includes the standard Chromium install and full Playwright suite) and
backend job `164738264783` (1m43s, includes the PostgreSQL service,
PostgreSQL-backed tests and the Alembic upgrade/downgrade/upgrade
round-trip); Packaging run `53197962698` — docker-compose job
`164738265199` (1m16s, Compose build + HTTP smoke). A final docs-only
commit on top re-runs the same jobs on the delivered head.
Phase 01 `main` runs: Platform `53192304295`, Packaging `53192304221`
(both success). PR #28’s last run `52686873461` (backend pass / frontend
fail) is superseded by this branch; PR #28 itself was not modified,
merged or closed.

## 8. Limitations & deferred work

- Real-account validation (two Steam accounts, private inventory, Steam
  rate limits) is owner-supervised follow-up via the Persian guide.
- Account collections are per browser session by design; cross-device
  “remembered accounts” would be a new, separately reviewed feature.
- PostgreSQL concurrency and Compose smoke are CI-only evidence here.
- Market pricing (Phase 03) is untouched: the inventory contract and
  provider gates are unchanged, and `0009` leaves PR #26/#27 a clean
  re-base point. No pricing code was added or enabled.
- Known minor residual: frontend limit label mirrors the backend default
  (5) instead of reading it from the API (§5).

## 9. Owner live test

Persian step-by-step Ubuntu guide with exact commands (fetch/checkout,
install, DB backup, migration, backend/frontend start, authorized Steam
configuration, two-real-account switch/isolation checks, inventory
checks, troubleshooting): `docs/PHASE02_UBUNTU_TESTING_FA.md`. Secrets
belong only in the owner’s local `backend/.env`; never paste them into
chat or commits.

## 10. Review addendum

An independent adversarial review (`docs/reports/PHASE_02_INDEPENDENT_REVIEW.md`,
fix commit `b65bf57…`) supersedes three details above: the accounts list
is now `{accounts, maxAccounts}` in collection order with the bound
reported by the server (the §8 frontend-label residual is fixed);
logout `409` is handled deterministically; stored avatars are
https-only. Test counts became 556 backend / 127 Playwright.
