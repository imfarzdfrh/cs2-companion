# Phase 02 — Independent Adversarial Review (PR #31)

**Verdict: READY FOR OWNER APPROVAL**

| | |
| --- | --- |
| Reviewed base | `5337148f958ca6d2bbe0ad173a8573d239cfb010` (`main`) |
| Expected head at review start | `ffb70d77f0a49c442612a9b7727721233c00f6d1` |
| Fix commit produced by this review | `b65bf5755968bec9fb6a2efd3d54e987bc3c3c28` |
| Final head | this review's docs commit on top of `b65bf57…` (exact-head CI on PR #31) |
| Scope reviewed | Complete PR #31 diff vs base (24 files at review start), re-read line by line; delivery report claims re-verified against the code and re-executed tests, not taken on trust |

Method: fresh adversarial read of `backend/app/main.py` auth/session code,
all account endpoints, the companion/inventory stores and the switcher;
independent runs of the full local matrix; exact-head GitHub Actions after
fixes. No live Steam/provider requests were made; all Steam OpenID traffic
in tests remains transport-mocked, and real-account validation is still
owner-supervised only (`docs/PHASE02_UBUNTU_TESTING_FA.md`).

## Defects found and fixed in this review

### F1 (real defect) — frontend hardcoded the account limit

`SteamAccounts.vue` carried `MAX_ACCOUNTS = 5` mirroring the backend
default by convention. With any non-default
`STEAM_ACCOUNTS_MAX_PER_SESSION` the label and the limit toast would
misstate the enforced bound (enforcement itself was correct).

**Fix:** `GET /v1/accounts/steam` now returns
`{accounts: [...], maxAccounts: <server setting>}` in collection order.
The frontend renders only the server-reported bound (the pre-load
fallback value is never displayed, because the count label exists only
after a successful load overwrites it), and the limit toast no longer
embeds a number. Backend test asserts the reported bound follows
configuration (`monkeypatch` to 2 → `maxAccounts == 2`); E2E covers the
`?account=limit` outcome rendering. OpenAPI regenerated (contract test
green).

### F2 (real defect) — logout `409` fell into the “unknown outcome” branch

`POST /v1/auth/logout` answers `409` when a concurrent tab already
consumed the presented session. The store treated any non-401/403 error
as an unknown outcome (`sessionUncertain`, “server response was
unavailable”) — but a 409 is deterministic: the held cookie is dead.

**Fix:** logout `409` now clears local state like a confirmed sign-out
(notify other tabs, epoch-clear, Welcome) with an honest message.
New E2E test drives a mocked 409 logout and asserts Welcome, identity
gone, and absence of the “unconfirmed” notice. Convergence when the
other tab *switched* rather than logged out is via the storage reload
(both tabs notify; the reloaded tab revalidates `/v1/me` with the
current cookie jar).

### F3 (minor hardening) — stored avatars allowed `http://`

`profiles.clean_avatar` accepted any http(s) URL; stored avatars render
as `<img>` sources on secure pages (http would be mixed content at best).

**Fix:** https-only retention (Steam `avatarfull` is https), with a
dedicated profile test (http/protocol-relative dropped, https kept).
The Phase 02 switcher already https-gated rendering; this closes the
shared `PlayerAvatar` path at the single storage choke point.

## Priority findings

1. **Authentication / rotation / CSRF / add / switch / remove — PASS.**
   Fresh tokens per rotation (never client-proposed), login state
   atomically consumed before OpenID verification and bound to the
   `cs2_login` cookie via digest comparison, add-login bound to the
   originating session hash, expiry of that session re-checked in the
   callback, CSRF enforced on every write by `current_user`
   (compare_digest), uniform `404` outside the collection for
   switch/remove, identity always resolved from the server session.
   Residuals (documented, accepted): a plain sign-in racing a switch in
   another tab may leave one orphaned-but-valid session row until expiry
   (browser keeps the last cookie; both rows belong to browser-verified
   identities — unchanged from pre-Phase-02 behaviour); `_accounts()`
   assumes the session's user row exists (guaranteed by FK cascade).
2. **Concurrency / stale-session protection — PASS.** Consume-once
   conditional `DELETE` (`rowcount == 1`) serialises switch/remove/
   logout/add-callback; threaded test (exactly one 200, loser 409)
   re-run 20/20 in this review; stale cookie → 401 and stale CSRF → 403
   covered; inventory and profile-refresh handlers re-validate the
   session token after every awaited upstream call, so a rotated-away
   session receives nothing.
3. **Removal semantics — PASS.** Inactive removal keeps the active
   identity; active removal activates the first remaining identity in
   collection order (deterministic, documented, tested); removing the
   last identity ends the session exactly like logout
   (`loggedOut: true`, rows gone, 401 thereafter). Stale collection
   entries whose user rows no longer exist are filtered deterministically.
