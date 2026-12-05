# Provider integration (V2)

Official references checked 2026-12-05:
- https://docs.faceit.com/api/data/
- https://docs.faceit.com/docs/webhooks/
- https://docs.faceit.com/getting-started/authentication/api-keys/

Configure FACEIT_API_KEY, optional STEAM_API_KEY, and FACEIT_WEBHOOK_SECRET only in backend
environment variables. Never embed keys in browser assets or native builds. Use a valid public
HTTPS APP_ORIGIN for Steam browser login and a registered callback for webhooks.

The public FACEIT association is based on the verified Steam identity. A mismatching CS2
game player ID returned by the provider is rejected. This is not FACEIT OAuth consent.
History and match details have different team member structures; both are normalized.
History has a provider-defined recent time window when no explicit from/to is supplied.
Map names may be absent in history; the app must leave those unknown rather than invent values.
Match detail uses a single unambiguous map from round stats when needed.

Public-data requests use a bounded, process-local 30-second cache for analytics. Account
association and webhook participant resolution bypass the cache. Production distributed limits
and cross-worker caching require further operational design. Provider error and missing-data
states must remain explicit.

## Live verification checklist

1. Configure a separate development environment with approved credentials.
2. Open the mobile web app and complete a real Steam OpenID login.
3. Associate FACEIT and compare ELO, level, history, and individual match statistics with the provider.
4. Configure a FACEIT webhook with custom X-Faceit-Secret authentication and
   the public /api/v2/webhooks/faceit endpoint. Verify event delivery for a test match.
5. Verify worker snapshots and notification read state, account export and deletion with a disposable test account.
6. Confirm no secrets are present in client assets, browser logs, or ingress callback logs.

Automated tests use synthetic provider-shaped fixtures. They do not prove live provider access.
No remote acceptance, native queue control, FACEIT OAuth or device push is implemented.
