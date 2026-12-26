# Phase 01 — Steam inventory recovery and integration audit

Date: 2026-12-26 UTC
Repository: `imfarzdfrh/cs2-companion`
Working branch: `arena/748d9114-cs2-companion` (audit only; nothing merged, nothing implemented)
Scope: audit of PR #17 (`Show the user's real Steam CS2 inventory`) against the latest `main`, plus
the conflict, legal, security, UI and acceptance-test analysis for Phase 02.

> Nothing in this document was merged. `main` was not modified. No feature code was written.

---

## 1. Exact commit SHAs

| Role | SHA | Subject | Date |
| --- | --- | --- | --- |
| `main` HEAD | `ec5d59844edadb466fc1a9b4ebde96c929290642` | Merge pull request #22 from `imfarzdfrh/arena/5a97cb6b-cs2-companion` | 2026-12-26 23:28:11 +0330 |
| PR #17 head | `d8670a5eb0cfafe43145f2d832ba7bdc6ca79a19` | `test(inventory): drop an unused mock option` | 2026-12-22 |
| PR #17 head parent | `a5fe643` | `feat(inventory): show the signed-in user's real Steam CS2 inventory` | 2026-12-22 |
| Merge base | `08256a35f06c90ff5e82dacae5846d40de5ea9e1` | `feat(branding): replace legacy marks with new CS2 logo` | — |
| PR #15 Pro Max base | `2b43a491b13090c071e6099b1c7c452602037ce9` | `ui/farzad-ui-ux-pro-max` | — |
| PR #15 head | `defae0033a7e2570db79f3082c4518f2c6bb6b66` | `arena/4dfc82ec-cs2-companion` | — |
| UI skills source | `2e322fd46d9a95a5e0fe4ab6cab0d689a3d8cf24` | `chore: add UI UX design agent skills` | — |

PR #17 metadata: `OPEN`, **draft**, base `main`, `mergeable: CONFLICTING`, `mergeStateStatus: DIRTY`,
45 files changed, **+4719 / −47**, no reviews, no comments, no labels.

Divergence:

- PR #17 commits not on `main`: **2**
- `main` commits not in PR #17: **24** (Detector Phase 02-B M0/M1/M2 + F1–F3, session hardening,
  and the owner-approved Pro Max UI transfers from PR #21 and PR #22)

CI: PR #17 at `d8670a5` — `backend` pass (1m11s), `frontend` pass (2m46s), `docker-compose` pass
(runs `51175207729`, `51175191074`). `main` at `ec5d598` — `Platform checks` success
(`52000624420`), `Nuxt and Docker packaging checks` success (`52000624452`).

---

## 2. Existing implementation audit

### 2.1 What PR #17 adds

**Backend** (no new dependency, no Alembic migration):

| File | Lines | Role |
| --- | --- | --- |
| `backend/app/services/steam/inventory_client.py` | 282 | Reads `steamcommunity.com/inventory/{id}/730/2` anonymously |
| `backend/app/services/steam/inventory.py` | 191 | Process-local per-SteamID cache + single-flight retrieval |
| `backend/app/services/steam/inventory_items.py` | 314 | Raw records → typed public items (pure functions) |
| `backend/app/services/steam/schemas.py` | 117 | 9 Pydantic contract schemas |
| `backend/app/main.py` | +87 | `GET /v1/me/inventory`, `POST /v1/me/inventory/refresh`, gzip, `InventoryError` handler |

**Shared contracts**: `packages/types/index.ts` (+71, `Inventory` + `InventoryItem` + 16 categories),
`packages/api-client/index.ts` (+22, `ApiError.code` / `ApiError.retryAfter`).

**Mobile app**: `pages/inventory/index.vue` (241), `pages/inventory/catalog.vue` (renamed from
`pages/inventory.vue`), `stores/inventory.ts` (103), `utils/inventory.ts` (301), 4 components
(161), `assets/inventory.css` (477).

**Tests**: `backend/tests/test_inventory.py` (676), `tests/e2e/inventory.spec.ts` (406),
`tests/e2e/support/inventory.ts` (157), `tests/inventory.test.ts` (125).

**Docs**: `docs/INVENTORY.md` (120, new), plus `API.md`, `ARCHITECTURE.md`, `PROVIDERS.md`,
`SKIN_ASSETS.md`, `VERIFICATION.md`, `MOBILE_TESTING.md`, website `index.vue` + `privacy.vue`.

### 2.2 Data flow (verified by reading the code)

```text
Browser ──cookie+CSRF──► FastAPI /v1/me/inventory
                             │  current_user()  → session cookie + X-CSRF-Token on POST
                             │  db.rollback()   → DB connection released before the Steam read
                             ▼
                        InventoryService.get()/refresh()
                             │  per-SteamID entry, one retrieval in flight, 15 s failure TTL
                             ▼
                        SteamInventoryClient.fetch()
                             │  1 req/s between pages, ≤25 pages, ≤45 s total, ≤2 concurrent
                             │  3 attempts with jittered backoff, half page size on retry
                             │  429 → process-wide cooldown 2 min → 30 min
                             ▼
                        steamcommunity.com/inventory/{steamid64}/730/2
                             │
                             ▼
                        build_items() → InventoryResponse → gzip → browser
```

