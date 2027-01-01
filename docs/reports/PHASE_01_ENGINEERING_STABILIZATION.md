# Phase 01 — Engineering stabilization and remediation

Date: **2027-01-01 (UTC)**
Repository: `imfarzdfrh/cs2-companion`
Branch: `arena/5027ab0b-cs2-companion`
Base: `main` **`83b5e1dd0bfca20b5b1f025470c1b287ae0406e0`**

## Status

**READY FOR INDEPENDENT REVIEW** (historical implementation-candidate status)

> This report records the earlier implementation candidate. Independent findings, remediation, final-head CI, and merge evidence are in [PHASE_01_INDEPENDENT_REVIEW.md](PHASE_01_INDEPENDENT_REVIEW.md). Later review commits are not part of the `acf73f0` validation claim.

The implementation commit `acf73f0789e15892472bb9666bf1d5bff5aaf98d` passed all three first-party checks on draft PR #30: frontend, backend with PostgreSQL, and Docker Compose. Local PostgreSQL and Docker executables were unavailable, so those results come from GitHub Actions rather than local execution. This is not a production-readiness or merge claim; owner review and the Phase 02 prerequisites below remain.

## 1. Scope and revision identity

Phase 01 was implemented on the active Arena branch from the recorded base. No existing PR was merged, closed, edited, or administratively overridden, and no repository setting or branch protection was changed. No production deployment, production data access, live Steam/FACEIT request, fabricated provider data, or remote game-input automation was performed.

