# V2 architecture and release gates

## Decision record

Keep a modular monolith rather than premature microservices. Browser frontend uses a same-origin
gateway and never receives provider keys. Mobile and website remain independently deployable.
Keep Nuxt/TypeScript and Python/FastAPI to avoid an unnecessary framework migration. API v2 is
intentionally incompatible with v1. Demo uses a local adapter and never fabricates live data.
Retain existing database schema baseline and original assets; use a separate v2 database.
Native Android shell is retained as a demo target; secure native authentication is future work.

## Boundaries

- app/api: routes, typed request/response contracts, HTTP authentication.
- app/services: Steam and FACEIT provider boundary, error normalization, missing data stays null.
- app/models: database entities and transaction scope.
- app/workers: periodic snapshots and cleanup; one active PostgreSQL worker via advisory lock.
- packages/types: shared frontend DTOs. Contract parity needs ongoing verification.
- packages/api-client: transport, deadlines, CSRF, structured errors.
- apps/mobile: session state machine, request lifecycle composable, feature pages, shared UI tokens.
- apps/website: SSR marketing and preliminary policies.

## Security / operations

Production configuration rejects non-HTTPS origins, SQLite and missing FACEIT API credentials.
Cookies are HttpOnly and SameSite=Lax, Secure for HTTPS. CSRF is enforced on authenticated writes;
login state is browser-bound and consumed once. The API gateway limits request body size and
per-IP traffic. Provider webhooks require a configured shared header secret and resolve
participants via the provider. Rate limits are local to the gateway, not distributed.

Production requires a trusted TLS ingress, HSTS, calibrated proxy/real-IP handling, distributed
rate limiting when scaling, CSP review, secret rotation, monitoring, retention and restore tests.
Do not expose backend or database ports publicly. Authentication callback access logging is disabled at the bundled gateway and backend container; ensure any external ingress also redacts callback query strings. Configure the public APP_ORIGIN and website
mobile URL. Use database backups and reviewed migrations; never run destructive downgrade on live data.

## Release gate (not yet satisfied)

- All V2 CI jobs green, reviewed dependency and secret scans, lockfile audit.
- Real Steam sign-in, session expiration, account association, provider error and webhook tests.
- Cross-browser QA including older Android WebView and iOS Safari, accessibility audit, device QA.
- Native authentication design and verified secure handoff, push and signing before native release.
- Account export/deletion are implemented; validate backup retention, concurrent deletion and final operator policies.
- Validate API contract shapes with provider fixtures, test PostgreSQL concurrency and worker races.
- Validate performance, caching, load, telemetry, backups, and disaster recovery.
- Verify API version compatibility before any future migration from v1.

This rewrite is a development foundation. No green test result is asserted until its CI run is inspected.