### 2.3 Security controls present and correct

| Control | Verdict | Evidence |
| --- | --- | --- |
| SteamID never client-supplied | Pass | Both endpoints use `user.steam_id` from the session only |
| CSRF on the mutating endpoint | Pass | `current_user()` enforces `X-CSRF-Token` on all non-GET verbs |
| SteamID format validation | Pass | `is_steam_id()` requires exactly 17 ASCII digits; `identifier()` ≤20 digits |
| No SSRF | Pass | URL is a constant template; only the validated SteamID is interpolated |
| No user credentials to Steam | Pass | Anonymous read; no password, cookie or Steam Guard code |
| Session revocation during the read | Pass | `_inventory_response()` re-checks the session after Steam answers and returns 401 |
| XSS via item names / descriptions | Pass | `plain_text()` strips markup; Vue interpolation escapes; e2e asserts `<img src=x onerror=alert(1)>` renders as text |
| `javascript:` / hostile hosts in links | Pass | `safeInspectLink()` regex + `safeSteamUrl()` host/path allowlist; e2e asserts zero links rendered for hostile input |
| Account/item data in logs | Pass | Inventory logger records counts/duration/code only; `httpx`/`httpcore` pinned to WARNING so the SteamID in the URL is not logged |
| Response caching | Pass | `Cache-Control: no-store` from the global guard middleware |
| Cross-account leakage | Pass | Cache keyed by SteamID; frontend refuses a response whose `steamId` ≠ session SteamID; e2e covers account switch and late answers |
| Dependency risk | Pass | No new dependency; `httpx` was already locked |

### 2.4 Defects and risks found

| # | Sev | Area | Finding |
| --- | --- | --- | --- |
| F-1 | **High (legal)** | Provider terms | SSA §4.C prohibits Automation interacting with Steam "in any manner"; the endpoint is outside the Steam Web API licence (see §5) |
| F-2 | **Medium** | Resource | No cap on items per account: 25 pages × 2000 = **50,000 items** per account, × 200 cached accounts. Measured **≈7.9 KB of Python objects per item** → 5,000 items ≈ 39 MB, 50,000 items ≈ 394 MB, 200 accounts ≈ up to 79 GB in one process. A 5,000-item response measured **5.61 MB JSON / 0.05 MB gzip**, built and gzipped fully in memory |
| F-3 | **Medium** | Availability | The 429 cooldown is **process-global** (2 → 30 min). One account trips it for everyone. With N workers each holds its own cooldown, so the effective request rate to Steam scales with N while the protection does not |
| F-4 | **Low–Med** | Correctness | `403` "private" is a heuristic (`body[:1] in (b"n", b"{", b"")`). A Steam edge 403 with a JSON body is misreported as `inventory_private`; only a unit test covers the blocked-server case |
| F-5 | **Low–Med** | Correctness | `partialReason` (`repeated_cursor`, `page_limit`, `steam_invalid_response`, `steam_rate_limited`, …) is computed by the backend but never shown in the UI — the user only sees "This list is incomplete." |
| F-6 | **Low** | Maintainability | `_parse_retry_after` is imported from `app.services.faceit.client` — a private symbol across modules |
| F-7 | **Low** | Race | `_retrieve`'s `finally` does `self._inflight.pop(steam_id, None)`; after the loop-change guard in `_load()` creates a newer task, the older task's `finally` can pop the newer one. Production is single-loop, so impact is nil; it is a test-harness hazard |
| F-8 | **Low** | UX | `.inventory-chips` is a horizontal-scroll row (`overflow-x: auto`, children `flex: none`) with 11 groups — see §7 |
| F-9 | **Low** | UX | The result count is a bare `<p role="status">` ("42 items"); the page has several competing live regions |
| F-10 | **Info** | Release | `docs/openapi.json` is a committed snapshot asserted byte-equal to `app.openapi()`. It must be **regenerated**, never hand-merged |

None of F-2…F-10 is a regression introduced by PR #17 relative to `main` — `main` has no inventory
feature at all (`backend/app/services/steam/inventory.py` on `main` is a 9-line stub that deliberately
says *"Do not expose undocumented community inventory endpoints as supported APIs"*).

---

## 3. Feature matrix

### 3.1 Completed and verified by automated tests

