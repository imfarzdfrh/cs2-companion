# AGENTS.md — CS2 Companion

Operating instructions for AI agents working in this repository: project context, hard
constraints, and the design-skill hierarchy. This file is the authoritative source for
how the bundled design skills should be used together.

## Project overview

CS2 Companion is a phone-first **Nuxt 4** mobile web app plus an independent Nuxt website,
backed by **FastAPI + SQLAlchemy + Alembic + PostgreSQL**.

- `apps/mobile` — dedicated Nuxt experience for phone browsers (dashboard, stats, match
  history/details, concept catalog, favorites, notifications, profile).
- `apps/website` — independent SSR marketing site (theme showcase, download/status, FAQ, policy).
- `backend` — Steam OpenID verification, server-side FACEIT adapters, cookie sessions/CSRF,
  persistence, snapshots, authenticated webhook intake.
- Shared: `packages/types`, `packages/api-client`, `packages/ui`, `packages/config`.

Explicit product promises (from README): **no remote match acceptance, no fabricated live
statistics, no trading, no paid randomized rewards.**

## Hard constraints (never violate)

- Preserve the **Nuxt 4** architecture and the **Barlow Condensed** typography.
- Preserve the existing **gaming identity** and current application functionality.
- Preserve **real Steam and FACEIT integrations**, authentication, session management,
  API contracts, and database schemas. Do **not** modify backend, auth, API contracts, or
  DB schemas.
- Do **not** redesign existing screens beyond an explicitly approved scope.
- Do **not** merge into `main`.
- Never **fabricate** data, statistics, or demo content. Render only what the API returns.

## Design skills

Nine skills are installed under `.agents/skills/` and pinned in `skills-lock.json` (v2).
They are discovered by name/`SKILL.md` presence; see `skills-lock.json` for sources,
commits, and integrity hashes.

### Authority hierarchy (use in this order)

1. **refero-design** — PRIMARY research and visual authority. Offline-first: the bundled
   `references/*.md` are the source of truth when the Refero MCP is unavailable (it is
   unavailable in this environment). Ground every design decision in references before
   implementation.
2. **ui-ux-pro-max** — SUPPLEMENTARY implementation and usability guidance only. Query its
   local data for stack-specific (Nuxt) layouts, palettes, and icons; never treat its output
   as the visual authority.
3. **design-system + brand + ui-styling** — ONE consistent token pipeline:
   `brand` → `design-system` (3-layer tokens) → `assets/design-tokens.json`/`.css` →
   `ui-styling`. Do not let `ui-ux-pro-max --design-system` become a competing source of truth.
4. **impeccable** — POST-implementation visual critique and QA only. Use its **written**
   guidance (craft-floor, references) to review; do not run it as a redesign pass.
5. **design / slides / banner-design** — use only when the task explicitly calls for brand
   asset generation, presentations, or banners.

### Rules

- Supplementary skills must **not** override the approved reference direction or existing
  project requirements.
- Refero owns the visual direction.

## Security rules for skill usage

- Do **not** execute unreviewed third-party scripts.
- Do **not** execute `design/scripts/logo/generate.py` or other image/asset generators.
- Do **not** read credentials or `.env` files outside the project tree.
- Do **not** download or execute Impeccable's native engine unless explicitly approved.
- Do **not** install unnecessary dependencies.
- When Impeccable critique is needed, use its written design principles manually.

## Verification before finishing

- Run frontend lint, typecheck, unit, and E2E tests where available.
- Verify at mobile viewports 320 / 360 / 390 / 430 px plus tablet/desktop.
- Check horizontal overflow, text clipping, touch-target size, loading/empty/error states,
  real-API data rendering, and `prefers-reduced-motion` support.
