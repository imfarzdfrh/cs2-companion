# CS2 Companion — Design Skills Integration Audit

**Repository:** `imfarzdfrh/cs2-companion`
**Audit branch:** `arena/0d798cab-cs2-companion` (from `main` @ `c2dd450`)
**Target branch reviewed:** `arena/6138413d-cs2-companion` (commit `2e322fd` — "chore: add UI UX design agent skills")
**Date:** 2026-12-24
**Method:** Read-only review. No application code modified. No third-party skill script was executed.

---

## 1. Executive Summary

Nine design skills are installed on the target branch under `.agents/skills/`, pinned in `skills-lock.json` (version 2). They span research (Refero), QA (Impeccable), an umbrella dispatcher (Design), and several focused sub-skills (design-system, ui-styling, ui-ux-pro-max, brand, slides, banner-design).

The bundle is **low-risk for the project's stated constraints**:
- No `eval`/`exec`/`pickle`/`shell=True`/`rm -rf`/`sudo` in any script.
- `subprocess` usage is confined and validated (`shadcn_add.py`, `sync-brand-to-tokens.cjs`).
- The only meaningful trust boundary is **Impeccable's native engine binary**, which downloads from GitHub and is verified against a pinned SHA-256 before execution.
- **Refero MCP is not available in this Arena environment.** Its bundled offline craft references (10 markdown files) are fully usable without network.
- **No `AGENTS.md` exists** on the target branch, `origin/main`, or the current branch — the workflow hierarchy is therefore defined only by the skills' own SKILL.md instructions, which contain several conflicting authority claims (Section 8).

**Recommendation:** Adopt the workflow in Section 9, add an `AGENTS.md` that codifies Refero as the single visual authority, and gate the Impeccable binary behind explicit approval before first use.

---

## 2. Skills Detected (9) — Exact Paths

All paths are relative to the repository root and match the target branch tree (verified via `git ls-tree FETCH_HEAD`). File counts include references, scripts, data, and tests.

| # | Skill | SKILL.md path | Files | Source (per `skills-lock.json`) | Role |
|---|-------|---------------|------:|----------------------------------|------|
| 1 | **refero-design** | `.agents/skills/refero-design/SKILL.md` | 12 | `referodesign/refero_skill` @ `89174b8` | Primary research + visual methodology (offline-first) |
| 2 | **impeccable** | `.agents/skills/impeccable/SKILL.md` | 68 | `pbakaus/impeccable` @ `a6ee310` | Visual critique / QA (native engine) |
| 3 | **design** | `.agents/skills/design/SKILL.md` | 43 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | Umbrella dispatcher → brand/design-system/ui-styling + logo/CIP/icon/slides/banner/social generators |
| 4 | **design-system** | `.agents/skills/design-system/SKILL.md` | 34 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | 3-layer tokens, slide generator |
| 5 | **ui-styling** | `.agents/skills/ui-styling/SKILL.md` | 98 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | shadcn/ui + Tailwind implementation |
| 6 | **ui-ux-pro-max** | `.agents/skills/ui-ux-pro-max/SKILL.md` | 93 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | Searchable local design data (styles/palettes/UX/stacks) |
| 7 | **brand** | `.agents/skills/brand/SKILL.md` | 19 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | Brand guidelines ↔ token sync |
| 8 | **slides** | `.agents/skills/slides/SKILL.md` | 6 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | Chart.js presentations |
| 9 | **banner-design** | `.agents/skills/banner-design/SKILL.md` | 2 | `nextlevelbuilder/ui-ux-pro-max-skill` @ `813772f` | Banner sizes/styles reference (no scripts) |

Lockfile: `skills-lock.json` at repo root (version 2, all 9 entries present with `computedHash`).

---

## 3. Skill Discovery & Availability

- **Installed location:** All nine skills live at `.agents/skills/<name>/SKILL.md` on the target branch. The Impeccable `SKILL.md` itself references `.agents/skills/impeccable/scripts/...` as the launcher path, confirming `.agents/skills/` is the intended discovery root.
- **`AGENTS.md`:** **Absent** on the current branch, `origin/main`, and the target branch. There is no top-level orchestration file; skills are discovered individually by the agent harness.
- **Lockfile path mismatch (discovery-integrity note):** `skills-lock.json` records each skill's *source-repo* path. For 8 of 9 skills that path does **not** match the installed location:
  - `refero-design` → lock says `skills/refero-design/SKILL.md` (installed at `.agents/skills/refero-design/SKILL.md`).
  - 7 `nextlevelbuilder` skills → lock says `.claude/skills/<name>/SKILL.md` (installed at `.agents/skills/<name>/SKILL.md`).
  - Only `impeccable` already records `.agents/skills/impeccable/SKILL.md`.
  - **Impact:** Any tooling that resolves a skill by the lock's `skillPath` will fail to find 8/9 skills. Discovery must be by name/content (`SKILL.md` presence), not by the lock's `skillPath`.