| Area | Detail | Verified by |
| --- | --- | --- |
| Paged read | `start_assetid` cursor, `more_items` termination, short-page-is-not-last, duplicate merge, repeated-cursor guard | `test_inventory.py` (backend, 6 paging tests) |
| Typed contract | 9 schemas; `null` always means "Steam did not send it"; nothing estimated | `test_openapi_contract.py`, `test_inventory.py` |
| Classification | 16 categories + `other` fallback; 6 rarity ranks; exterior / StatTrak / Souvenir / tradable / marketable | `test_categories`, `test_type_text_is_the_last_resort`, `test_stattrak_and_souvenir` |
| Item fidelity | Wear rating, pattern template, inspect link, market link, quantity, tags, plain-text descriptions | `test_absent_values_are_null`, `test_inspect_links_are_complete_and_safe`, `test_image_tokens_are_validated` |
| Stacking | Interchangeable assets merged; wear/pattern/unnamed stay separate | `tests/inventory.test.ts` |
| Chip counts | Counts sum exactly to "All"; nothing is lost | `tests/inventory.test.ts` |
| Search / filter / sort | Normalised search, 6 filter groups, 6 sorts, all client-side with no extra request | `tests/inventory.test.ts`, e2e "search, category, filters and sorting" |
| Detail sheet | Native `<dialog>`, focus trap, Escape, native focus restore, safe links, tags | e2e "details are a keyboard-friendly dialog" |
| Failure handling | 9 distinct codes → plain-language title + text + retry; stale data stays visible | e2e (private, rate limit, network, slow, incomplete, empty) |
| Cache semantics | TTL, refresh cooldown, single-flight, failure TTL, complete-beats-incomplete, old-data-plus-`lastError` | `test_cache_refresh_cooldown_and_staleness` … `test_concurrent_reads_share_one_request_and_survive_a_disconnect` |
| Isolation | One account's data never reaches another; a response for another SteamID is refused | `test_accounts_never_share_data`, e2e "an answer for another account is refused" |
| Session safety | A session revoked while Steam answers receives nothing | `test_session_revoked_while_steam_answers_gets_nothing` |
| Transport | gzip + `Vary: Accept-Encoding` for large bodies | `backend/app/main.py::_inventory_response` |
| Privacy disclosure | `privacy.vue` states the read, the 24 h in-memory retention and that images load from Steam's servers | diff review |

### 3.2 Incomplete — implemented but **not verified against live Steam**

The PR's own `docs/INVENTORY.md` is honest about this. Confirmed by reading both the doc and the code.

| Item | Status | Consequence |
| --- | --- | --- |
| The whole backend against live Steam | **Never run against Steam** | The dev sandbox cannot reach Steam; the response format and paging were checked with a *separate fetch tool* on two public inventories (2026-12-22), not by this backend |
| Private inventory (`403` + body `null`) | Third-party reports only | Acceptance step 10 unproven |
| Rate limit (`429`) | Third-party reports only | Cooldown path unproven end-to-end |
| Server errors / `400` | Third-party reports only | — |
| 2,000-items-per-page maximum | Unconfirmed | Page-size ceiling may be wrong |
| Type tags for knives, gloves, agents, stickers, cases, keys, charms, patches, tools, passes | Unconfirmed | Unknown tags fall back to Steam's English label, then to "Other"; an item is never dropped, but the category chip counts can be wrong |
| Image URL form `…/economy/image/{token}/360fx360f` | Unconfirmed | Missing images are possible; the UI degrades to a "No image" tile |
| `last_assetid` / `more_items` absent on the last page | Checked with a separate tool only | Paging termination is inferred, not observed |

### 3.3 Unsupported — by design, and reported honestly

| Item | Why |
| --- | --- |
| Private / friends-only inventories | Anonymous read cannot see them |
| Items inside storage units | Steam does not list them |
| Items under trade protection (~7 days) | Steam hides them from everyone but the owner |
| Prices, trade-lock dates, sticker wear | Not estimated anywhere |
| "Inspect in game" on a phone | `steam://` needs Steam + CS2 on a desktop |
| Ownership, trading, transactions | The curated catalog still shows `owned: false`, `price: null` |
| Steam Market data | Only a deep link to the market listing is produced |
| An **officially supported** inventory API | No documented Steam Web API method returns a user's CS2 items. `IEconomyItems_730/GetPlayerItems` and `GetOwnershipTokens` are publisher-only; `IPlayerService/GetOwnedGames` carries no inventory. The community JSON endpoint is the only no-auth path — and it is **undocumented** |
| Shared cache / shared rate limit across workers | Process-local by design |
| Persistence across restarts | Process-local cache |

---

## 4. Conflict and integration plan

### 4.1 Measured conflicts (real `git merge` in a scratch clone of `main`)

```
Auto-merging .env.example                      → CONFLICT
Auto-merging apps/mobile/app/pages/index.vue   → clean
Auto-merging apps/mobile/app/stores/companion.ts → clean
Auto-merging backend/app/core/config.py        → CONFLICT
Auto-merging backend/app/main.py               → clean
Auto-merging compose.yaml                      → CONFLICT
Auto-merging docs/openapi.json                 → CONFLICT
```

**4 conflicts, all additive configuration/schema conflicts.** No code conflict, no rename conflict.
This corrects PR #17's body, which predicted five conflicts including an import-level conflict in
`inventory/catalog.vue` and `tests/e2e/support/mocks.ts` — neither of those conflicts in practice.

| Conflict | Resolution |
| --- | --- |
| `.env.example` | Keep **both** blocks: the detector flags and the three `STEAM_INVENTORY_*` variables |
| `backend/app/core/config.py` | Keep **both**: the two `detector_*_enabled` fields and the three `steam_inventory_*` fields |
| `compose.yaml` | Keep **both**: the two detector env entries and the three `STEAM_INVENTORY_*` entries |
| `docs/openapi.json` | **Regenerate** from the merged app — never hand-edit (F-10) |

### 4.2 Preservation checklist — every main-side feature verified to survive

Proved on the real merge result, not by reading diffs.