| Identity | Value |
| --- | --- |
| Base/main commit | `83b5e1dd0bfca20b5b1f025470c1b287ae0406e0` |
| Validated implementation commit | `acf73f0789e15892472bb9666bf1d5bff5aaf98d` |
| Draft PR | [#30](https://github.com/imfarzdfrh/cs2-companion/pull/30), targeting `main` |
| Current branch | `arena/5027ab0b-cs2-companion` |
| Local runtime | Node `v22.22.3`, pnpm `11.25.0`, Python `3.11.2` |
| CI runtime declared by workflows | Node `24`, Python `3.12` |
| UI skill upstream | `v2.15.0`, commit `a38d04c3d5c298c851dbe5e6ee1965ee3de42cb5` |
| Current Alembic head on this branch | `0008` |
| PR #28 proposed migration | `0009_account_switching.py`; not present on this branch |

The validated implementation SHA is `acf73f0789e15892472bb9666bf1d5bff5aaf98d`. Later independent-review commits are recorded separately; the starting PR head and final-head evidence are in the independent review report. Historical SHAs below identify the exact code and CI evidence reviewed; they are not represented as the implementation head.

## 2. Findings and fixes

### 2.1 Dependency and supply-chain findings

The original frontend audit recorded **24 advisory records**: 6 low, 11 moderate, 7 high, and 0 critical. The affected locked examples included minimatch 10.2.6/11.0.19, postcss-selector-parser 7.1.6, node-forge 1.4.5, js-yaml 4.3.2, glob 14.0.9, and tar 8.1.10. The backend lockfile audit with pip-audit found no known vulnerabilities.

A first automatic `pnpm audit --fix override` attempt generated 14 broad overrides. Compatibility testing rejected that result: forcing minimatch 11 while retaining `eslint-plugin-import-x` 4.17.1 caused ESLint to fail because `makeRe` is no longer exported. That generated state was restored; it is not part of the delivered fix.

The delivered remediation uses targeted selectors in `pnpm-workspace.yaml` and the lockfile:

| Package | Remediation |
| --- | --- |
| `eslint-plugin-import-x` | 4.17.1 → **4.20.5**, within the existing 4.x line; supports minimatch 11 |
| `minimatch` | vulnerable ranges → **11.0.25** (a separate compatible 11.0.31 instance remains where required) |
| `@isaacs/nonrecursive-glob-match` | vulnerable range floor **1.1.11**; lock resolves **1.1.14** |
| `glob` | affected range → **15.0.14** |
| `js-yaml` | **4.3.3** |
| `node-forge` | affected range → **1.5.0** |
| `postcss-selector-parser` | **7.1.8** |
| `tar` | **8.2.2**, including the additional low-severity advisory found during remediation |

No direct application dependency was major-version upgraded and `package.json` was not changed. Two **transitive** patches cross major lines (`minimatch` 11 and `glob` 15) because the affected ranges lacked a compatible patched release; the compatible import-x update and full frontend verification were required. `pnpm install --frozen-lockfile` succeeds. The final `pnpm audit --audit-level=low` reports **No known vulnerabilities found**, with 903 total locked dependency instances and zero advisories at execution time.

### 2.2 CI failure investigation

| Evidence | Exact result | Assessment |
| --- | --- | --- |
| Main Platform checks run [`52803703734`](https://github.com/imfarzdfrh/cs2-companion/actions/runs/52803703734), head `83b5e1d…` | frontend job `163447454475` failed; backend job `163447454681` passed | Not a backend failure |
| Same frontend job | `tests/e2e/inventory.spec.ts:435`; expected `small: 0`, received `small: 1` at line 458; **118 passed, 1 failed** | Grid measurement was sensitive to a transient pressed-state transform |
| Main packaging run [`52803695583`](https://github.com/imfarzdfrh/cs2-companion/actions/runs/52803695583), same head | `docker-compose` passed | Historical packaging evidence only; not a current-head result |
| PR #29 Platform checks run [`52802660842`](https://github.com/imfarzdfrh/cs2-companion/actions/runs/52802660842), head `860447a02394e850bac4add389c53ffce57824b8` | frontend and backend passed; external Kilo review was `action_required` for insufficient credits | PR #29 is merged; no action taken here |
| Earlier PR #29 push run [`52685857209`](https://github.com/imfarzdfrh/cs2-companion/actions/runs/52685857209), head `860447a02394e850bac4add389c53ffce57824b8` | failed before the later successful PR run | Historical, superseded for that head |

For the grid failure, `apps/mobile/app/assets/main.css` applies `transform: scale(0.98)` to `button:active` and `.button:active`; a 44px control therefore measures **43.12px** while pressed. The old test measured immediately after clicking Filters and had no element diagnostics. The exact CI element could not be recovered from the annotation, so this is a code-supported explanation, not a claim that the old run captured the element. The test now waits until no inventory control is `:active`, then retains the same overflow, column, height, and minimum-target assertions. Undersized targets are reported as an array with tag, class, text, dimensions, and active state instead of only a count. No timeout was increased and no assertion was removed. Independent review subsequently tightened the target check to both dimensions and waits for residual scale transitions; see the independent review report.

The updated test passed **20/20 targeted repeats** and **119/119** tests in the full configured suite. This is evidence of stabilization, not proof that every possible CI timing condition is eliminated.

### PR #29 regression preservation

- `tests/e2e/auth.spec.ts:869` (**Steam button shows loading state and blocks duplicate clicks while allowing first navigation**) passed in the 119-test run, including the `aria-busy`, connecting spinner, and duplicate-click behavior.
- The approved navigation, light-theme, safe-area, typography, and UI-audit tests passed in the same run. No file under `apps/` or `packages/` changed relative to the Phase 01 base, so the approved visual implementation was not altered.

### 2.3 Newer PR failures

- **PR #24**, frontend job `161882103793`, run `52340441064`: `tests/e2e/companion.spec.ts:58` waited 30 seconds for exact link text `Get the app` (**116 passed, 1 failed**). At PR head `cae2773c44ff0405c5da2e17992de5b12b72b66f`, the hero CTA is `Download App`; the PR did not update the old exact-text test. The test contract and intentional CTA change need an owner/PR-author decision. This Phase 01 branch does not edit PR #24.
- **PR #28**, frontend job `163054007269`, run `52686873461`: `tests/e2e/inventory.spec.ts:370`, assertion line 410, expected no localStorage keys other than `cs2-theme`, but received `cs2:session-change` (**117 passed, 1 failed**). PR #28 adds a timestamp-only invalidation signal in `apps/mobile/app/utils/sessionChange.ts`; it contains no account token or profile data. The old test's blanket storage assertion conflicts with that deliberate cross-tab signal. The PR also proposes migration `0009`; neither its test contract nor migration was changed here.
- **PR #19** and merged PR #29 both have an external Kilo `action_required` check because the review account has insufficient credits. Their first-party backend/frontend checks passed; this is not a code-test failure and no credit or account setting was changed.

## 3. Open PR inventory

Divergence is **`PR ahead / main ahead`** against current `main` (`83b5e1d…`), calculated from the fetched full history. “Mergeable” is GitHub's state against the PR's **actual base branch**, not a statement that it is ready to merge into `main`.

| PR | Head SHA | Actual base | Main divergence | State and checks at audit | Phase 01 disposition |
| --- | --- | --- | --- | --- | --- |
| #2 | `d051058dc74536c4665660283d3293a88344d917` | `main` | 14/117 | draft, CONFLICTING; backend/frontend pass | Android/offline/motion work; conflicts with current main; owner review required |
| #4 | `8ef7738cfab27ea78d2d1ad9b12c7950ca9c753e` | `main` | 12/116 | draft, CONFLICTING; backend/frontend/compose/demo pass | Large rewrite with demo/art/workflow changes; outside this stabilization scope |
| #14 | `6a45ca9fd6c7030a4eee54f702bf6b6702121b35` | `main` | 2/49 | draft, CONFLICTING; backend/frontend/docker pass | Experimental redesign; conflicts and competes with other design directions |
| #15 | `defae0033a7e2570db79f3082c4518f2c6bb6b66` | `ui/farzad-ui-ux-pro-max` | 8/49 vs main; 6/0 vs its base | draft, MERGEABLE vs base; backend/frontend/docker pass | Experimental design-system/API work; not directly main-ready; owner must select design direction |
| #16 | `9667373b28655d44656f16882b3b8a13b5342234` | `main` | 17/43 | draft, MERGEABLE; backend/frontend and Ubuntu/Windows detector checks pass | Detection/capture POC with explicit no-real-game-validation caveats; outside Phase 01 stabilization scope and requiring separate authorization; no remote input automation was implemented |
| #19 | `2e322fd46d9a95a5e0fe4ab6cab0d689a3d8cf24` | `ui/farzad-app-redesign` | 7/43 vs main; 7/0 vs its base | non-draft, MERGEABLE vs base; backend/frontend pass; Kilo insufficient credits | FACEIT badge simplification awaiting owner visual approval; not directly main-ready |
| #24 | `cae2773c44ff0405c5da2e17992de5b12b72b66f` | `main` | 1/10 | draft, MERGEABLE/UNSTABLE; frontend fails, backend/docker pass | CTA/test contract mismatch described above |
| #26 | `2da5956a70d3093dc8b51b04ca67a06324586117` | `main` | 1/4 | draft, MERGEABLE; backend/frontend/docker pass | Market UI; #27 contains this exact head |
| #27 | `bc7761e9a11973014e0d9503d369878b9a8937d5` | `main` | 2/4 | draft, MERGEABLE; backend/frontend/docker pass | Gated CS2Cap preview/artwork; includes #26 plus backend/provider changes |
| #28 | `65d46fe126c8b53c1e628ae0848f8366b1d8e2d2` | `main` | 1/4 | draft, MERGEABLE/UNSTABLE; frontend fails, backend/docker pass | Verified Steam account switching and migration `0009`; storage assertion conflict described above |

Merge bases with `main` were also verified: #2 `962a2270b4905641596aaaa0363638327c062f1f`; #4 `28a84adc37b9fc360983240bbe7dece320459473`; #14/#15 `838295287397c5b738d9c878fee445a89e16ae72`; #16/#19 `08256a35f06c90ff5e82dacae5846d40de5ea9e1`; #24 `070fdbeeca5bd1a4f502fcb8e6ef36c4171fd376`; #26/#27/#28 `a7229e992803d9e7f19e5544b5d43544d86c3422`.

### #26/#27 dependency

PR #27's history contains PR #26's exact head `2da5956a70d3093dc8b51b04ca67a06324586117`; #27 then adds `bc7761e9a11973014e0d9503d369878b9a8937d5`. Thus #27 is a superset containing the market UI and the gated CS2Cap preview/artwork work. Treating #26 and #27 as independent ready-to-merge changes risks duplicate or conflicting integration of the same market UI. Review #27 as the superset and make any integration decision as a deliberate dependency chain. No PR was changed.

## 4. Security, secrets, migrations, and CI safeguards

- `pnpm audit --audit-level=low`: **pass, no known vulnerabilities** on the final dependency candidate.
- `pip-audit -r backend/requirements.lock.txt` with pip-audit **2.10.1**: **pass, no known vulnerabilities**.
- A tracked-file scan found **0** private-key blocks, GitHub token patterns, AWS key patterns, or tracked env/key files. Seven broad assigned-secret regex hits were manually reviewed as test-only literals in backend tests, not credentials.
- Compose inspects show backend/website/mobile ports bound to `127.0.0.1`; provider keys remain server-side environment configuration. The backend Dockerfile runs `alembic upgrade head` before Uvicorn.
- Alembic has a single head `0008`. A disposable SQLite `upgrade head → downgrade base → upgrade head` round trip passed locally. PostgreSQL-specific tests were skipped locally for lack of URLs; exact-head CI supplied those URLs, ran the backend job, and passed its PostgreSQL service/tests and Alembic round-trip step.
- `.github/workflows/ci.yml` now audits npm dependencies and runs pinned `pip-audit==2.10.1` in the backend job.
- `.github/workflows/packaging.yml` now runs for pull requests as well as pushes and includes `pnpm-workspace.yaml` in its path filters, preventing dependency-only changes from bypassing Compose checks.
- Branch protection/settings APIs returned 403 or no rulesets; `main` reported `protected: false`. No settings were changed. This is an audit limitation, not an authorization to alter protection.

## 5. Exact verification matrix

Local results below were executed in this sandbox; exact-head GitHub Actions results are separately identified in the CI subsection.

| Check | Exact result |
| --- | --- |
| `pnpm install --frozen-lockfile` | **Pass**; all 7 workspace projects, already up to date |
| `pnpm typecheck` | **Pass** for mobile and website |
| `pnpm lint` | **Pass** for mobile and website |
| `pnpm test` (`node --test tests/*.test.ts`) | **40 passed, 0 failed** |
| `pnpm build` | **Pass**: mobile static generation and website SSR build |
| `pnpm audit --audit-level=low` | **Pass; no known vulnerabilities** |
| Full Playwright with temporary local Chromium config | **119 passed (6.9m)** |
| Inventory grid test, `--repeat-each=20` | **20 passed (2.4m)** |
| Backend `python -m compileall -q app alembic tests` | **Pass** |
| Backend `pytest -q -rs tests/test_openapi_contract.py` | **2 passed** |
| Backend `pytest -q -rs` | **547 passed, 23 skipped, 1 warning in 74.87s** |
| Generated OpenAPI vs `docs/openapi.json` | **Exact match**, asserted by the OpenAPI contract test |
| Alembic disposable SQLite round trip | **Pass**, current `0008 (head)` |
| `pip-audit -r backend/requirements.lock.txt` | **Pass; no known vulnerabilities** |
| Skill data validation | **OK**: 12 domain files, 22 stack files, `ui-reasoning.csv` |
| Workflow YAML parse | **Pass** for `ci.yml` and `packaging.yml` using the locally installed YAML parser |

The 23 backend skips are the tests requiring `SEEDED_PG_DATABASE_URL` or `PG_TEST_DATABASE_URL`; they were not hidden or converted into passes. The single warning is Starlette TestClient's httpx deprecation warning. Frontend builds emit existing source-map/deprecation/plugin-timing warnings but complete successfully.

### Exact-head CI evidence

Draft PR #30's pull-request runs on implementation commit `acf73f0789e15892472bb9666bf1d5bff5aaf98d` completed successfully:

| Workflow / job | Run and job SHAs | Exact result |
| --- | --- | --- |
| Platform checks / frontend | run `53168181897`, job `164643933970` | **Pass**; annotation reports **119 passed (3.1m)**; frozen install, npm audit, typecheck/lint/unit/build, Chromium install, and Playwright steps all passed |
| Platform checks / backend | run `53168181897`, job `164643933632` | **Pass**; PostgreSQL service, pip audit, compilation/OpenAPI, backend tests, and `alembic upgrade head && alembic downgrade base && alembic upgrade head` steps all passed |
| Nuxt and Docker packaging / docker-compose | run `53168181841`, job `164643933431` | **Pass**; `docker compose up -d --build --wait` and backend/mobile/website HTTP response checks passed |

The corresponding push runs `53168158945` (Platform checks) and `53168158332` (packaging) also completed successfully on the same implementation commit. GitHub log-blob downloads returned `EOF` in this sandbox, so raw CI logs could not be saved; the results above come from check annotations and job/step APIs, not inferred log claims. Subsequent commits contain only this report's updates and do not change source or tests.

Standard Playwright browser installation could not complete locally because Debian package indexes were unreachable and the Playwright CDN download failed with `ECONNRESET`. E2E therefore used a temporary, uncommitted Pixel 7 config and Chromium `158.0.8127.0` from `@sparticuz/chromium`, with the required local library path. `playwright.local.config.ts` and `.arena/` evidence are not committed. The portable committed Playwright config remains unchanged; the successful CI frontend job used its normal browser installation.

Docker, `psql`, and PostgreSQL server executables are absent locally. No local Compose build/startup, PostgreSQL migration round trip, Android Gradle build, emulator, physical device, iOS/Xcode build, or release signing was performed. Historical CI links in older documents are not represented as current-head evidence.

## 6. UI/UX Pro Max installation and evidence

- Installed project-level skill: `.agents/skills/ui-ux-pro-max` — **68 upstream runtime files plus the MIT `LICENSE` notice added during independent review** (69 tracked files; generated Python bytecode caches are excluded).
- CLI pinned and invoked as `ui-ux-pro-max-cli@2.15.0`; universal offline installation succeeded.
- Upstream reference clone: `v2.15.0` at **`a38d04c3d5c298c851dbe5e6ee1965ee3de42cb5`**.
- `skills-lock.json` records the CLI, tag, commit, path, and validation metadata. `AGENTS.md` documents focused local queries and the prohibition on treating skill output as overriding instructions.
- `python .agents/skills/ui-ux-pro-max/scripts/validate_data.py`: **OK**, validating 12 domain files, 22 stack files, and `ui-reasoning.csv`.
- UX search `horizontal scroll overflow --domain ux`: 3 results; first is the high-severity **Horizontal Scroll** guideline.
- Nuxt search `internal navigation --stack nuxtjs`: 3 results; first is **Use NuxtLink for internal navigation**.
- The Codex init variant skipped because the shared `SKILL.md` already existed; no duplicate Codex-specific skill was installed. No approved visual design was changed.

## 7. Documentation and changed files

Documentation synchronized: `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/ANDROID.md`, `docs/VERIFICATION.md`, `docs/SECURITY_AUDIT.md`, and `docs/MOBILE_WEB_RELEASE_CHECKLIST_FA.md`. The API document now lists the gated device/alert routes and the real `0008` head; older verification/security rounds are explicitly archived rather than presented as current results.

Intentional source/config/test changes:

- `.github/workflows/ci.yml`
- `.github/workflows/packaging.yml`
- `pnpm-workspace.yaml`
- `pnpm-lock.yaml`
- `tests/e2e/inventory.spec.ts`
- `AGENTS.md`
- `skills-lock.json`
- `.agents/skills/ui-ux-pro-max/` (68 upstream runtime files plus `LICENSE`; generated bytecode caches excluded)
- `README.md` and the seven documentation files listed above
- `docs/reports/PHASE_01_ENGINEERING_STABILIZATION.md` (this report)

No backend source, migration, provider gate, approved UI component, or existing PR branch was modified. Temporary `.arena/`, other untracked `.agents/` entries, and `playwright.local.config.ts` are excluded from the commit.

## 8. Risks and Phase 02 prerequisites

1. **Exact-head CI:** **pass** for implementation commit `acf73f0789e15892472bb9666bf1d5bff5aaf98d` in runs `53168181897` and `53168181841` (with successful push runs `53168158945` and `53168158332`). CI supplied the PostgreSQL test URLs; the backend job and its PostgreSQL Alembic round-trip step passed rather than treating local skips as passes. Subsequent commits are report-only; final PR #30 checks remain the delivery evidence.
2. **Independent owner review:** review the dependency overrides and the E2E timing change; do not merge into `main` under this phase's authorization.
3. **Open PR decisions:** resolve conflicts in #2/#4/#14; choose design direction for #14/#15/#19/#24; handle #24's CTA test and #28's storage assertion/migration `0009`; treat #26 and #27 as one dependency chain; obtain explicit authorization before any #16 remote-input/detector work or the rewrite/demo surface in #4.
4. **Release validation:** owner-supervised live Steam/FACEIT testing with real accounts, physical Android/iOS and native authentication/push testing, secure production secrets, HTTPS/proxy query-log redaction, backup/restore testing, and operational monitoring remain outstanding.
5. **Architectural release work:** distributed rate limiting/cache, multi-worker locking, cleanup jobs, account deletion/export, and production observability remain release work, not Phase 01 changes.

No Phase 02 or later development was started. These are prerequisites and review boundaries, not implemented features.

## 9. Readiness verdict

**READY FOR INDEPENDENT REVIEW**

The implementation commit passed exact-head frontend, backend/PostgreSQL, Alembic, and Docker Compose CI. Local limitations are explicitly retained: PostgreSQL and Docker were not available locally, and Android/device/live-provider validation was not performed. Draft PR #30 is ready for owner/independent review; it has **not** been merged and is not a production-readiness claim.