- **Arena harness discovery:** The target branch places skills at `.agents/skills/`, which is consistent with Impeccable's own expectations; whether the active Arena agent runtime ingests that path should be confirmed at integration time (see Open Items).

---

## 4. Refero MCP Availability & Offline Fallback

- **Refero MCP in Arena: NOT AVAILABLE.** `list_connector_tools` for service `refero` returned `{"status":"unsupported"}`. No `refero*` MCP env vars or config files exist in the environment.
- **Offline operation is by design.** `refero-design/SKILL.md` (line 3) explicitly states the skill is used "even when live Refero MCP tools are not configured," so the project can run Refero methodology without the MCP server.
- **Bundled offline references (all pure markdown, no scripts, no network):** `.agents/skills/refero-design/references/`
  - `anti-ai-slop.md`, `color.md`, `copywriting.md`, `craft-details.md`, `example-workflow.md`, `icons.md`, `mcp-tools.md`, `motion.md`, `typography.md`, `visual-workflow.md`
- **When MCP becomes available:** `references/mcp-tools.md` documents the tool surface (`refero_search_styles`/`get_style`, `refero_search_screens`/`get_screen`/`get_similar_screens`/`get_screen_image`, `refero_search_flows`/`get_flow`) and the setup command `claude mcp add --transport http refero https://api.refero.design/mcp`. This requires network + a Refero account and is **not** needed for the current offline workflow.

**Conclusion (Task 6):** Refero's bundled craft references are complete and usable fully offline. No live MCP dependency exists for the audit's recommended workflow.

---

## 5. Bundled Scripts, Dependencies, Network & Security (per skill)

### 5.1 refero-design — references only
- **Scripts:** none. Pure markdown guidance.
- **Network:** none.
- **Deps:** none.
- **Risk:** none.

### 5.2 impeccable — native engine (highest trust boundary)
- **Launcher:** `scripts/impeccable` (executable shell) + `scripts/impeccable.cmd` (Windows). Resolves the engine binary via `$IMPECCABLE_BIN`, then `bin/<os>-<arch>/impeccable`, `~/.impeccable/bin/impeccable`, a version-pinned cache, or `PATH`.
- **Binary download:** From `https://github.com/pbakaus/impeccable/releases/download` (base overridable via `$IMPECCABLE_DOWNLOAD_BASE`). Version `0.1.55`. **Every download is verified against `scripts/engine-checksums.txt` (SHA-256, 5 platform digests); download is refused if hashing is unavailable or the digest mismatches.** Refusal message instructs manual install or `$IMPECCABLE_BIN`.
- **Browser bridge:** `scripts/live-browser.js` (13,962 lines, unobfuscated; only `String.fromCharCode` base64 chunking present, no `eval`/`Function`). Injected via `http://localhost:<port>/live.js`; auth token via `window.__IMPECCABLE_TOKEN__`; CSP patch allows `http://localhost:8400`. Localhost-only, token-gated.
- **Subagents:** `agents/*.toml` (asset_producer, documenter, finish_reviewer, manual_edit_applier, motion_reviewer) + `agents/openai.yaml`.
- **Network:** localhost only (live browser) + GitHub release fetch (engine). No third-party telemetry observed.
- **Deps:** `curl`/`wget` (download), the engine binary (native execution).
- **Commands:** `context`, `init`, `new-work`, `refine`, `document`, `shot`, `font-fetch`, `pin`, `hooks`, `doctor`, etc. (24 commands). `context` must run once per session with cwd at the project.