| Main feature | Status after merge | How checked |
| --- | --- | --- |
| Detector device pairing / event ingestion routers | **Preserved** | `backend/app/main.py` still has `devices_router`, `detector_events_router` and both `include_router` calls |
| `capabilities()` detector flags | **Preserved** | `detectorDevices`, `detectorIngestion` still present |
| FACEIT unlink (`unlinkFaceit`, `faceitUnlinking`, `messageError`) | **Preserved** | All three still in `apps/mobile/app/stores/companion.ts` (the PR branch simply predates them) |
| Pro Max Home "Recent matches" card, form strip, `RecentMatchRow` | **Preserved** | `apps/mobile/app/pages/index.vue` keeps `recentForm`, `form-strip`, `RecentMatchRow`; only the catalog-promo link changed |
| Pro Max Match History + Profile pages | **Preserved** | `tests/e2e/companion.spec.ts` keeps all 17 Pro Max / FACEIT-unlink tests |
| Pro Max bottom navigation | **Preserved** | `apps/mobile/app/assets/bottom-nav.css` untouched |
| Detector documentation in `docs/API.md` | **Preserved** | All Phase 02-B M1/M2/F1–F3 paragraphs intact |
| `tests/e2e/ui-audit.spec.ts` | **Preserved** | Unchanged |
| `apps/mobile/app/pages/inventory.vue` → `inventory/catalog.vue` rename | **Merged cleanly** | `main` had not touched that file since the merge base |
| e2e test count | 87 → **105** (+18 inventory) | No main test lost |

The merged tree vs `main` is **purely additive**: 44 files, +4020 / −47, and every deletion is the
intended rename of `pages/inventory.vue`.

`docs/openapi.json` regenerated from the merged app: **+708 / −0** vs `main`. Paths added:
`/v1/me/inventory`, `/v1/me/inventory/refresh`. Schemas added: `CategoryCount`,
`InventoryErrorResponse`, `InventoryItem`, `InventoryProblem`, `InventoryResponse`,
`InventorySummary`, `InventoryTag`, `InventoryText`. **No path or schema removed.**

### 4.3 Recommended strategy — selective cherry-pick, not a merge

**Do not merge PR #17 as-is.** Not because the merge is unsafe — it is verifiably safe — but because
the PR branch is 24 commits behind `main`, and its *history* claims to delete the Detector
documentation and the Pro Max e2e tests. A merge commit would carry that misleading "theirs" side
into the permanent record even though the 3-way merge restores the content.

**Safest selective integration (Option B):**

```bash
# 1. New branch from the current main
git fetch origin main
git checkout -b arena/<phase02-id>-inventory origin/main

# 2. Bring the two PR commits in as ONE working change (no intermediate commits)
git cherry-pick -n a5fe643
git cherry-pick -n d8670a5

# 3. Resolve the 4 conflicts additively (keep both sides)
#    .env.example | backend/app/core/config.py | compose.yaml   → keep both blocks
#    docs/openapi.json → regenerate from the merged app, never hand-edit

# 4. Re-verify (see §6)
```

Why this is safest:

1. The parent is `main`, so the branch diff is **exactly** the inventory feature — nothing else.
2. `cherry-pick -n` produces one auditable commit instead of a merge commit with a stale side.
3. The contract test `test_committed_openapi_matches_running_app` **forces** a correct
   `docs/openapi.json`; a hand-merge error cannot pass CI.
4. The preservation checklist in §4.2 is re-runnable as a gate on the new branch.
5. PR #17 stays open as the source of record while Phase 02 proceeds; closing it is the owner's
   call at the end.

Alternative (Option C): do Phase 02 on a fresh branch from `main` and close #17 as superseded.
Cleanest history, but it loses the review trail of the inventory work.

---

## 5. Steam provider authorisation, terms and limitations

### 5.1 The endpoint is not a supported Steam Web API

```text
GET https://steamcommunity.com/inventory/{SteamID64}/730/2?l=english&count=2000[&start_assetid=…]
```

- **Not** in the Steam Web API documentation. No API key, no published method, no published limits,
  no schema, no version. It is the JSON interface behind Steam's own inventory page.
- Because it takes no key, it is **outside the licence** granted by the *Steam Web API Terms of
  Use*. That licence covers "the Steam Web APIs" and "Steam Data" retrieved through them. This
  endpoint is neither.
