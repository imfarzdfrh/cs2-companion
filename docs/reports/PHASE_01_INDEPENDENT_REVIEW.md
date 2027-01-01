# Phase 01 — Independent final review

Date: **2027-01-01 (UTC)**  
Repository: `imfarzdfrh/cs2-companion`  
Branch: `arena/5027ab0b-cs2-companion`  
Base/main reviewed: `83b5e1dd0bfca20b5b1f025470c1b287ae0406e0`  
Starting PR #30 head reviewed: `4780bc7281031b940b0c1873b2eb480430a45122`

This is the pre-merge independent evidence report. The final PR head, exact-head CI run URLs, merge commit, resulting main SHA, and post-merge CI evidence are recorded in the final delivery response; this file deliberately does not claim that those later events have already happened.

## 1. Scope and identity verification

- Fetched and verified `origin/main` at `83b5e1dd0bfca20b5b1f025470c1b287ae0406e0`; the PR merge base was the same commit, so main had not advanced during the initial review.
- Verified PR #30 was a draft, `MERGEABLE`, `CLEAN`, targeting `main`, with starting head `4780bc7281031b940b0c1873b2eb480430a45122`.
- Reviewed the complete changed-file inventory. The PR contains the Phase 01 dependency/CI/test remediation, agent guide, documentation, skill pin, and UI/UX Pro Max installation; no application source under `apps/`, `packages/`, or backend source/migrations was changed.
- The starting exact-head Platform run `53169517389` and packaging run `53169517543` were successful. Their URLs are recorded below as starting-head evidence, not as evidence for the remediated final head.
- No other PR was merged or closed, no historical branch was deleted, no repository setting was changed, no production data/deployment was accessed, and no external provider was enabled.

## 2. Independent findings and confirmed fixes

| Severity | Finding | Disposition |
| --- | --- | --- |
| **Medium — test integrity** | The inventory remediation waited only for `:active` to end. A CSS transform transition can still be settling after that state ends; the original filter also checked only height, so a narrow control could escape the intended 44px requirement. | The test now waits for no pressed control **and** no residual scale transform, while allowing translation transforms. It enforces 44px in both dimensions, preserves raw diagnostics, and tolerates only 0.01px of browser rounding. Overflow, column-count, and card-height assertions remain intact. No timeout was inflated and no test was skipped. |
| **Medium — redistribution/license** | The installed skill had no upstream license notice. | Added the exact upstream root `LICENSE` (MIT, copyright 2024 Next Level Builder) and recorded its SPDX/source plus the pinned npm SHA-512 and `gitHead` in `skills-lock.json`. |
| **Low — evidence accuracy** | The earlier implementation report described candidate-only subsequent commits and omitted the license from its file count. | Marked that report as historical implementation-candidate evidence and linked this independent report; updated the skill file count and assertion note. |

### Race investigation detail

An intermediate 20-repeat run after strengthening the width check produced one failure with a resting measurement of `43.999969px` (`active: false`). This demonstrated that waiting only for `:active` was insufficient. The final condition-based wait addresses the residual scale transition rather than adding a sleep. The final run passed **20/20** targeted repeats and **119/119** full Playwright tests. A separate diagnostic found no actual controls below 44px in either dimension at 320, 360, 390, 430, or 1280px in the tested inventory state.

## 3. Dependency remediation review

Reviewed every manifest/workspace/lockfile change and the resolved dependency tree. The new overrides are:

- `eslint-plugin-import-x` **4.20.5**, compatible with minimatch 11.
- `minimatch` vulnerable-range override to **11.0.25**; the lockfile also retains a compatible **11.0.31** instance where required.
- `@isaacs/nonrecursive-glob-match` override floor **1.1.11**, resolved to **1.1.14**.
- `glob` **15.0.14**, `js-yaml` **4.3.3**, `node-forge` **1.5.0**, `postcss-selector-parser` **7.1.8**, and `tar` **8.2.2**.

Existing Nuxt/Vite/TypeScript-related overrides were reviewed and left intact. Frozen installation, ESLint, typechecking, unit tests, mobile static generation, website SSR build, and both dependency audits pass. No audit-ignore/suppression configuration was found in the tracked files. `pnpm audit --json` reported **903 total dependency instances and zero vulnerabilities**.

## 4. UI/UX Pro Max installation audit