4. **Limit consistency — FIXED (F1).** Single source of truth is now the
   server setting, reported to the client; enforcement remains in the
   callback (a pre-check at add-start would wrongly block
   re-verifying a remembered identity at the limit).
5. **Cross-tab sync / cache isolation — PASS.** Unique secret-free
   signal values (timestamp + sequence + UUID — same-millisecond
   collisions tested); other tabs reload and revalidate via `/v1/me`;
   multi-tab E2E asserts the untouched tab lands on the switched
   identity with no manual reload. Inventory cache is keyed by verified
   SteamID with per-account failures; a private-inventory failure for
   one account neither serves nor poisons the other's data (new backend
   test). Reload-based sync is deliberately stronger than in-place
   resets for mount-only screens (stats/matches/notifications).
6. **Inventory cross-account leakage — PASS.** Backend: session-derived
   SteamID only, token re-check after await, per-account cache +
   failure TTLs. Frontend: epoch/generation guards plus steamId match
   on responses; late answers for a superseded account are dropped
   (pre-existing inventory E2E). A→B→A E2E asserts zero cross-account
   text on identity, inventory, stats, matches and notifications at
   every step (20× repeat in the delivery phase; re-run green here).
7. **Migration 0009 / PostgreSQL — PASS with one minor residual.**
   Two nullable additive columns, single head `0009`, downgrade drops
   exactly those columns; legacy NULL-collection sessions keep working
   via `_accounts()`. Re-run locally: SQLite
   `upgrade head → downgrade base → upgrade head` green. CI backend job
   (PostgreSQL service) re-ran its Alembic round-trip and PG suites on
   the fix commit — green. Residual: row-level JSON write/read of
   `steam_accounts` on PostgreSQL rests on SQLAlchemy's standard
   `JSON` dialect mapping (the migration itself applies on PG in CI);
   the owner's live guide exercises the real deployment database.
8. **New E2E assertions — PASS (meaningful).** The two-identity suite
   checks absence as well as presence on five surfaces, drives removal
   through Cancel (asserting no DELETE was sent) and confirmation,
   verifies keyboard/Escape/focus, second-tab following, expiry, the
   limit outcome, and now the logout-409 path. Mocks assert CSRF
   headers server-side-by-proxy (a wrong token fails the test).
   Remaining mock-level gap accepted: full add-completion is backend
   covered; E2E covers add-start and every post-callback outcome page.
9. **Touch targets — PASS.** Switcher trigger/choices/add are 48px,
   remove is 48×48, confirmation actions ≥44px; E2E asserts bounding
   boxes and 320px no-overflow. The pre-existing inventory 44px
   regression remains in the (green) full suite.
10. **Approved design intact — PASS.** `git diff` vs base touches no
    asset CSS, dashboard, welcome or inventory components; the switcher
    is one scoped-styles panel reusing existing profile variables,
    Barlow Condensed and the approved navigation. A diff secret-pattern
    scan found no credential material.

## Delivery-report claims (re-verified)

`docs/reports/PHASE_02_MULTI_ACCOUNT_INVENTORY.md` was accurate for head
`ffb70d7…`. Superseded by this review's fixes: the accounts-list shape
(now the `{accounts, maxAccounts}` envelope, collection order), the
frontend-limit residual in its §8 (fixed, F1), logout-409 handling
(F2), and avatar scheme policy (F3). Test counts moved 555 → 556 backend
(F3 test) and 125 → 127 Playwright (limit-outcome and logout-409 E2E).
The report's mocked-vs-real Steam distinction is explicit and correct:
no real Steam validation is claimed anywhere.

## Evidence (executed in this review)

| Check | Result |
| --- | --- |
| `pnpm typecheck` / `pnpm lint` | Pass |
| `pnpm test` | 44 passed |
| `pnpm build` | Pass |
| `pnpm audit --audit-level=low` | No known vulnerabilities |
| Full Playwright (local Chromium via npm build; CDN blocked in sandbox) | **127 passed** |
| Backend `pytest -q -rs` | **556 passed, 23 skipped** (PG-only), compileall pass |
| Concurrent-switch race test ×20 | 20/20 |
| Disposable SQLite migration round-trip | Pass, single head `0009` |
| `pip-audit` (2.10.1) | Clean |
| Exact-head CI on fix commit `b65bf57…` | Platform run `53202049798` frontend ✅ backend ✅ (PostgreSQL + Alembic round-trip); Packaging run `53202040961` docker-compose ✅ |

PRs #26/#27 (market) and #28 remain open and untouched; nothing was
merged, no provider was enabled, and no live Steam request was made.

**READY FOR OWNER APPROVAL**
