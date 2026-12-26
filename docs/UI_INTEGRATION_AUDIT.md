# Independent mobile UI integration audit

Date: 2026-12-26 UTC. Repository: `imfarzdfrh/cs2-companion`. Working branch: `arena/fb58415d-cs2-companion`. PR: [#21 — Integrate approved mobile badge, header and Pro Max navigation](https://github.com/imfarzdfrh/cs2-companion/pull/21).

## Executive decision

- Integrated only the three explicitly approved improvements: FACEIT badge, top header, and the Pro Max mobile bottom navigation. No homepage redesign was integrated.
- The separate homepage candidate `af3902f6199046d437f92ae66572c9de2e874efd` was inspected and rendered independently at all seven requested widths. The owner subsequently chose **keep the current homepage**; the candidate is not integrated or merged.
- The target branch started at, and the implementation is based directly on, `origin/main` `c2dd4506783dbdc9426ff78303b2a4d65dea212c`. No blind merge, force-push, branch deletion or overwrite occurred. No production backend, provider, authentication or API contract change was made.
- The original hold is historical and was superseded: the owner authorized conditional merge if final review passes and Kilo is optional. The latest target `643e5a78a356830bb7dc3266cef80cab76b4a355` was merged into PR #21 without conflicts. The integration update below records the fresh independent validation; live PR/CI status is authoritative.

## Source and target SHAs

| Role | Branch / commit | Exact SHA | Finding |
| --- | --- | --- | --- |
| Original target / base | `main` / `origin/main` | `c2dd4506783dbdc9426ff78303b2a4d65dea212c` | Original discovery target, merge of #18. |
| Latest target before final integration | `main` / `origin/main` | `643e5a78a356830bb7dc3266cef80cab76b4a355` | Merge of PR #20 (detector M2); fetched and normally merged into PR #21. |
| Owner-tested head before integration | `arena/fb58415d-cs2-companion` | `98b5c85c500b972c6686cf8f75a48a795dff93ea` | Expired-session test stabilization; PR and push Platform plus Docker had passed. |
| Integration merge | `arena/fb58415d-cs2-companion` | `a69f7b33b1ccfae806a57a45b7d7ea28fbb4fd5f` | Normal merge of latest main into PR #21; parents `98b5c85` and `643e5a7`. |
| Active implementation | `arena/fb58415d-cs2-companion` | `1ec990415a4986f900cc66755ea2aeaaa00cb66d` | First implementation commit; final independent review changes follow the integration merge. |
| Badge | `arena/6138413d-cs2-companion` commit `7423f06` | `7423f066a698c979aa0152a3166c381031573227` | Owner-approved badge simplification, palette, validation and unavailable behavior. |
| Header | `arena/6138413d-cs2-companion` commit `0f125e3` | `0f125e35c16e75e3175ad1244a60a7dd6b52d42c` | Header Steam identity removal; bell retained. |
| Navigation transfer | `arena/6138413d-cs2-companion` commit `5840396` | `584039651ebedb50ad5b00e66029f7cb32d2014a` | Scoped transfer of the owner-approved Pro Max navigation. |
| Pro Max reference | `arena/4dfc82ec-cs2-companion` / PR #15 | `defae0033a7e2570db79f3082c4518f2c6bb6b66` | Original floating navy navigation and accessible indicator/labels. |
| Pro Max base | `ui/farzad-ui-ux-pro-max` | `2b43a491b13090c071e6099b1c7c452602037ce9` | Distinct from `main`; no wholesale branch merge. |
| Unapproved homepage | `arena/0d798cab-cs2-companion` commit `af3902f` | `af3902f6199046d437f92ae66572c9de2e874efd` | Independent visual comparison only; 0 main-only / 2 source-only commits. |
| Separate design experiment | `arena/dd399a93-cs2-companion` / PR #14 | `6a45ca9fd6c7030a4eee54f702bf6b6702121b35` | Not the approved navigation; explicitly not merge-ready and not imported. |
| Prior selective branch tip | `arena/6138413d-cs2-companion` / PR #19 | `2e322fd46d9a95a5e0fe4ab6cab0d689a3d8cf24` | `7 / 7` vs main; merge-base `08256a35f06c90ff5e82dacae5846d40de5ea9e1`. Contains unapproved page/skills changes and was not merged wholesale. |
| Shared historical base | Pro Max / UI Skills vs main | `838295287397c5b738d9c878fee445a89e16ae72` | Both branches are `13 / 8` and `13 / 2` (main-only / source-only), respectively. |

## Discovery: all remote branches

At initial discovery GitHub exposed 26 branch heads, including `main`; `origin/HEAD` was a symbolic reference, not a separate branch. The active branch was absent remotely at discovery and subsequently pushed as #21’s branch. No source branch was changed.

| Branch | Tip (short SHA) | Purpose / handling |
| --- | --- | --- |
| `main` | `c2dd450` | Latest target; PR #18 device pairing/authentication. |
| `arena/072ae25d-cs2-companion` | `793fb0d` | Detector M2 ingestion / lifecycle; PR #20, unrelated. |
| `arena/0d798cab-cs2-companion` | `af3902f` | Homepage candidate; compared, not integrated. |
| `arena/2ad53114-cs2-companion` | `2ab3748` | Session/state hardening E2E; PR #8 merged. |
| `arena/379d6ebf-cs2-companion` | `2239ac6` | Release hardening, ELO and FACEIT cache; PR #7 merged. |
| `arena/3efd5813-cs2-companion` | `9b5834e` | Session lifecycle / favorites / pagination hardening; PR #11 merged. |
| `arena/4a6958fb-cs2-companion` | `d49ed72` | M0/M1 integration documentation after PR #18; PR merged from `934428c73661846d9cd1b5b5f32ba807cb458706`. |
| `arena/4dfc82ec-cs2-companion` | `defae00` | Owner-approved Pro Max navigation reference; broad experimental PR #15 not merged. |
| `arena/588c7b3a-cs2-companion` | `78bc1de` | Steam OpenID and demo removal; PR #12 merged. |
| `arena/6138413d-cs2-companion` | `2e322fd` | Badge, header, nav transfer plus unapproved pages and skills; PR #19. |
| `arena/8777c6ae-cs2-companion` | `bab2f48` | Earlier mobile redesign / FACEIT statistics; PR #5 merged. |
| `arena/8feadfb0-cs2-companion` | `485d6fe` | Session uncertainty hardening; PR #10 merged. |
| `arena/bc9acce7-cs2-companion` | `ff7ce91` | Detector POC / hardening; PR #16, unrelated. |
| `arena/c40e7f14-cs2-companion` | `a036c6d` | Real Steam name; PR #13 merged. |
| `arena/dd399a93-cs2-companion` | `6a45ca9` | Distinct UI Skills experiment; PR #14 explicitly not authorized. |
| `arena/eb91e430-cs2-companion` | `d8670a5` | Real Steam inventory; PR #17, unrelated and conflicting. |
| `arena/f1a10c38-cs2-companion` | `f14b892` | Barlow Condensed self-hosting; PR #9 merged. |
| `feat/full-platform-foundation` | `40172d4` | Initial platform; PR #1 merged. |
| `feat/mobile-tactical-redesign` | `c874b90` | Original tactical visual design; PR #6 merged. |
| `feat/remote-match-accept-poc` | `e424801` | Detector POC recovery; no standalone PR found for this head. |
| `feat/remote-match-backend-integration` | `08256a3` | Backend integration / branding shared base; not imported. |
| `feat/ui-motion-quality-pass` | `d051058` | Android motion / emulator verification; PR #2, conflicting. |
| `fix/nuxt-mobile-first-20261031` | `c12d081` | Nuxt mobile layout; PR #3 merged. |
| `rewrite/v2-foundation` | `8ef7738` | Historical modular rewrite; PR #4, conflicting. |
| `ui/farzad-app-redesign` | `08256a3` | Base of PR #19; not the active target. |
| `ui/farzad-ui-ux-pro-max` | `2b43a49` | Base of PR #15; not the active target. |

## PRs and conflicts

All 20 pre-existing PRs were inspected at discovery: 8 open, 12 merged, 0 closed-unmerged. PR #21 was subsequently opened for this audit. The open-PR statuses below were fetched from GitHub, not inferred from local history.

| PR | State / mergeability | Checks and decision |
| --- | --- | --- |
| [#20](https://github.com/imfarzdfrh/cs2-companion/pull/20) | Open draft, `MERGEABLE / CLEAN` | Detector M2; frontend/backend/docker succeeded; unrelated. |
| [#19](https://github.com/imfarzdfrh/cs2-companion/pull/19) | Open, `MERGEABLE / UNSTABLE` | Frontend/backend succeeded; external Kilo `ACTION_REQUIRED` (bot: account out of credits); body explicitly says awaiting owner visual approval / do not merge. Selective source only; PR itself untouched. |
| [#17](https://github.com/imfarzdfrh/cs2-companion/pull/17) | Open draft, `CONFLICTING / DIRTY` | Real Steam inventory; workflow checks succeeded but conflicts remain; unrelated. |
| [#16](https://github.com/imfarzdfrh/cs2-companion/pull/16) | Open draft, `MERGEABLE / CLEAN` | Detector checks (Ubuntu/Windows), frontend/backend succeeded; unrelated. |
| [#15](https://github.com/imfarzdfrh/cs2-companion/pull/15) | Open draft, `MERGEABLE / CLEAN` | Pro Max reference; frontend/backend/docker succeeded; no human review/approval recorded on GitHub. Not merged wholesale; navigation transferred selectively from the owner-approved reference. |
| [#14](https://github.com/imfarzdfrh/cs2-companion/pull/14) | Open draft, `MERGEABLE / CLEAN` | Distinct UI Skills experiment; checks succeeded, but owner’s explicit authorization is missing. Not imported. |
| [#4](https://github.com/imfarzdfrh/cs2-companion/pull/4) | Open draft, `CONFLICTING / DIRTY` | Historical rewrite; not touched. |
| [#2](https://github.com/imfarzdfrh/cs2-companion/pull/2) | Open draft, `CONFLICTING / DIRTY` | Android motion work; not touched. |
| Merged | #1, #3, #5, #6, #7, #8, #9, #10, #11, #12, #13, #18 | Historical foundation, UI, fonts, demo removal, Steam/session and M0/M1 work. No closed-unmerged PRs found. |
| [#21](https://github.com/imfarzdfrh/cs2-companion/pull/21) | Open, `MERGEABLE / UNSTABLE` at audit | New selective PR. Kilo reports `ACTION_REQUIRED` (account out of credits); first-party workflow outcomes are listed below. No merge was performed. |

GitHub’s branch endpoint reports `main.protected=false`, `protection.enabled=false`, `required_status_checks.checks=[]`, `contexts=[]`, and `enforcement_level=off`; the branch rules endpoint and repository rulesets each returned `[]`. The detailed protection and GraphQL rules endpoints return 403 `Resource not accessible by integration`, but the available branch/rule data explicitly show no mandatory Kilo context. The PR was `MERGEABLE / UNSTABLE` due Kilo’s non-blocking `ACTION_REQUIRED` credit notice, not a code failure. `git merge-tree --write-tree HEAD origin/main` succeeded before the normal merge (tree `00b025e1c316e921810715bb09aea90284ad28ca`); the scoped patch applies directly. A hypothetical merge of `af3902f` onto the implementation returned conflicts in `apps/mobile/app/assets/tactical.css` and `apps/mobile/app/components/RankDisplay.vue` (overlapping badge implementation); it was not applied. The conflicts on #17, #4 and #2 are unrelated and were not resolved or imported.

## Scope and file changes

| File | Change |
| --- | --- |
| `apps/mobile/app/components/RankDisplay.vue` | Real level normalizer and tier color; inner `LEVEL` and decorative arrow removed; number centered; level 10 and unavailable accessible names. Outer scale context retained. |
| `apps/mobile/app/utils/faceit-level.ts` | Strict real integers 1–10 only; neutral for `null`, undefined, strings, fractions, `NaN` and out-of-range values. |
| `apps/mobile/app/assets/tactical.css` | Level-dependent number, emblem, ring and scale palette; removes obsolete caption rules; preserves main tactical card structure and Barlow. |
| `apps/mobile/app/assets/typography.css` | Removes obsolete badge caption/arrow rules and narrow-screen nav override; Barlow tokens preserved. |
| `apps/mobile/app/app.vue` | Removes Steam header avatar/persona and wrapper; keeps bell and match-detail back action; adds `.nav-label` for accessible nav text. |
| `apps/mobile/app/assets/main.css` | Removes now-unused header identity/skeleton/responsive CSS; preserves dashboard and profile Steam identity styles. |
| `apps/mobile/app/assets/bottom-nav.css` | Scoped Pro Max nav: navy/white, amber, 64px floating bar, 54px links, 14px outer / 10px indicator radius, top tick, accessible label hiding at enlarged text, reduced motion. |
| `apps/mobile/nuxt.config.ts` | Loads only the new scoped nav stylesheet after existing CSS. |
| `tests/faceit-level.test.ts` | Tests all tiers and invalid/unavailable values. |
| `tests/e2e/profile-name.spec.ts` | Replaces obsolete header-presence assertions with explicit header absence while keeping real dashboard/profile name, avatar and refresh checks. |
| `tests/e2e/ui-audit.spec.ts` | Independent responsive screenshot capture plus badge/header/nav tests across nine widths; includes geometry, colors, routes, indicator, accessible labels, notification read, light-theme cascade and emulated safe-area insets. |
| `docs/UI_INTEGRATION_AUDIT.md` | This report; no generated screenshots or skill packages committed. |

The palette selected from PR #19 is `#E5E7EB` (white/off-white), `#35C76B` (green), `#EAC34C` (yellow), `#EF4444` (red), `#94A3B8` (neutral unavailable). The scale retains `LEVEL 1`, `LEVEL n / 10` and `LEVEL 10`; unavailable is `—` / `LEVEL UNAVAILABLE`. No fake FACEIT level or ELO is provided.

Excluded: homepage `af3902f` as a whole; `RecentMatchRow.vue`, `recent-matches.css`, `match-history.css`, `profile.css`, score/stats/store changes, the broad Pro Max branch, PR #14, unrelated detector/inventory/Android work, and all skills, fonts, scripts or generated artifacts from other branches. The homepage source alone contains 375 `.agents/skills/` paths out of 383 changed paths; none were imported.

## Homepage visual comparison — owner chose to keep main

- Current main/approved subset: keeps the original three separate performance cards, three recent matches, and the catalog/companion below; the FACEIT badge/header/nav are the only changed UI. At 390px, the recent-match heading and first rows are visible immediately; at 1280px the mobile app remains centered at its existing 480px width.
- Candidate `af3902f`: adds a single performance strip, conditional matches/streak metadata, a 30-day real snapshot ELO sparkline, recent W/L pills and win/loss-colored scores; adds heading/asset accents and scoped press transitions. It does not change header or bottom navigation, so its screenshots still show the old Steam header and old nav (independent of the approved changes).
- Candidate visual tradeoff: ELO and metadata push the recent-match heading below the first viewport at 390px and 1280px; at 320px the ELO panel is still visible but recent matches are below fold. The 390px full-page screenshot shows all of the candidate sections. No horizontal overflow was observed across 320/360/375/390/430/768/1280px in fixture screenshots.
- Candidate data: source only requests `/v1/snapshots?days=30` after a successful stats response; filters finite ELO and valid dates; handles empty, single-point, loading and error/retry states. `kd`, `winRate`, `hs`, ELO/level, matches/streak and W/L results come from API data; no invented numbers are added. The candidate’s ELO chart is separate from Stats. The source was inspected; fixture screenshots exercised the three-point state, not all candidate error/empty states or live APIs.
- Candidate badge differs from the approved PR #19 palette: `#f4f6f9` / `#5cc96d` / `#f5c84f` / `#f26a60`, and it simplifies outer scale copy to `1 · n / 10 · 10`. It would need reconciliation if approved. Independent finding: `tactical.css` at `af3902f` contains `::root[data-theme='light']` for dashboard win/loss score colors (likely a typo; `:root` is correct). This is an example of why the candidate was not silently merged.

**Owner decision:** keep the existing main homepage and proceed only with the approved subset. The earlier hold while Kilo was action-required was superseded; the owner authorized conditional merge if Kilo is optional and all mandatory checks pass. The candidate was not integrated. The alternative of approving the candidate separately remains unselected.

## Screenshots

All screenshots are fixture-based, with `Alice Steam`, ELO `1733`, level `7` and three known matches; they are not evidence of live provider calls. The sandbox captures are ignored by Git and are not imported into production. The [PR workflow](https://github.com/imfarzdfrh/cs2-companion/actions/workflows/ci.yml) uploads the normal `current` screenshot set as `ui-check-artifacts` when it runs.

| Set | Workspace path | Contents |
| --- | --- | --- |
| Baseline | `artifacts/ui-audit/before/` | 73 PNGs: homepage, header, FACEIT badge, mobile nav, profile, stats, match history, inventory and notifications across all widths; 390px includes full homepage, nav Stats state and badge 1/2/3/4/7/8/10/unavailable. |
| After approved subset | `artifacts/ui-audit/after/` | 73 PNGs, matching baseline coverage; 390px also includes full homepage and badge variants. |
| Unapproved homepage candidate | `artifacts/ui-audit/homepage-redesign/` | 29 PNGs: home/header/badge/nav at all seven widths, full homepage at 390px. |
| Pro Max reference nav | `artifacts/ui-audit/promax-original/` | 13 PNGs at 320/390/1280px. |
| Scoped nav transfer source | `artifacts/ui-audit/promax-transfer/` | 5 PNGs at 390px. |
| Bundle | `artifacts/ui-audit/ui-audit-screenshots.zip` | 193 PNGs from the above sets; workspace artifact, ignored by Git. |
| Final independent capture | `artifacts/ui-audit/final/` | 95 PNGs at 320/360/375/390/414/430/480/768/1280px; dark core screens plus 390px full homepage, Stats indicator, tier variants and four light screenshots. |
| Final comparison and bundle | `artifacts/ui-audit/comparison.json`, `artifacts/ui-audit/final-screenshots.zip` | Pixel comparison against the 73 owner-approved `after` captures, plus the 95 final PNGs and JSON; ignored by Git. |

Key direct comparisons (workspace-relative):

- [Approved subset: full homepage](../artifacts/ui-audit/after/390/homepage-full.png) vs [homepage candidate: full homepage](../artifacts/ui-audit/homepage-redesign/390/homepage-full.png).
- [Baseline header](../artifacts/ui-audit/before/390/header.png) vs [after header](../artifacts/ui-audit/after/390/header.png).
- [Baseline badge](../artifacts/ui-audit/before/390/faceit-badge.png) vs [after badge](../artifacts/ui-audit/after/390/faceit-badge.png), [level 10](../artifacts/ui-audit/after/390/badge-10.png), [unavailable](../artifacts/ui-audit/after/390/badge-unavailable.png).
- [Pro Max reference nav](../artifacts/ui-audit/promax-original/390/navigation.png) vs [after nav](../artifacts/ui-audit/after/390/navigation.png).

## Validation and CI

| Check | Result / qualification |
| --- | --- |
| `pnpm typecheck` | Passed for mobile and website. |
| `pnpm lint` | Passed. |
| `pnpm test` | 26/26 passed, including two new FACEIT normalization tests. |
| `pnpm build` | Mobile static generation and website Nitro build passed; existing Nuxt CSS sourcemap / Tailwind warnings only. |
| `pnpm exec playwright test --workers=1` | 83/83 passed; all existing tests retained and passing, plus 4 new audit tests. Mobile/website E2E use mocks; no live Steam/FACEIT calls. |
| `UI_AUDIT_CAPTURE=after pnpm exec playwright test tests/e2e/ui-audit.spec.ts --grep 'capture UI audit' --workers=1` | Passed; 73 after screenshots at all seven widths. Baseline and candidate capture runs also passed. |
| Backend syntax and OpenAPI | `python -m compileall -q app alembic tests` passed; `pytest -q tests/test_openapi_contract.py`: 2/2 passed. |
| Backend suite | `pytest -q`: 184 passed, 9 skipped (PostgreSQL-gated); Python 3.11 locally. The repository CI uses Python 3.12 and PostgreSQL. Docker was not available in the sandbox. |
| Baseline CI on main | [Nuxt/Docker 51602396552](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51602396552) and [Platform 51602396426](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51602396426) succeeded at `c2dd450`. |
| PR #21 CI at implementation SHA `1ec9904` | [Platform push](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51973207020), [Platform PR](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51973251065), [Docker](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51973207008) all succeeded (frontend/backend plus Docker). |
| PR #21 CI at documentation SHA `50620b7721917cdc03d396b9340bb39eaef27c2a` | [Platform PR 51974009129](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974009129) and [Platform push 51974002734](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974002734) succeeded (frontend/backend); CI reported 83/83 Playwright. [Docker 51974055987](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974055987) was manually dispatched on that exact SHA because packaging path filters exclude documentation-only pushes; it also succeeded. [CI screenshot artifact](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974009129/artifacts/17922695879) is available. |
| PR #21 CI at documentation SHA `3f766f2450e1aa52e17f913b8efba5d39649dac2` | [Platform PR 51974662592](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974662592), [Platform push 51974656567](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974656567) and [Docker 51974672014](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974672014) succeeded. [CI screenshot artifact](https://github.com/imfarzdfrh/cs2-companion/actions/runs/51974662592/artifacts/17922497982) is available. [External Kilo notice](https://github.com/imfarzdfrh/cs2-companion/pull/21#issuecomment-8097437980) reports `ACTION_REQUIRED` because the account is out of credits. [Current PR checks](https://github.com/imfarzdfrh/cs2-companion/pull/21/checks) are authoritative for later documentation-only commits. |

Sandbox note: the normal Playwright CDN Chromium download failed TLS; an npm-distributed Chromium 147 runtime was used. Missing runtime font paths initially yielded zero-width Barlow/Arial measurements; setting `LD_LIBRARY_PATH` fixed it, and font endpoints returned 200 `font/woff2`. Three simultaneous comparison servers were stopped after capture to free memory; an existing website full-page screenshot initially crashed Chromium under resource pressure but subsequently passed unchanged, including the full suite rerun. One push CI run at `f1ce80a5f50057f0e89563d86544c9a22bf63100` exposed a race in the existing expired-session test: it could mark the session expired before the dashboard’s first stats response, so the shell legitimately detached before the Stats click. The test now waits for that initial response to render and explicitly verifies the later expired Stats request; no assertion was weakened. The PR run at the same SHA succeeded. No test assertion was bypassed.

## Final independent integration review

- Latest upstream `643e5a7` (PR #20, detector M2) changed 23 backend/docs/configuration paths; no frontend overlap with PR #21. The full PR diff was reviewed against that main. The merge preview produced `00b025e1c316e921810715bb09aea90284ad28ca`; the normal merge `a69f7b3` had no conflicts or resolutions. No unrelated upstream code was reverted.
- One confirmed visual regression was reproduced and fixed: the legacy tactical `.bottom-nav a.selected > span:last-child` selector overrode the scoped Pro Max light-theme token. The label was `#945407` while icon/indicator were `#855000`. Removing that redundant selector restores the approved token for label, icon and tick; dark screenshots are unchanged. A browser assertion covers all three and a 24px top / 34px bottom emulated safe area; the bar moved from 8px to 42px bottom, page padding from 112px to 146px, and header padding from 6px to 30px.
- Added 414px and 480px to responsive browser checks (now 320/360/375/390/414/430/480/768/1280), plus final light-theme captures. The 95 final screenshots were compared to the owner-approved 73 `after` screenshots: 69/73 byte-identical, including all dark header, badge and navigation screenshots. Four match screenshots have only 9 pixels each of ≤6 RGB-level difference at a rounded border (no layout/content change); 375px homepage and matches at 320/375/1280px. Final homepage/header/badge/nav were visually inspected against the approved captures; the separate Pro Max reference nav was also visually compared.
- Local final integrated checks: frozen pnpm install; mobile/website typecheck, lint and builds; 26/26 unit; 84/84 full Playwright E2E (including 5 UI audit tests); backend Python 3.11 `272 passed, 0 skipped` with SQLite defaults plus disposable PostgreSQL for gated tests; standalone OpenAPI 2/2; backend compile and PostgreSQL Alembic upgrade/downgrade/re-upgrade. No live Steam/FACEIT calls; all browser/API fixtures remain mocked. Docker is not installed in the sandbox; the repository Docker workflow is used to validate it.
- Kilo is optional: GitHub `main.protected=false`, no branch rules or rulesets, required checks and contexts empty. [Kilo’s account-credit notice](https://github.com/imfarzdfrh/cs2-companion/pull/21#issuecomment-8097437980) is distinct from a code failure; no protection was changed and no administrative override was used. Current exact-head results are linked from [PR #21 checks](https://github.com/imfarzdfrh/cs2-companion/pull/21/checks).

## Merge / post-merge status

- Historical: PR #21 was originally held at `c2dd4506783dbdc9426ff78303b2a4d65dea212c` when Kilo was action-required. That instruction was explicitly superseded; conditional merge is now authorized when the final review passes and mandatory checks are green.
- Latest target before integration: `643e5a78a356830bb7dc3266cef80cab76b4a355`. The [PR](https://github.com/imfarzdfrh/cs2-companion/pull/21) and [main Actions](https://github.com/imfarzdfrh/cs2-companion/actions?query=branch%3Amain) provide live merge and post-merge status. The established strategy is a merge commit (PRs #20 and #18); do not squash/rebase or use an administrative override.