### 5.3 design — Python asset generators
- **Scripts:** `scripts/logo/{generate,search,core}.py`, `scripts/cip/{generate,render-html,search,core}.py`, `scripts/icon/generate.py`, plus `references/` and `data/`.
- **Providers (logo):** Gemini (default), Atlas Cloud, MuAPI, MartLLM/UberLLM, WorldRouter. **API keys read from env only** (`GEMINI_API_KEY`, `ATLAS_API_KEY`, `MUAPI_API_KEY`, `UBERLLM_API_KEY`, `WORLDROUTER_API_KEY`); never logged.
- **SSRF guard:** `logo/generate.py` `_validate_public_https_url` enforces https-only, no credentials, blocks `localhost`/`.local`/`.internal` and non-global IPs; `_SafeRedirectHandler` limits redirects; `_download_image` requires `image/*` content-type.
- **Env scope flag:** `load_env()` reads `.env` from the skill dir **and** `~/.claude/skills/.env` **and** `~/.claude/.env` — broader than the project tree (see Section 6, MEDIUM).
- **Network:** `api.atlascloud.ai`, `api.muapi.ai`, `api.martllm.com`, `inference-api.worldrouter.ai` (base URLs env-overridable), `generativelanguage.googleapis.com`. Only hit when generating brand assets.
- **Deps:** `google-genai` (pip, lazy import w/ install message), `pillow` (pip, used by CIP image editing).

### 5.4 design-system — tokens + slides
- **Scripts:** `generate-tokens.cjs`, `validate-tokens.cjs`, `embed-tokens.cjs` (Node); `fetch-background.py`, `generate-slide.py`, `html-token-validator.py`, `search-slides.py`, `slide_search_core.py`, `slide-token-validator.py` (Python stdlib).
- **Network:** `fetch-background.py` embeds ~20 static `images.pexels.com` URLs + `pexels.com/search/` links (data, not dynamic). Slide templates load **Google Fonts** + **Chart.js CDN** (`cdn.jsdelivr.net/npm/chart.js@4.4.1`) **in the browser at render time**. No script initiates outbound calls beyond the static Pexels list when run.
- **Deps:** Node 18+ (cjs), `pytest` (tests). Browser internet for fonts/charts.

### 5.5 ui-styling — shadcn/ui + Tailwind
- **Scripts:** `shadcn_add.py` (stdlib + `subprocess`), `tailwind_config_gen.py` (stdlib), `requirements.txt` (stdlib-only), `tests/` (pytest).
- **subprocess hardening:** `shadcn_add.py` uses list-form `subprocess.run`; version pinned via `_SAFE_VERSION` regex; name validated against `_UNSAFE_NAME` metacharacter blocklist; `npx` resolved via `shutil.which`; pinned shadcn fallback `2.3.0`.
- **Network:** `npx` → shadcn registry (needs internet). 
- **Deps:** Node 18+ per project; `pytest` for tests.

