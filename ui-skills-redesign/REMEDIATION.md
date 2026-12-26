# PR #14 remediation report

Scope: focused remediation of Draft PR #14 (reviewed head `de520a1363e4cd6a9bbc924b0013fac0396cde3c`).
All fixes are confined to the PR #14 branch. **Nothing was merged into `main`**; PR #13 was
tested only in an isolated temporary worktree (detached HEAD, no branch created, no push).

---

## 1. Confirmed defects (all fixed in this commit)

| # | Severity | Location | Root cause | Fix | Test evidence |
| --- | --- | --- | --- | --- | --- |
| 1 | **High** | `apps/mobile/app/pages/inventory.vue` (focus traversal) | The Tab-trap candidate filter excluded only `disabled`; hidden, `inert`, `aria-hidden`, `visibility:hidden`/`display:none` and `tabindex="-1"` elements could enter the focus order | New `modalFocusables()`: rejects `tabIndex < 0`, `disabled`, anything inside `[inert]/[hidden]/[aria-hidden="true"]`, and elements that are not rendered (`getClientRects().length` + computed `display`/`visibility`) | `tests/e2e/modal-focus.spec.ts` → "hidden, inert, disabled and unfocusable candidates are skipped" (injects one of each into the live modal and proves Tab skips them all) |
| 2 | **Medium** | `inventory.vue` (async focus) | The `nextTick` focus continuation had no generation guard: rapid close→reopen could let a stale continuation act on the wrong state; `returnFocus` could reference a detached node; focus could escape via non-Tab moves | Epoch counter (`previewEpoch`) fences stale continuations; `isConnected` guard on focus restore; a `focusin` containment backstop pulls focus back inside the open modal | "rapid open/close sequences never leak focus or the scroll lock" (incl. an Escape racing the pending initial focus), "focus moves outside the open modal is pulled back inside" |
| 3 | **Medium** | `redesign.css` (long content) | Data-driven text carriers (`.profile-card h2`, modal/showcase titles, notice/setting rows) had no `overflow-wrap`; an unbroken long name could widen the page during font-swap at 320–390px (reproduced deterministically before the fix) | `overflow-wrap: anywhere` on `.profile-card h2, .skin-showcase h2, .modal h2, .notice strong, .settings-row strong` | "very long player name wraps without horizontal overflow" (failed on the reviewed head's behavior, green after the fix) |
| 4 | **Medium** | `redesign.css` → `.brand-splash` | The redesign layer set `background: var(--bg)` over main.css's fixed dark splash backdrop; the splash labels are hardcoded light-on-dark → contrast regression in the **light** theme (introduced by `de520a1`) | Rule removed; main.css's fixed dark backdrop restored (brand splash stays dark in both themes, like the sign-in screen) | Screenshot pair `01-splash` updated; computed-color audit |
| 5 | **Medium** | `redesign.css` (motion system) | Entrance animations stacked: redesigned containers (`.stat-grid`, `.match-list`, `.panel`, `.rank-link`) animated around animated children, and main.css's legacy `.dashboard` `content-rise` choreography double-animated the same stat cards/match rows with different timings | Leaf-items-only entrances (`.panel:not(:has(.stat-card))` etc.); `.rank-link`/containers removed from the entrance list (tactical's rank choreography owns the card); main.css's live dashboard rules superseded with equal-specificity `rd-rise` re-asserts (later sheet wins) | Reduced-motion spec, computed-style probes, updated screenshot pairs |
| 6 | **Low** | `redesign.css` → `.icon-button`, `.header-back`, `.app-header .icon-button` | The layer shrank icon buttons to 42px, below both main.css's 44px and the 44px minimum of the `pbakaus/adapt` skill the design follows | 44px restored everywhere; header rule widened from child to descendant selector (see risk #4) | Computed probes; screenshot pairs (14 of 17 updated) |
| 7 | **Low** | `redesign.css` → `.chart-panel svg` | `overflow: visible` let the chart glow create scrollable overflow potential outside the panel; not required by the design | Rule removed | 320–430px matrix (both themes), capture harness (0 overflow at 360/390/412) |

## 2. Test-only findings (fixed)

| # | Severity | Location | Root cause | Fix | Evidence |
| --- | --- | --- | --- | --- | --- |
| 8 | Medium | `tests/e2e/responsive.spec.ts` | Combined PR#13+PR#14 dashboard renders **two** skeletons (stats + matches load independently) → Playwright strict-mode violation | `.first()` on skeleton locators | Integration run: "reduced motion…" green after fix |
| 9 | Low | `tests/e2e/modal-focus.spec.ts` | Asserted computed `overflow: visible` after scroll-lock cleanup, but main.css sets `body { overflow-x: hidden }` (computed becomes `hidden auto`) while the cleanup contract is the inline style being cleared | Assert `document.body.style.overflow === ''` / `'hidden'` | 6/6 modal-focus green |
| 10 | Low | `tests/e2e/responsive.spec.ts` | 5s readiness budget too tight for a 20-navigation matrix on cold/lazy-compiled routes | 15s per-navigation timeout in the matrix loops | Integration + local full runs green |

## 3. Environment artifacts (not product defects)

- `tests/e2e/auth.spec.ts` hardcodes `http://localhost:3000/` in one redirect assertion
  (test 17). Any harness running the suite on a non-default port fails there. The test
  passes on port 3000 in both the local and CI configurations.