Expected and verified upstream identity: `v2.15.0`, commit `a38d04c3d5c298c851dbe5e6ee1965ee3de42cb5`.

- The npm `ui-ux-pro-max-cli@2.15.0` tarball matches registry integrity `sha512-D0J/C40xrzzi5si6ZLtRGbEE5v3QjL7d4wJNnasmP3yfDSrGiuqVCdwQiqCNnIkbqOuVoA/uonR2o1WKXh3urw==` and `gitHead` `a38d04c3d5c298c851dbe5e6ee1965ee3de42cb5`.
- Every installed `data/` and `scripts/` file matches the pinned npm package's `assets/` byte-for-byte. The local universal `SKILL.md` exactly matches the CLI-rendered universal template (SHA-256 `5905a2b470ca86077daf03f3c13361b949a702ae9f98399515abc55882cb9aa3`); the different upstream `.claude` variant is not evidence of tampering.
- The added `LICENSE` is byte-identical to the pinned upstream root license (SHA-256 `738f69dfa83db5c347c678fb9d90e560877059f0de93a327c39001bff92dc014`).
- No tracked credentials, private keys, generated bytecode, temporary files, or unrelated artifacts were found. Runtime Python scripts use the standard library and local data; they do not make live provider requests. Test-only upstream maintenance code was reviewed separately.
- `python3 .agents/skills/ui-ux-pro-max/scripts/validate_data.py`: **OK**, 12 domain files and 22 stack files. Focused UX and Nuxt searches each returned the expected local guidance.
- `AGENTS.md` is compatible with the repository's no-design-redesign, no-live-provider, and evidence-only rules; the skill remains discoverable at `.agents/skills/ui-ux-pro-max` and is pinned by `skills-lock.json`.

### Skill test-layout note (non-blocking)

The installed test directory contains two upstream repository-maintenance modules that cannot import in a standalone skill installation: `test_catalog_refresh.py` and `test_relevance_evaluator.py`. A full standalone discovery run reported two import errors because they require upstream-only scripts (`refresh-google-fonts.py`, `refresh-icon-catalog.py`, and `evaluate-relevance.py`). This is not a runtime skill failure and was not hidden or converted into a pass. The eight applicable installed modules passed **130/130** tests, and the complete upstream source checkout passed **153/153** tests. If maintainers want standalone installed tests to be self-contained, upstream should ship those maintenance scripts or explicitly mark those modules as repository-only.

### Upstream license metadata note (non-blocking)

At the pinned commit, the upstream root `LICENSE` and npm metadata say MIT, while the upstream `cli/README.md` retains stale `CC-BY-NC-4.0` text. The committed notice uses the explicit root MIT license. Upstream should reconcile that CLI README; this does not change the provenance or integrity of the files reviewed here.

## 5. Regression and security review

- No backend source, migration, provider gate, approved UI component, or application design file changed relative to the base.
- The 119-test browser suite covers Steam startup/login/loading, session restoration and logout, FACEIT empty/link states, dashboard/recent matches, statistics, inventory/account isolation, themes, phone layouts, and provider error states. The backend suite covers API contracts, authentication/CSRF, account ownership, migrations, and fail-closed provider gates.
- Compose defaults keep `DETECTOR_*`, `STEAM_INVENTORY_*`, and `MARKET_PRICING_*` disabled; backend/website/mobile ports remain bound to `127.0.0.1`. Workflow permissions are `contents: read`; PostgreSQL credentials are CI-only test values, not exposed secrets.
- OpenAPI contract tests pass, Alembic has one head (`0008`), and no migration was added or modified. No live Steam/FACEIT request, production data access, or remote game-input automation was performed.

## 6. Executed verification matrix

All results below were executed independently in this review unless explicitly labeled as starting-head CI.

