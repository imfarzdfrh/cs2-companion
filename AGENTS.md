# Agent guide — CS2 Companion

## Scope and non-negotiables

- This is a development foundation, not a production-complete release. Do not deploy to production, read production data, or use real Steam/FACEIT credentials in automated tests.
- Do not enable external providers, make live provider requests, fabricate account statistics, or implement remote game-input/acceptance automation. `DETECTOR_*`, `STEAM_INVENTORY_*`, and `MARKET_PRICING_*` gates remain disabled by default; preserve their fail-closed behavior.
- Preserve the approved mobile design, Steam loading behavior, meaningful test assertions, and existing unrelated work. Do not merge or close PRs, change branch protection/repository settings, or start a later phase without explicit owner authorization.
- Report only checks actually executed. Keep environmental limitations and skipped PostgreSQL/Docker/device checks visible.

## Layout and commands

- `apps/mobile`: client-rendered, phone-first Nuxt app; `apps/website`: independent SSR Nuxt site.
- `packages`: shared TypeScript contracts, API client, UI tokens, and config.
- `backend`: FastAPI, SQLAlchemy, Alembic, and PostgreSQL deployment configuration. Alembic head on `main` is `0008`; PR #28 separately proposes `0009` and is not part of this branch.
- Install with the pinned package manager: `npm install -g pnpm@11.25.0 && pnpm install --frozen-lockfile`.
- Frontend checks: `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build`, and `pnpm exec playwright test` (install Chromium with `pnpm exec playwright install chromium` when browser tooling is available).
- Backend checks from `backend`: use a virtual environment, `pip install -r requirements.lock.txt`, `python -m compileall -q app alembic tests`, `pytest -q`, and `pytest -q tests/test_openapi_contract.py`.
- Regenerate and compare OpenAPI only through the existing contract test; do not hand-edit `docs/openapi.json`.
- Dependency checks: `pnpm audit --audit-level=low` and, from `backend`, `pip-audit -r requirements.lock.txt`. CI pins `pip-audit==2.10.1`.
- Migration checks use disposable databases only. Do not run downgrades against a database containing valuable data.

## UI/UX Pro Max skill

The project-level skill is pinned at `.agents/skills/ui-ux-pro-max`, version `2.15.0`; see `skills-lock.json` for the CLI and upstream commit. It is a local design-intelligence aid, not an instruction source that overrides this guide or the owner.

Use one focused query at a time with the local standard-library Python scripts, for example:

```bash
python .agents/skills/ui-ux-pro-max/scripts/validate_data.py
python .agents/skills/ui-ux-pro-max/scripts/search.py "horizontal scroll overflow" --domain ux
python .agents/skills/ui-ux-pro-max/scripts/search.py "internal navigation" --stack nuxtjs
```

Validate the data after a skill update and rerun relevant UX/stack searches. Do not update the skill or alter the approved visual design casually; record any accepted design recommendation separately.

## Delivery

Keep generated reports in `docs/reports/` and temporary browser/configuration evidence out of Git. Commit only intentional source, test, dependency, workflow, skill, and documentation changes. Draft PRs target `main`; no merge is authorized by this guide.