- Under heavy parallel load (two suites + dev servers at once) several tests flaked on
  first attempt and passed on warm re-run (6 of 7 immediately). One of those flakes was
  finding #10 in disguise; the rest are cold-dev-server timing, the same class already
  documented for this repo (first test on a cold server).

## 4. Potential risks (documented, deliberately not changed)

1. **Reduced-motion depends on main.css's blanket** `*, *::before, *::after
   { animation/transition: none !important }` under `prefers-reduced-motion: reduce`.
   Verified in Chromium: every animated element in the final cascade (tactical
   `rank-orbit`/`rank-number`/`rank-fill`, navigation indicator/icon transitions,
   splash progress, skeleton shimmer, page/entrance animations, redesign `rd-*`)
   computes `animation-name: none` / `transition-property: none` under reduce.
   The redesign layer restates its own guards as defense-in-depth, and the new
   `responsive.spec.ts` reduced-motion test now pins these computed styles as a
   regression contract.
2. **`content-visibility` for long lists is intentionally omitted.** It risked
   `toBeVisible` on off-screen rows in hardening tests and is invisible in the
   screenshots; deferred as a future perf-only change.
3. **200% zoom below the app's floor.** At 200% zoom a 430px window provides ≈215
   CSS px of layout, below the documented 320px floor (`html { min-width: 320px }`),
   so the page scrolls horizontally by design. At ≥640px windows, 200% zoom reflows
   within the 320px floor and is covered by the 320px tests (WCAG 1.4.10 reflow).
4. **PR #13 interaction points.** The header notifications button styling was moved
   from a child selector (`.app-header > .icon-button`) to a descendant selector so it
   survives #13's `.header-actions` wrapper; #13 keeps `<h1>` on the dashboard
   (`<h1><PlayerName/></h1>`), so `main h1` contracts hold. If #13 restructures the
   header further, the shared selectors should be revisited.
5. **`.rank-plate { filter: saturate(1.05) }`** is a deliberate micro-polish kept from
   the experiment; `filter` creates a containing block but no positioned descendants
   depend on it.
6. **Harness note:** two Nuxt dev servers from one worktree cannot run at once (Nuxt's
   dev lock); integration testing must use a single instance or `NUXT_IGNORE_LOCK=1`.

## 5. Item-by-item closure

1. **Modal focus hardening** — done (findings #1, #2; six regression tests in
   `tests/e2e/modal-focus.spec.ts`: traversal, skip rules, Escape/restore/scroll
   cleanup, rapid open/close races, focus containment, SPA-unmount cleanup).
2. **Reduced-motion audit** — done across the final cascade (main.css + tactical.css +
   redesign.css), verified with computed styles in Chromium (risk #1) and pinned in
   `responsive.spec.ts`.
3. **redesign.css audit** — done: findings #4–#7 fixed; global effects documented
   (`touch-action: manipulation`, global `:focus-visible` outline, shared press
   transitions); no obsolete rules remain that affect rendering; the design direction
   (radius scale, shadow rings, single accent, emil-style motion) is preserved.
4. **PR #13 compatibility** — done: inspected the latest head (`arena/c40e7f14-cs2-companion`,
   +2,023 lines incl. header identity, profile sync, `profile-name.spec.ts`); clean
   merge (`ort`, zero conflicts) in an isolated detached worktree; combined checks:
   typecheck ✅, lint ✅, unit 24/24 ✅, full E2E 90/90 ✅ (89/90 in the first full run +
   strict-mode fix #8 verified green). Neither PR merged into `main`.
5. **Responsive verification** — done: 320/360/390/412/430px × dark **and** light
   (new `responsive.spec.ts` covers the previously missing light-theme sweep),
   reduced-motion pass, long-content, loading/error states (skeleton + error panels
   via the capture harness and gated-route tests), landscape orientation,
   keyboard-height viewport, and the 200% zoom position documented (risk #3).
6. **Re-verification on final code** — `pnpm typecheck` ✅ · `pnpm lint` ✅ ·
   `pnpm test` 20/20 ✅ · complete E2E **73/73** ✅ (62 contract tests + 11 new) ·
   screenshot harness: no console errors, runtime errors or overflow at 360×800,
   390×844, 412×915 ✅. Accessibility names, Barlow Condensed weights
   (700/700/800/800/800/600), API contracts and honest data states are preserved —
   the unchanged contract tests (`typography.spec`, `auth.spec`, `hardening.spec`,
   `companion.spec`) prove it.

## 6. Deliverables

- **Final HEAD:** the commit containing this file on `arena/dd399a93-cs2-companion`
  (exact SHA reported in the PR comment above it).
- **CI:** on reviewed head `de520a1`: frontend `pass` (3m16s, incl. `pnpm build` and
  the full Playwright suite), backend `pass`, docker-compose `pass`. The post-remediation
  head re-runs the same `Platform checks` workflow; status is reported in the PR.
- **Comparison screenshots:** `ui-skills-redesign/screenshots/` — 17 before/after pairs
  at 390×844; 14 of the 17 after-shots were re-captured and updated by this remediation
  (icon targets, splash backdrop, motion de-duplication, chart clipping). Full sets at
  360×800 and 412×915 were re-verified (no console errors, no overflow) but stay
  uncommitted to keep the diff lean.
- **PR #13 integration:** temporary detached worktree at `/tmp/pr13-integration`
  (removed after verification; nothing pushed from it).

## 7. Status

All required checks for this remediation are verified and green. Per the review
instruction, **the PR is not declared merge-ready unilaterally and will not be merged
without explicit authorization.**