| Check | Exact command | Result |
| --- | --- | --- |
| Frozen frontend install | `pnpm install --frozen-lockfile` | Pass; lockfile unchanged |
| Frontend types | `pnpm typecheck` | Pass for mobile and website |
| Frontend lint | `pnpm lint` | Pass for mobile and website |
| Node unit tests | `pnpm test` | **40 passed, 0 failed** |
| Production builds | `pnpm build` | Pass for mobile static generation and website SSR |
| Frontend audit | `pnpm audit --audit-level=low` | **No known vulnerabilities found** |
| Inventory regression repeats | `LD_LIBRARY_PATH=/tmp/al2023/lib pnpm exec playwright test --config=playwright.local.config.ts tests/e2e/inventory.spec.ts --grep 'the grid fits every width' --repeat-each=20 --workers=1` | **20 passed** |
| Full browser suite | `LD_LIBRARY_PATH=/tmp/al2023/lib pnpm exec playwright test --config=playwright.local.config.ts --workers=1` | **119 passed** |
| Backend compilation | `cd backend && .venv/bin/python -m compileall -q app alembic tests` | Pass |
| Full backend suite | `cd backend && .venv/bin/pytest -q -rs` | **547 passed, 23 skipped, 1 warning** |
| OpenAPI contracts | `cd backend && .venv/bin/pytest -q tests/test_openapi_contract.py` | **2 passed** |
| Backend audit | `cd backend && .venv/bin/pip-audit -r requirements.lock.txt` | **No known vulnerabilities found** |
| Disposable SQLite migrations | `DATABASE_URL=sqlite:////tmp/cs2-alembic-review-final.db .venv/bin/alembic upgrade head && .venv/bin/alembic downgrade base && .venv/bin/alembic upgrade head` | Pass; final head `0008 (head)` |
| Skill data validation | `python3 .agents/skills/ui-ux-pro-max/scripts/validate_data.py` | Pass; 12 domains/22 stacks |
| Git whitespace/integrity | `git diff --check` | Pass |

The browser commands used a temporary, uncommitted Pixel 7 config and npm-distributed Chromium 158.0.1 with its bundled local libraries because the normal Playwright CDN download was blocked by the sandbox network. The temporary config is not part of the delivered diff; the committed Playwright config is unchanged and is exercised by CI.

The 23 backend skips were individually inspected. They are all gated by missing `SEEDED_PG_DATABASE_URL` or `PG_TEST_DATABASE_URL`: detector events migration (1), detector ingestion PostgreSQL (6), devices migration (1), devices PostgreSQL (2), ELO recording (4), inventory limiter migration (1), market limiter PostgreSQL (5), market migration (1), profile name (1), and seeded migration (1). They are not missing test implementations. The starting-head CI backend job supplied both URLs and a PostgreSQL 17 service and passed; final-head CI remains a merge gate.

Docker, `psql`, and PostgreSQL server executables are unavailable locally. Therefore no local Compose build/startup or PostgreSQL migration round trip is claimed. The starting-head packaging run `53169517543` passed its Docker Compose build/smoke steps; final-head CI must also pass before merge.

## 7. Starting-head CI evidence

These runs verify the starting head `4780bc7281031b940b0c1873b2eb480430a45122`, **not** the remediated final head:

- Platform frontend: [run 53169517389 / job 164648219826](https://github.com/imfarzdfrh/cs2-companion/actions/runs/53169517389/job/164648219826) — passed.
- Platform backend/PostgreSQL: [run 53169517389 / job 164648220168](https://github.com/imfarzdfrh/cs2-companion/actions/runs/53169517389/job/164648220168) — passed.
- Docker Compose packaging: [run 53169517543 / job 164648220382](https://github.com/imfarzdfrh/cs2-companion/actions/runs/53169517543/job/164648220382) — passed.

The final remediated head must have successful frontend, backend/PostgreSQL, and Docker Compose checks before PR #30 is merged. Final-head URLs and post-merge verification are provided in the delivery response.

## 8. Remaining non-blocking risks and Phase 02 prerequisites

1. Re-run both audits after any future dependency change; point-in-time clean audits are not a guarantee against all vulnerabilities.
2. Reconcile the upstream CLI README license text and make the skill's repository-maintenance tests self-contained or explicitly repository-only.
3. Before any release, perform owner-supervised live Steam/FACEIT validation with authorized test accounts, secure production secrets and HTTPS, backup/restore testing, and operational monitoring.
4. Perform native Android/iOS, WebView authentication, push, emulator/physical-device, and signing validation; none was performed in this review.
5. Complete the repository's documented distributed rate-limiting/cache, multi-worker locking, cleanup, account deletion/export, and observability work before production release.

No Phase 02 work was started. Merge authorization remains conditional on the final exact-head CI and the merge checks in the delivery response.
