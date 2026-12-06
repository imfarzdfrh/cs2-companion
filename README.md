# CS2 Companion v2

A clean, modular rewrite of the application runtime, not a certified production release.
The old implementation remains available on main until this draft is accepted.
Nuxt mobile SPA, independent Nuxt SSR website, FastAPI modular monolith, PostgreSQL,
Alembic, and same-origin browser API. Existing lockfiles, database migration baseline,
Android shell, and original artwork are intentionally retained. The skin catalog uses locally bundled in-game renders; see [asset provenance](docs/SKIN_ASSETS.md).

## Run locally

Node 24, pnpm 11.25.0, Python 3.12, Docker Compose v2.

```sh
npm install -g pnpm@11.25.0
pnpm install --frozen-lockfile
cp .env.example backend/.env
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock.txt
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

From separate root terminals: `pnpm dev:mobile` and `pnpm dev:website`.
Open http://localhost:3000. The Nuxt dev server proxies /api to the backend.
Open http://localhost:3001 for the website. API documentation: http://localhost:3000/api/docs.
Use the same hostname throughout Steam login. A LAN phone needs a matching APP_ORIGIN and a
reachable Nuxt dev host; use pnpm dev:mobile:lan and configure the backend accordingly.

## Docker

Copy .env.example to root .env; set POSTGRES_PASSWORD to a strong URL-safe password and
add provider keys as needed. Run `docker compose up -d --build --wait`.
The database and API are not directly exposed; the mobile gateway serves /api on the same origin.
The v2 database and volume are separate from v1. Do not mount a v1 production database without
a migration and backup review.

## Verify

```sh
pnpm --filter @cs2/mobile exec nuxt prepare
pnpm --filter @cs2/website exec nuxt prepare
pnpm typecheck
pnpm lint
pnpm test
pnpm build
pnpm exec playwright install chromium
pnpm exec playwright test
cd backend && pytest -q
```

## Feature status

- Explicit offline demo, browser session, Steam OpenID verification, public FACEIT association.
- Typed statistics, matches, snapshots, curated CS2 skin catalog, favorites and in-app notices.
- Provider adapters and webhook intake require credentials and actual end-to-end testing.
- Native Android demo shell only; native login, FCM, real inventory, market prices and remote
  match acceptance are deliberately unavailable.
- No claims of verified real provider connectivity, device QA, security audit or production readiness.

See [architecture and release gates](docs/ARCHITECTURE.md).

## Account data

Signed-in users can export local data as JSON or explicitly delete their account from Profile. This deletes stored companion records, not Steam/FACEIT accounts. Production retention and backup deletion procedures still require review.

## Android demo QA

See [Android build and device checklist](docs/ANDROID.md). The debug APK is intentionally demo-only.