### 5.6 ui-ux-pro-max — searchable local data
- **Scripts:** `search.py`, `core.py`, `design_system.py`, `validate_data.py`, `reasoning_contract.py` — **all Python stdlib** (`csv`, `re`, `argparse`, `pathlib`, `urllib`, `ipaddress`). `importlib.util` appears only in `tests/` (loading sibling modules by path — benign).
- **Network:** none at runtime. `validate_data.py` references `STACK_OFFICIAL_HOSTS` as static data for validation.
- **Deps:** none (stdlib). Fully offline.
- **Note:** `--design-system` writes a `MASTER.md` + `tokens.json`/`tokens.css` under `design-system/<slug>/` — a competing token source (Section 8, conflict #4).

### 5.7 brand — brand ↔ token sync
- **Scripts:** `extract-colors.cjs`, `inject-brand-context.cjs`, `sync-brand-to-tokens.cjs`, `validate-asset.cjs` (Node stdlib: `fs`, `path`, `child_process`). `sync-brand-to-tokens.cjs` uses `execFileSync('node', [...])` with **fixed args** (no user input in the command). Tests via `pytest`.
- **Writes:** `docs/brand-guidelines.md` → `assets/design-tokens.json` / `.css` (project-relative).
- **Deps:** Node 18+; `pytest` for tests.

### 5.8 slides — presentations
- **Scripts:** references only (reuses design's slide generator). Templates load **Google Fonts + Chart.js CDN** at render time.
- **Network:** browser-side CDN at runtime.
- **Deps:** browser internet for fonts/charts.

### 5.9 banner-design — references only
- **Scripts:** none. `references/banner-sizes-and-styles.md` only (22 styles).

---

## 6. Security Findings

| Sev | Finding | Location | Notes / Mitigation |
|-----|---------|----------|--------------------|
| **HIGH** | Execution of a downloaded native binary | `impeccable/scripts/impeccable` + `engine-checksums.txt` | Binary fetched from GitHub releases and run. **Mitigated:** SHA-256 verified against a pinned digest (v0.1.55, 5 platforms); download refused if unverifiable. Still the single largest trust boundary — gate first-run behind explicit approval. |
| **MED** | Credential scope extends outside project | `design/scripts/logo/generate.py` `load_env()` | Reads `~/.claude/skills/.env` and `~/.claude/.env` in addition to the skill dir. Broader than the repo tree. Ensure those files hold only the intended keys; never commit them. |
| **LOW** | External image URL downloads | `design/.../logo/generate.py`, `design-system/.../fetch-background.py` | SSRF-guarded (https-only, blocks localhost/.local/.internal/non-global IPs, `image/*` enforced) for logo; Pexels URLs are static data. |
| **LOW** | Browser-side CDN/font fetches | `slides`, `design-system` templates | Google Fonts + Chart.js CDN at render time. Requires runtime internet; no script-side risk. |
| **LOW** | Localhost token exposure | `impeccable/scripts/live-browser.js` | Token via `window.__IMPECCABLE_TOKEN__`, localhost-only, token-gated, unobfuscated. Acceptable for a local preview bridge. |
| **INFO** | `subprocess` usage | `ui-styling/shadcn_add.py`, `brand/sync-brand-to-tokens.cjs` | Confined, input-validated (regex + metachar blocklist; fixed-arg `execFileSync`). Benign. |
| **INFO** | No dangerous primitives | all scripts | No `eval`/`exec`/`pickle`/`shell=True`/`rm -rf`/`sudo`. API keys env-only, never logged. File writes project-relative. Dynamic `importlib` only in test harness. |

**Overall:** No critical or actively-exploitable vulnerability for the intended offline frontend workflow. The only component that executes foreign native code is Impeccable's engine, and it is checksum-gated.

---

## 7. Missing Dependencies (for the recommended workflow)

| Dependency | Needed by | Status in sandbox | Required? |
|------------|-----------|-------------------|-----------|
| `google-genai` (pip) | design logo/cip/icon generators | **Not installed** | Only if generating brand assets (logos, CIP, icons). Not needed for UI/token work. |
| `pillow` (pip) | design cip image editing | **Not installed** | Same as above. |
| `pytest` (pip) | bundled test suites (ui-styling, brand, design-system, ui-ux-pro-max) | **Not installed** | Only to run skill self-tests. |
| Node.js ≥ 18 | shadcn/ui (ui-styling), cjs token scripts (design-system, brand) | **Present (v22.22.3)** | Yes for token/styling work. |
| `npx` + internet | shadcn registry (`shadcn_add.py`) | available w/ network | Yes for shadcn component adds. |
| Impeccable engine binary | impeccable `context`/`shot`/etc. | auto-downloaded (curl/wget) + SHA-256 verified | Yes for QA; needs network on first run. |
| Browser internet | Chart.js CDN + Google Fonts (slides, design-system) | runtime | Only for slide rendering. |
| Refero MCP | live Refero research | **Unavailable (unsupported)** | Optional; offline references suffice. |

---

## 8. Instruction Conflicts Between Skills

The nine SKILL.md files contain overlapping and sometimes contradictory authority claims. These must be resolved before the skills are used together on CS2 Companion.

1. **Refero vs. generic design skills (explicit).** `refero-design/SKILL.md` lines 43–45: *"Do not use generic frontend/product design skills as a parallel design authority when this skill is available. Refero is the design methodology; generic design skills tend to pull work back toward generic AI design."* Yet `design`, `ui-styling`, `ui-ux-pro-max`, and `impeccable` all present themselves as design authorities. **Resolution:** Refero is the single visual authority; the others are implementation/QA aids only.

2. **Umbrella dispatcher vs. Refero subordination.** `design/SKILL.md` routes work to its bundled siblings `brand`, `design-system`, `ui-styling` (and uses `ui-ux-pro-max`/`brand`/`design-system` for banners/social). Under the project's "Refero owns visual direction" rule, these siblings must take direction *from* Refero research, not originate it.

3. **Impeccable can override a locked reference.** `impeccable/SKILL.md` requires running `context` once per session and reading `PRODUCT.md`/`DESIGN.md`; `reference/craft-floor.md` states *"a pinned brief or committed visual world overrides anything here except a ban."* Impeccable's **bans** (no kicker/eyebrow labels, no one-sided borders, no gradient text, no system display faces, light/dark by physical scene not category) could conflict with the existing CS2 Companion UI (which is dark, gaming-styled, possibly using eyebrow/kicker labels). Per constraints, existing screens are **not** to be redesigned yet — so Impeccable should run as a *forward-looking QA gate*, not a retroactive rewriter, until the user approves redesigns.

4. **Competing token systems.** `ui-ux-pro-max` `--design-system` generates its own `MASTER.md` + `tokens.json`/`tokens.css`; `design-system` defines a 3-layer token architecture; `brand` syncs `docs/brand-guidelines.md` → `assets/design-tokens.json/css`. Three paths can produce divergent tokens. **Resolution:** single pipeline — `brand` → `design-system` (3-layer) → `assets/design-tokens.json/css` → `ui-styling`. Do **not** let `ui-ux-pro-max --design-system` become the source of truth unless building a brand-new system, and then reconcile it into `design-system`.

5. **Typography conflict with the Barlow Condensed constraint.** The repo **must preserve Barlow Condensed** (self-hosted OFL font in `packages/ui/`). `impeccable` craft-floor bans *"system display faces … as an own-world display voice"* and requires a self-hosted matching face — Barlow Condensed satisfies this. But `ui-ux-pro-max`/`design` may suggest alternate pairings. **Resolution:** Barlow Condensed is fixed; supplementary skills must not propose replacing it.

6. **"No cards" rule vs. existing UI.** `refero-design/references/anti-ai-slop.md` discourages card-grid page structures. CS2 Companion's current Nuxt UI is card-based. Because screens are not to be redesigned yet, this is a **future** consideration; flag it for when redesign is approved.

7. **Light/dark by scene vs. gaming dark identity.** `impeccable` bans *"light or dark picked by category instead of the physical use scene."* CS2 Companion's identity is dark/gaming. **Resolution:** keep dark; do not let Impeccable's ban force a light treatment.

---

## 9. Recommended Workflow for Future Design Tasks

Adhering to the project constraints (Nuxt 4, Barlow Condensed, gaming identity, no backend/API/schema changes, no existing-screen redesign yet, Refero owns visual direction):

1. **Start in `refero-design` (primary).** Research-first: pick and lock a primary reference, keep a decision ledger, apply the bundled craft references offline (`references/*.md`). MCP is unavailable, so use the offline references exclusively.
2. **Use `ui-ux-pro-max` as supplementary only.** Query `scripts/search.py` for stack-specific (Nuxt) UX guidance, palettes, and icon choices. **Do not** treat its output as visual authority and **do not** run `--design-system` MASTER.md generation as the source of truth unless explicitly building a new design system.
3. **Implement with `design-system` + `brand` + `ui-styling`.** Single token pipeline: `brand` (guidelines) → `design-system` (3-layer tokens → `assets/design-tokens.json/css`) → `ui-styling` (shadcn/Tailwind). Keep Barlow Condensed and the dark gaming theme intact.
4. **QA gate with `impeccable` (after implementation).** Run `impeccable context` once per session, then apply `reference/craft-floor.md` as a quality bar. Its output must **not** override a locked Refero reference direction; reconcile any conflict by deferring to the approved reference. Treat its bans as forward-looking standards, not retroactive edits to existing screens.
5. **`design`, `slides`, `banner-design` only when the task calls for it** (brand asset generation, presentations, marketing banners). These need `google-genai`/`pillow` if generating images — install only on demand and keep keys in env.
6. **Dependency gate.** For pure frontend/token work, the environment already has Node 18+. Impeccable's engine auto-downloads and is SHA-256 verified. `google-genai`/`pillow`/`pytest` are optional (asset generation / skill self-tests).
7. **Approval gate (per audit mandate).** No third-party skill script may be executed without explicit user approval. Present the exact command and its network/permission implications first.

---

## 10. Open Items / Recommendations

1. **Add `AGENTS.md`** at repo root codifying: Refero = primary visual authority; Impeccable = QA only; ui-ux-pro-max/design-system/brand/ui-styling = implementation; design = dispatcher; never redesign existing screens without approval; preserve Barlow Condensed + dark gaming identity.
2. **Fix `skills-lock.json` `skillPath` mismatch** — 8/9 entries record `.claude/skills/...` or `skills/...` while installed at `.agents/skills/...`. Update to the real discovery path so lock-driven tooling resolves correctly.
3. **Gate the Impeccable engine** behind explicit first-run approval (checksum-verified, but still native execution from a network download).
4. **Confirm Arena harness discovery** of `.agents/skills/*/SKILL.md` on this branch before relying on the skills in-agent.
5. **Keep credential files out of git** — `design` reads `~/.claude/**/.env`; ensure those are git-ignored and contain only intended API keys.

---

*Audit complete. No application code was modified and no third-party skill script was executed. Ready for user review and approval before any implementation.*