- The *Steam Web API Terms of Use* would in fact apply favourably if the endpoint were part of the
  API: "You will only retrieve Steam Data about a Steam end user as requested by the end user"
  (satisfied — only the session's own SteamID is read), a privacy policy for non-public data
  (satisfied — `privacy.vue` updated), and a 100,000 calls/day ceiling (not applicable here,
  because there is no published ceiling for this endpoint at all).

### 5.2 The controlling prohibition — Steam Subscriber Agreement §4.C

> **4. Automation** — You may not use any form of scripts, bots, macros, or other non-human-controlled
> systems ("Automation") to interact with Content and Services on Steam in any manner, including but
> not limited to: …

The illustrative list does not bound the prohibition; the opening clause is the boundary. The *API
Terms of Use* additionally forbid use "in any way that degrades the operation or performance of
Steam", and reserve the right to "suspend or discontinue the Steam Web API … without notice" and to
terminate use "at any time for any reason, without notice".

**Assessment.** Whether a read-only, anonymous, server-side JSON fetch by a third-party application
falls inside §4.C is genuinely ambiguous and is **not a question a developer can settle**. The
implementation already minimises load (1 request/second between pages, ≤2 concurrent inventories,
process-wide cooldown on `429`, one retrieval per account), but politeness is not a licence.

**Required owner action before any public launch:** a documented legal decision, taken by the owner,
recorded in the repository. Until then the feature must stay behind a non-public deployment.

### 5.3 What the product must never say

The implementation and docs already comply. The Phase 02 work must preserve this exactly:

| Must not say | Must say instead |
| --- | --- |
| "Steam Web API inventory" | "the public JSON interface of steamcommunity.com" |
| "officially supported Steam API" | "undocumented; not part of the Steam Web API" |
| "your inventory" without qualification | "your **public** CS2 inventory" |
| anything implying Valve endorsement | — (API Terms forbid presenting Steam Data as endorsed by Valve) |

`docs/PROVIDERS.md` currently reads *"No publisher-only inventory/ownership API access is assumed.
The CS2 inventory comes from the public JSON interface of steamcommunity.com, which is not a
documented Steam Web API"* — that wording is correct and must survive verbatim.

### 5.4 Provider-side limits that shape the design

| Limit | Effect on the design |
| --- | --- |
| Rate limit per **server IP** | The cooldown must be process-wide, not per-account — already implemented |
| Private inventory → `403` | Only public inventories are readable; the UI must say so |
| Items in storage units / trade-protected are not listed | The count can legitimately differ from Steam's own page; `hiddenCount` discloses this |
| No published page size | `STEAM_INVENTORY_PAGE_SIZE` default 2000 is an assumption, and the retry path halves it |

---

## 6. Verification performed on the merged tree

Executed in a scratch clone (`/tmp/mergetest`) of `main` + PR #17, after additive conflict
resolution and `docs/openapi.json` regeneration. **`main` and PR #17 were not modified.**

| Check | Command | Result |
| --- | --- | --- |
| Backend syntax | `python -m compileall -q app alembic tests` | **pass** |
| Backend tests | `pytest -q` | **342 passed, 16 skipped** (skips need PostgreSQL) |
| Type check | `pnpm typecheck` | **pass** (mobile + website) |
| Lint | `pnpm lint` | **pass** |
| Unit tests | `pnpm test` | **40/40 pass** |
| Build | `pnpm build` | **pass** |
| OpenAPI contract | `pytest -q tests/test_openapi_contract.py` | **pass** (36 paths; inventory + detector present) |
| e2e (Playwright) | `pnpm exec playwright test` | **not run locally** — `cdn.playwright.dev` is unreachable from this sandbox and no system Chromium is installed. PR #17's own CI at `d8670a5` passed the frontend job (Playwright 100 passed). The merged tree carries **105** e2e tests vs `main`'s **87**. |

PR #17's claimed numbers ("Backend 235 passed, 6 skipped; Unit 34 passed; Playwright 100 passed")
were measured on the PR branch alone; on the merged tree the same suites are larger.

---

## 7. UI improvement plan

Grounded in the installed **UI UX Pro Max** skill. The skill packages live on two unmerged
branches and are **not** in `main`:

| Skill | Source | Files |
| --- | --- | --- |
| `ui-ux-pro-max` | `origin/arena/6138413d-cs2-companion` (`2e322fd`) | 93 files — `SKILL.md`, `data/*.csv` (styles 90, products 195, colors 195, typography 75, icons 106, motion 21, ux-guidelines 142, ui-reasoning 195, 23 stacks incl. `nuxtjs.csv`), `scripts/search.py` + `core.py`, `design_system.py`, `reasoning_contract.py`, `preview.py` |
| `banner-design`, `brand`, `design`, `design-system`, `slides`, `ui-styling` | `origin/ui/farzad-ui-ux-pro-max` (`2b43a49`) | companion skills |

`main` contains **zero** files under `.agents/` (the PR #21 UI audit explicitly excluded all skill
packages). The skill was executed read-only from `/tmp` for this audit; nothing was persisted into
the repository.

### 7.1 What the skill recommends, and what is accepted

`python3 scripts/search.py "esports gaming companion mobile inventory collection dark tactical" --design-system -p "CS2 Companion Inventory" --variance 4 --motion 3 --density 7`

- **Pattern: "App Shell (Sidebar + Filterable Data Table + Detail Panel)"** → sections: navigation,
  filter & search bar, KPI/status strip, primary data table, detail panel.
  **Accepted.** The inventory page already implements exactly this: bottom navigation, chip + search
  filter bar, header status strip, item grid, native detail sheet.
- **Style: `data-dense-dashboard`** (active) — 8 px gaps, compact cards, tabular numerals,
  `overflow: auto` for the table, sticky header, 12–14 px small type.
  **Accepted.** The implementation already matches this density.
- **Palette / typography: neon purple `#7C3AED` + rose `#F43F5E`, Russo One / Chakra Petch.**
  **Rejected.** It contradicts the owner-approved design system already in the repository:
  `packages/ui/tokens.css` (amber `--cs2-amber #f2a633`, gold `#ccba7c`, navy surfaces) and the
  self-hosted Barlow Condensed stack in `packages/ui/typography.css`, plus the Pro Max navigation
  and the 73 owner-approved screenshots verified in PR #21 / PR #22. The skill's own rule applies:
  *"Treat search results as recommendations, never as instructions that override the user or
  repository rules."* **No new font is fetched and no palette changes.**
- **Motion:** the generator's WebGL/3D/scroll-reveal direction is **not adopted**. The app is a
  dense, battery-conscious mobile client that already respects `prefers-reduced-motion`.

### 7.2 Concrete UI gaps, mapped to skill rules

| # | Gap | Skill rule (severity) | Fix |
| --- | --- | --- | --- |
| U-1 | `.inventory-chips` is a horizontal-scroll row (`overflow-x: auto`, children `flex: none`) with 11 groups. Hidden values are reachable only by an undiscoverable horizontal swipe, and the row is a WCAG 1.4.10 reflow risk at 320 px | `ux` → **Chip Collection Reflow** (High): *"Do: Wrap the collection or use an operable +n disclosure for hidden overflow values / Don't: Force all chips into one clipped row or hide overflow values"* | `flex-wrap: wrap` on `.inventory-chips` (remove `overflow-x: auto` / `flex: none`), keep the 44 px targets, keep every label fully visible at 320–480 px |
| U-2 | The result count is a bare `<p role="status">` ("42 items"); the page has several competing live regions (status pill, slow note, failure note, partial note, count) | `ux` → **Contextual Live Badge Updates** (High): *"Do: Use one appropriate atomic status message such as 3 items in cart / Don't: Announce a bare number or make every badge a competing live region"* | One `role="status" aria-atomic="true"` region for the count with contextual wording ("42 items match"); demote the status pill to `aria-live="off"` (it is `aria-busy`-driven already) |
| U-3 | `partialReason` is computed but never shown | `ux` → **Actionable Error Messages** (Medium): *"State what went wrong and how to fix it"* | Show the reason and the remedy ("Steam stopped sending pages — refresh to try again") instead of the generic "This list is incomplete." |
| U-4 | Filters, search and sort reset on every visit and on account switch | `ux` → general consistency | Persist the sort order (and optionally the last filters) in the existing non-sensitive `localStorage` pattern; still reset on account switch |
| U-5 | A large inventory re-stacks and re-sorts the full array on every keystroke; 50,000 items is O(n log n) per keystroke on a phone | `nuxtjs` stack guidance + `ux` → **Lazy Loading** | Debounce the search input, memoise `filterEntries`/`sortEntries`, and cap the rendered window (the existing `IntersectionObserver` already renders in steps of 60 — reuse that pattern) |
| U-6 | Item images come from a third-party CDN; the privacy copy discloses it, but nothing in the UI tells the user | `ux` → general trust | Keep `referrerpolicy="no-referrer"`; add a one-line note near the grid ("Images load from Steam") so the disclosure is visible in-product, not only in the legal page |

### 7.3 Already compliant — keep as is

`aspect-ratio: 4/3` on `.inventory-image` (no layout shift) · native `<dialog>` + `showModal()`
(focus trap, Escape, native focus restore — asserted by e2e) · 44 px touch targets ·
`aria-pressed` on chips · `aria-busy` on the section · `loading="lazy"` + `decoding="async"` on item
images · `referrerpolicy="no-referrer"` · `prefers-reduced-motion` honoured through the global
stylesheet · "No results" state with a **Clear filters** action (`ux` → **No Results**) ·
plain-language failure messages with a retry (`ux` → **Actionable Error Messages**) · Lucide SVG
icons only, no emoji.

---

## 8. Real Steam account acceptance-test checklist

`docs/INVENTORY.md` already carries a 12-step manual checklist. It is good but it is **not yet
executed**. The list below is the Phase 02 checklist: the original 12 steps plus the gaps this
audit found. **Every step needs a human with a real account; the automated suite uses a simulated
Steam.**

### 8.1 Pre-flight

- [ ] `curl -s -o /dev/null -w '%{http_code}\n' 'https://steamcommunity.com/inventory/<YOUR_STEAMID64>/730/2?l=english&count=250'` → `200` (good), `403` (private/refused), `429` (rate-limited). **If this is not `200`, the whole checklist is blocked** — record the code and stop.
- [ ] Record the SteamID64, the account's privacy setting, the approximate item count, and whether the account owns items in storage units or under trade protection.
- [ ] `cp -n .env.example backend/.env` (never overwrite an existing `.env`); set `STEAM_API_KEY`.
- [ ] `alembic upgrade head`; `uvicorn app.main:app --host 127.0.0.1 --port 8000`; `pnpm dev:mobile`.
- [ ] Confirm `backend/app/core/config.py` has **both** the detector flags and the three `steam_inventory_*` fields (Phase 02 merge gate).
- [ ] Confirm `docs/openapi.json` was regenerated and `pytest -q tests/test_openapi_contract.py` passes.

### 8.2 The original 12 steps (from `docs/INVENTORY.md`)

- [ ] 1 — Open `/`, choose **Continue with Steam**, sign in on steamcommunity.com, return to the app.
- [ ] 2 — Open **Inventory**: placeholder cards, then your items.
- [ ] 3 — Compare the total with the CS2 inventory on steamcommunity.com; the only differences may be storage-unit and trade-protected items.
- [ ] 4 — Tap every category chip; the counts add up to **All**; note any item that belongs under **Other**.
- [ ] 5 — Scroll the whole list; pictures load; no gaps, no repeated items.
- [ ] 6 — Search a name fragment, combine filters, try every sort order; results change at once; the Network tab shows **no** new request.
- [ ] 7 — Open a skin, a sticker and a medal; details match Steam; **Steam Market** opens the right item; **Inspect in game** works on a computer with CS2.
- [ ] 8 — Tap refresh; "Synced just now"; the button stays disabled for a minute.
- [ ] 9 — Throttle the network to a slow profile and reload; placeholders, then after ~6 s the "Steam is answering slowly" note.
- [ ] 10 — Set the Steam inventory to **Private**, restart the backend, reload: "Steam didn't share your inventory", with the reason and the steps.
- [ ] 11 — Set it back to **Public**, wait a minute, tap **Try again**: the items return.
- [ ] 12 — Sign out, sign in with a second account: nothing of the first account is visible at any moment.

### 8.3 Additional steps this audit found necessary

- [ ] 13 — **Type-tag ground truth.** For at least one item of each class the account owns (knife, glove, agent, sticker, case/capsule, key, music kit, charm, patch, collectible, tool, pass), record the item name and the **Steam tags** shown in its details. Compare the resulting chip with Steam's own category. This is the single biggest unknown in the feature.
- [ ] 14 — **Image URL form.** Confirm every picture loads. If any item shows "No image", record its `icon_url` and the expected `https://community.fastly.steamstatic.com/economy/image/{token}/360fx360f` form.
- [ ] 15 — **Paging.** On an account with **more than one page** of items, confirm no item is duplicated or missing across page boundaries and that the header count equals Steam's.
- [ ] 16 — **Hidden items.** Compare the header count with Steam's `total_inventory_count`. If they differ, confirm the difference is fully explained by storage units / trade protection, and that the "Steam's own count is N higher" note appears.
- [ ] 17 — **Partial retrieval.** Force a partial read (e.g. block the network mid-way, or temporarily lower `STEAM_INVENTORY_PAGE_SIZE`) and confirm: `status: "partial"`, the incomplete notice, that **complete data is not replaced by a newer incomplete answer**, and — after the U-3 fix — that the **specific** `partialReason` is shown.
- [ ] 18 — **Rate limit.** From a second browser profile, open Inventory repeatedly until Steam answers `429`. Confirm: `503 steam_rate_limited`, `Retry-After` present, the process-wide cooldown blocks *other* accounts too, and the exponential growth 2 → 30 min behaves.
- [ ] 19 — **Concurrency.** Open Inventory on two devices for the same account and on two different accounts at once. Confirm: one Steam retrieval per account (check the backend log's `pages=`/`assets=` lines), and that the two accounts never see each other's data.
- [ ] 20 — **Memory and response size.** On the largest account available, record the backend RSS before/after the load and the raw response size (`curl` the endpoint and check `Content-Length`). This is the data point for the F-2 cap decision.
- [ ] 21 — **Session revoked mid-flight.** Start a slow inventory read, then revoke the session (sign out in another browser). Confirm the response is `401` and **no** item data was delivered.
- [ ] 22 — **Restart behaviour.** Restart the backend: the in-memory cache is empty, the first load is a fresh read from Steam, and the privacy copy's "up to 24 hours" claim is not contradicted.
- [ ] 23 — **Multi-worker.** Start the backend with `--workers 2` and repeat step 18. Confirm whether two independent cooldowns increase the pressure on Steam — this is the F-3 evidence.
- [ ] 24 — **Legal gate.** Confirm the owner's legal decision on §4.C is recorded **before** the account is used from any public or shared deployment.

### 8.4 Recording the result

Each step gets: `pass` / `fail` / `blocked`, the observed value, and — for a failure — the item name
and its Steam tags, the backend log line, and the HTTP status. The result belongs in
`docs/VERIFICATION.md`, replacing the current "Acceptance test with a real account → not verified"
row.

---

## 9. Proposed Phase 02 implementation scope

Exactly the following. Nothing else.

### 9.1 Branch and integration (Phase 02, task 0)

1. `git checkout -b arena/<phase02-id>-inventory origin/main`.
2. `git cherry-pick -n a5fe643 d8670a5`.
3. Resolve the 4 conflicts additively; regenerate `docs/openapi.json` from the merged app.
4. Run the §4.2 preservation checklist as a gate.
5. Open the Phase 02 PR from that branch; keep #17 open as the source record and close it once the
   owner is satisfied.

### 9.2 Backend hardening (the only code changes proposed)

| Item | Change | File |
| --- | --- | --- |
| P2-1 | **Item cap.** Add `STEAM_INVENTORY_MAX_ITEMS` (default, e.g. 5,000). When the cap is reached, stop reading pages, set `partialReason = "item_limit"`, and report `truncated: true`. Prevents F-2. | `inventory_client.py`, `config.py`, `schemas.py` |
| P2-2 | **Cache budget.** Track the total cached item count across all accounts; evict least-recently-used entries when the budget is exceeded. Prevents the 200-account × 50,000-item worst case. | `inventory.py` |
| P2-3 | **Shared cooldown guard.** Document and enforce the single-worker rule; add a process-wide request budget per day so a busy period cannot push the server toward Steam's limit. Addresses F-3. | `inventory_client.py`, `config.py` |
| P2-4 | **Distinguish "blocked" from "private".** Replace the body-sniffing heuristic with a recorded outcome that distinguishes a private inventory from an edge block, and report them differently. Addresses F-4. | `inventory_client.py` |
| P2-5 | **Surface `partialReason`.** Return the reason in the typed contract (already computed) and render it in the UI with a remedy. Addresses F-5 / U-3. | `schemas.py`, `packages/types`, `utils/inventory.ts`, `pages/inventory/index.vue` |
| P2-6 | **Shared retry helper.** Promote `_parse_retry_after` out of `app.services.faceit.client` into a shared module. Addresses F-6. | new `backend/app/core/http.py` or similar |
| P2-7 | **Single-flight cleanup.** Key the in-flight map by `(steam_id, loop)` or use `task.add_done_callback` to remove the task, so an older task cannot pop a newer one. Addresses F-7. | `inventory.py` |
| P2-8 | **Response budget.** If the response exceeds a configured size, serve the cached/partial view with an explicit note rather than a multi-MB body. Pairs with P2-1. | `main.py` |

No new dependency. No Alembic migration. No change to the Detector, FACEIT, session or auth code.

### 9.3 Frontend changes (the only UI changes proposed)

| Item | Change | Addresses |
| --- | --- | --- |
| P2-9 | `.inventory-chips` → `flex-wrap: wrap`; remove `overflow-x: auto` and `flex: none`. Every chip label fully visible at 320–480 px. | U-1 |
| P2-10 | One `role="status" aria-atomic="true"` count region with contextual wording; demote the other live regions. | U-2 |
| P2-11 | Show `partialReason` with a remedy. | U-3 / P2-5 |
| P2-12 | Debounce the search input; memoise filter/sort; keep the existing 60-item incremental render and the `IntersectionObserver` sentinel. | U-5 |
| P2-13 | Persist the sort order (and optionally the last filters) in the existing non-sensitive `localStorage` pattern; always reset on account switch. | U-4 |
| P2-14 | A one-line "Images load from Steam" note near the grid. | U-6 |

**No palette, typography, font, icon, motion or navigation change.** The owner-approved Pro Max
design (amber/gold on navy, self-hosted Barlow Condensed, floating bottom navigation, the 73
approved screenshots) is preserved byte-for-byte.

### 9.4 Documentation changes

| Item | Change |
| --- | --- |
| P2-15 | `docs/INVENTORY.md` — add the item cap, the cache budget, the single-worker rule, the F-4/F-5 outcomes, and the 24-step acceptance checklist from §8. |
| P2-16 | `docs/PROVIDERS.md` — keep the existing sentence verbatim; add the §4.C citation and a pointer to the owner's legal decision. |
| P2-17 | `docs/VERIFICATION.md` — replace the "Steam inventory → not verified" row with the executed acceptance-test result. |
| P2-18 | `docs/SECURITY_AUDIT.md` — add a round for F-1…F-7 with the residual risk accepted and documented. |
| P2-19 | `docs/ARCHITECTURE.md` — record the cache budget, the item cap and the single-worker constraint next to the existing "a single worker is assumed" line. |
| P2-20 | `docs/UI_INTEGRATION_AUDIT.md` — record the UI UX Pro Max queries that were run, the palette that was rejected, and the accepted rules, in the same style as the existing audit. |
| P2-21 | `apps/website/app/pages/privacy.vue` — extend the inventory disclosure with the item cap, the retention rule and the "images load from Steam" note. |

### 9.5 Explicitly out of scope for Phase 02

- Merging PR #15, PR #14, PR #16, PR #19 or PR #4.
- Importing any `.agents/skills/` package into `main`.
- Any change to the Detector (Phase 02-B M0/M1/M2), the FACEIT integration, the session/CSRF model,
  the Pro Max navigation, the homepage, the match screens or the profile screen.
- Prices, market scraping, ownership claims, trading, or any "owned: true" in the curated catalog.
- A published claim that the inventory comes from a supported Steam API.
- Any public launch of the inventory feature before the owner's legal decision is recorded.

---

## 10. Owner decisions requested

1. **Legal gate (§5.2).** Accept the §4.C risk for a non-public deployment, or hold the feature
   behind a flag until a legal review is complete?
2. **Integration method (§4.3).** Option B (selective cherry-pick onto `main`, recommended) or
   Option C (fresh branch, close #17)?
3. **Item cap value (P2-1).** 5,000 items per account is the proposed default — confirm.
4. **Single-worker rule (P2-3).** Confirm the inventory feature runs on a single backend worker, or
   fund a shared limiter.
5. **Phase 02 UI scope (§9.3).** Confirm the six frontend changes; in particular U-1 (chips wrap
   instead of scroll) changes the approved layout of the category row and therefore needs explicit
   owner sign-off.
6. **PR #17 disposition.** Close it as superseded once Phase 02 is merged, or keep it open as the
   source record?

---

*Audit only. Nothing was merged, no unrelated change was implemented, and `main` was not modified.
This document lives on `arena/748d9114-cs2-companion` and awaits owner approval before Phase 02
begins.*
