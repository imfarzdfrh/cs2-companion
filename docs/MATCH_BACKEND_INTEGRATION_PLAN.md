# Match Detector → Backend Integration — Phase 02-B Architecture Plan

- **Status:** M0 (backend-independent foundations) and M1 (device pairing
  and authentication) are **merged into `main`** via PR #18 (approved
  HEAD `934428c73661846d9cd1b5b5f32ba807cb458706`, merge commit
  `c2dd4506783dbdc9426ff78303b2a4d65dea212c`). `DETECTOR_DEVICES_ENABLED`
  remains **disabled by default**; Alembic head was `0004` at that merge.
  Option A for D-1–D-10 was approved for this scope. Later milestones
  remain provisional. **Remaining detector-side M0 blockers:** PR #16
  merge (still OPEN/DRAFT, unmodified by M2), owner real-game validation,
  and Windows DPAPI / Linux Secret Service evidence — persistent desktop
  credentials stay disabled until proven (see §12, M0/M1 and
  `docs/DETECTOR_SECURE_STORAGE_EVALUATION.md`).
  **M2 (event ingestion) is implemented** on the M2 session branch per
  owner authorization (synthetic events only; no Windows/CS2 access);
  see §15 for the implementation record, contract resolutions, and test
  evidence. `DETECTOR_INGESTION_ENABLED` is disabled by default and M3
  (SSE) has **not** been started.
- **Base commit (recorded):** `08256a35f06c90ff5e82dacae5846d40de5ea9e1`
  (`feat(branding): replace legacy marks with new CS2 logo`). Verified again
  for this revision: `main` is still at this commit, Alembic head is `0003`.
  *(Superseded for M2: verified base `c2dd4506783dbdc9426ff78303b2a4d65dea212c`
  = `origin/main` at M2 start, Alembic head `0004`; see §15.)*
- **Date:** 2026-12-23 · **Revision:** second-pass architecture review,
  superseding the first draft (commit `fc391c3`).
- **Previous phase:** PR #16 — Phase 02-A Match Detector POC
  (`arena/bc9acce7-cs2-companion`, head
  `ff7ce9101ea29d7f47c039dd8f26a71094e6a079`, **OPEN / DRAFT, unmerged**).
  Reviewed by diff only. PR #16 was not merged and its branch was not modified.
- **Guardrails (unchanged):** detection and notification only. No remote
  match acceptance, no synthetic game input, no game-memory access, no
  anti-cheat bypass, no fabricated production data or demo mode. Steam
  OpenID and FACEIT behaviour is preserved. Existing UI is not modified.
  `/v1/capabilities` keeps `matchCompanion.status = "unsupported"` and
  `canAccept = false`. **The feature is not production-ready until
  Milestone 4 (FCM) passes its exit gate** (§6, §12).

---

## 0. Second-pass findings — what changed and why

| # | Finding in v1 | Correction in this revision |
|---|---|---|
| F-01 | One "300-second TTL" conflated detection staleness, alert visibility, and retention. | Three independent clocks: **alert validity** (≤300 s hard cap, §4.1), **deduplication TTL** (30 days, `dedup_keys`), **event retention** (90 days). An expired alert can never read back as `active` (§4.1). |
| F-02 | Event schema used `detector_event_id` / `detected_at` / `kind` / `sequence`; no monotonic timestamp. | Canonical versioned transport contract in §4.2 with exactly `event_id`, `device_id`, `detector_session_id`, `sequence_number`, `event_type`, `occurred_at_utc`, `monotonic_timestamp`, `confidence`, `schema_version`, plus server validation, skew, ordering, idempotency (§4.3). |
| F-03 | "Store refresh token in the OS keystore" was stated as if available. | **No OS-keystore support is claimed.** DPAPI / Secret Service / Keychain are requirements to be established and proven in M0; until proven, the detector must not persist a refresh token to disk (§3.3). |
| F-04 | Push was "deferred" without a production gate. | FCM is a **required milestone (M4)** before production readiness. SSE alone is foreground-only (§6). |
| F-05 | All schema in one `0004`. | Split by milestone: `0004` pairing/auth, `0005` ingestion, `0006` push. Numbering must be re-verified against merged `main` at each milestone start (§7.1). |
| F-06 | Deduplication was described per-user in places. | Deduplication scope is **per `device_id`**, never per user (§4.4). Multiple paired devices are independent. |
| F-07 | Offline-queue flush had no freshness rule; a 24-hour-old "found" event could resurrect an alert. | Stale `match_found` events (>300 s old on arrival) are **rejected**; late `match_expired` events are accepted for 24 h to close alerts (§4.3). |
| F-08 | Android packaging was summarised, not evaluated. | §6.2 evaluates the actual Capacitor 8.7.1 / min-24 / target-36 shell: inert `google-services` stub, no push plugin, no `POST_NOTIFICATIONS`, bare `BridgeActivity`, `cap sync` regeneration hazards. |
| F-09 | `backend/app/main.py` conflict risk with concurrent PRs was unnoticed. | PR #17 and PR #15 both edit `main.py`, `packages/types`, and `docs/openapi.json`; new code goes in new modules (§7.3, §12). |
| F-10 | FCM payload, permission, and failure handling were unspecified. | Data-only, `match_event_id`-only payloads, Android 13+ runtime permission, token rotation/revocation, push TTL tied to remaining validity, dead-letter handling (§6.3). |

---

## 1. Current repository architecture (as inspected)

### 1.1 Topology

| Layer | What exists | Key facts |
|---|---|---|
| Mobile web | `apps/mobile` — Nuxt 4, `ssr: false`, Pinia, Capacitor 8 Android shell (`com.cs2companion.app`) | Phone-first SPA; single client auth state in `stores/companion.ts`; `localStorage` holds only the theme preference. |
| Website | `apps/website` — independent SSR Nuxt build | Marketing/support only; not part of the match pipeline. |
| Backend | `backend/` — FastAPI 0.168, SQLAlchemy 2.0, Alembic, PostgreSQL (production) / SQLite (local/test) | All routes live in one module, `backend/app/main.py` (762 lines). No Redis, no broker, no queue beyond `app/workers/sync.py`. |
| Shared | `packages/types`, `packages/api-client`, `packages/config`, `packages/ui` | `createApi` uses cookie credentials + `X-CSRF-Token`; `MatchCompanionStatus` already enumerates `disconnected … expired … unsupported`. |
| Detector | **Not present in the base commit.** Only in unmerged PR #16 under `tools/cs2-match-detector/` | See §1.4. |

### 1.2 Authentication — patterns Phase 02-B must reuse

- **Steam OpenID** (`backend/app/services/steam/auth.py`): a 5-minute login
  `state` is stored **as a SHA-256 hash** in `login_states`, compared with
  `secrets.compare_digest`, and **atomically deleted (consumed) before**
  provider verification. Expired, forged, cancelled, or replayed callbacks
  never create a session.
- **Browser sessions** (`sessions`): opaque `secrets.token_urlsafe(40)`,
  stored only as its SHA-256 hash (primary key), 7-day expiry, per-session
  CSRF. `backend/app/api/security.py::current_user` requires the `HttpOnly
  cs2_session` cookie, checks expiry, enforces CSRF on non-GET writes.
- **FACEIT webhooks** (`/v1/webhooks/faceit`): constant-time shared-secret
  header, 64 KiB body cap, allowlisted event types, server-side participant
  resolution (never trusting submitted user IDs), deduplication via
  `UniqueConstraint(user_id, event_id)` on `notifications`.

Baseline idioms: *hash-only storage, atomic single-use consumption,
constant-time comparison, owner-scoped lookups*. No JWT library, OAuth
server, or new auth dependency is introduced.

### 1.3 Data model and API surface today

Tables (Alembic `0001`–`0003`): `users` (unique `steam_id`), `sessions`,
`login_states`, `favorites`, `snapshots` (per-account `dedupe_key`),
`notifications` (`Unique(user_id, event_id)`). Endpoints: `/health`,
`/v1/capabilities`, Steam login/callback, `/v1/me`, FACEIT link/stats/matches,
catalog, favorites, settings, notifications, FACEIT webhook. Rate limiting
is a **process-local** per-IP bucket (120 req/min) in the `guards`
middleware; a single worker is assumed (`docs/ARCHITECTURE.md`). There is
**no** WebSocket, SSE, push, device, outbox, or delivery-log code, and
`capabilities.push = false`. The "pending push architecture" in
`docs/ARCHITECTURE.md` is explicitly *not operational*.

### 1.4 Android packaging (inspected, §6.2 expands)

Capacitor 8.7.1 (`@capacitor/core`/`android`/`app`/`browser` only), min 24,
compile/target 36, Java 21, `webDir: '.output/public'`, no `server.url`, no
cleartext. `AndroidManifest.xml` declares only `INTERNET`, a bare
`BridgeActivity` `MainActivity`, and the `cs2companion://open/notifications`
deep link. `app/build.gradle` contains an inert `google-services` stub that
logs *"Push Notifications won't work"* when `google-services.json` is absent
— and the file is gitignored and **not present**. No `@capacitor/push-notifications`
dependency, no Firebase project, no `POST_NOTIFICATIONS` permission. Native
Steam login is deliberately disabled (`docs/ANDROID.md`).

### 1.5 The detector as delivered by PR #16 (unmerged)

Standalone Python 3.10+ (`mss` / native Wayland portal capture, OpenCV
template matching, optional Tesseract OCR, `psutil` reporting). Detection
only: no input synthesis, no memory access, no backend connection, nothing
uploaded.

Contract, from `detector/events.py` / `detector/detector_loop.py`:

- `MatchEvent`: `event_id = "match_found_{monotonic_ms}_{counter}"`,
  `type = "match_found"`, `confidence`, `template_confidence`,
  `ocr_confidence` (nullable), `location`, `frame_size`, and
  `started_at` / `last_seen_at` / `expired_at` — **all `time.monotonic()`
  floats, not wall clock**. `status ∈ {active, expired, invalidated}`.
- `EventProcessor` (defaults in `detector/config.py`):
  `dedup_window_seconds = 30.0`, `disappearance_frames = 3`,
  `max_event_age_seconds = 300.0`. One event per pending prompt; suppression
  while the prompt stays visible (including after max-age expiry, until
  `disappearance_frames` consecutive absent frames) and a **30-second dedup
  cooldown** after a disappearance expiry.
- `MatchDetector` fires `set_event_callback` / `set_expire_callback` on
  *transitions only*; loop default 5 FPS; OCR only when the template fires;
  `close()` calls `invalidate_all()` and fires a pending expire.
- `session_id` (`uuid.uuid4().hex`) exists only for local `[SUMMARY]` /
  `session-<id>.json` output — it is **not** part of `MatchEvent`.

**Gaps to close in M0 (after PR #16 merges, not in it):** no wall-clock
timestamps; no per-session sequence number; `session_id` not attached to
events; no distinct `match_expired` event type; no transport, credential
storage, offline queue, or pairing client. PR #16 also has unmet owner-only
real-game validation gates (95 synthetic tests pass; no real-game evidence).

---

## 2. Proposed architecture

### 2.1 Principles

1. **Outbound-only desktop.** The detector makes HTTPS requests; the PC
   opens no inbound port and accepts no remote control.
2. **Backend as system of record.** Detector events are hints. The backend
   owns pairing, device identity, deduplication, alert lifecycle, validity,
   and delivery. Detector restarts, lost expiries, or replays can never
   create a second alert or resurrect an old one.
3. **Durable first, realtime second.** Every accepted event writes an
   in-app record in the same transaction as the event itself. SSE/FCM are
   wake-up transports over that record; the mobile client always recovers
   via `GET /v1/match-alerts`.
4. **Reuse, then extend.** Hash-only tokens, atomic single-use consumption,
   constant-time comparison, owner-scoped lookups, unique-constraint
   deduplication, transactional outbox. No new dependency is needed for
   M1–M3; M4 evaluates the Capacitor push plugin.
5. **Feature-flagged, default-off.** `DETECTOR_INGESTION_ENABLED=false`;
   new routes return `404` while disabled. `matchCompanion` stays
   `unsupported` / `canAccept: false`.

### 2.2 Components

```
┌──────────────────────────── Gaming PC ────────────────────────────┐
│  Detector (PR #16 + M0 client)                                    │
│   capture → template/OCR → EventProcessor                         │
│   + wall-clock/sequence stamping, offline outbox, credential store│
│   HTTPS POST only: pair / refresh / heartbeat / events            │
└──────────────┬─────────────────────────────────────────────────────┘
               │ TLS 1.2+, Authorization: Bearer <device access token>
┌──────────────▼─────────────────────────────────────────────────────┐
│  FastAPI backend (single process, PostgreSQL)                       │
│   • pairing challenges (session-authenticated, single-use)          │
│   • device auth: rotating refresh → short-lived access tokens     │
│   • ingestion: validate → order → dedupe → persist (match_events) │
│   • dedup_keys (30 d) · heartbeat liveness · expiry sweep (30 s)   │
│   • effective alert status computed at read time (§4.1)            │
│   • transactional outbox → SSE (foreground) + FCM (background)    │
│   • existing: Steam OpenID, FACEIT, in-app notifications          │
└──────────────┬─────────────────────────────────────────────────────┘
               │ HTTPS, cookie session
┌──────────────▼─────────────────────────────────────────────────────┐
│  Mobile (Nuxt SPA + Capacitor Android)                             │
│   SSE GET /v1/events/stream (foreground) + durable poll fallback  │
│   GET /v1/match-alerts (source of truth, on resume/reconnect)     │
│   FCM (M4, required): background/locked-screen wake-up only       │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.3 Transport decisions

| Path | Decision |
|---|---|
| Detector → backend | **HTTPS REST only.** No WebSocket from the desktop: no server→desktop channel is needed, and heartbeats/events are retryable, idempotent POSTs that work through NAT/proxies. |
| Backend → mobile (foreground) | **SSE** (`GET /v1/events/stream`), cookie-authenticated, auto-reconnecting, no new dependency. Single-process fan-out; broker only if a second worker is deployed (D-7). |
| Backend → mobile (background/killed) | **FCM, required (M4).** Data-only wake-up carrying only `match_event_id`; the app re-fetches and re-validates from the durable API before showing anything. SSE-only is **not** production-ready. |

---

## 3. Device pairing, authentication, and security

### 3.1 Pairing flow (owner-confirmed, single-use)

1. **Create challenge** — authenticated session (`current_user` + CSRF)
   calls `POST /v1/devices/pairing-challenges` with `{device_name?}`.
   Returns a QR payload encoding a **128-bit `secrets.token_urlsafe`
   secret** (stored only as its SHA-256 hash), a non-secret challenge UUID,
   and `expires_at` (**5 minutes**). One active challenge per user; creating
   one supersedes the previous. At most 5 challenges/hour/user. The QR code
   is the primary path; the typed fallback is a **12-character Crockford
   code (~60 bits) derived from the same secret**, also single-use and
   5-minute — never a 6-digit code.
2. **Detector claims** — `POST /v1/devices/pair` (unauthenticated, HTTPS
   only) with `{code | secret, device_name, platform, detector_version,
   capture_backend}`. The server hashes the submission, looks it up, and
   **atomically consumes it** (§3.2) in one transaction inserting a
   `pending` device. Raced/replayed codes get `410`. Three failed attempts
   against one challenge burn it; per-IP pairing bucket 20 req/min.
3. **Owner confirms** — the pending device appears in `GET /v1/devices`.
   `POST /v1/devices/{device_id}/confirm` (session + CSRF) activates it.
   Before confirmation the device holds **no credential** and cannot send
   events or heartbeats.
4. **Credential issuance** — on confirmation, a refresh token (§3.2) is
   returned **once** via `GET /v1/devices/{device_id}/enrollment-status`,
   authorised by a single-use, hashed *enrollment token* (10-minute TTL)
   issued at claim time. First poll observing `confirmed` returns the
   refresh token and marks it issued; later polls return `410`. A detector
   that misses the window re-runs claim with a fresh challenge. Credentials
   are never logged, emailed, or placed in URLs.

A stolen code alone can claim a device but cannot make the owner confirm
it, and every pending device is visible. The code is a 5-minute bearer
secret, never a credential.

### 3.2 Atomic consumption and rate limits

Consumption is a **single conditional statement** in one transaction —
`UPDATE device_pairing_challenges SET consumed_at = now() WHERE id = ?
AND consumed_at IS NULL AND expires_at > now()` (PostgreSQL: check
`rowcount == 1`; SQLite: same guard inside `BEGIN IMMEDIATE`, mirroring
`app/services/elo.py`). Two concurrent claims cannot both succeed; the
loser gets `410` and no device row. The same pattern governs enrollment
tokens and refresh-token rotation.

| Limit | Scope | Value |
|---|---|---|
| Challenge creation | per user | 5 / hour |
| Claim attempts | per challenge | 3 failures → challenge burned |
| Claim requests | per IP | 20 / min (stricter than the global 120/min `guards` bucket) |
| Refresh | per device | 10 / min |
| Events | per device | 10 / min |
| Heartbeat | per device | 1 / 15 s (detector sends every 30 s) |
| Challenge TTL / enrollment TTL | — | 5 min / 10 min |

### 3.3 Credential storage — requirement, not a claim

**OS-keystore support is not established and must not be claimed.** The
current detector has no credential storage at all. M0 must establish and
prove, with tests: **Windows DPAPI** (current-user scope) and **Linux
Secret Service via libsecret** (with a documented no-agent fallback). macOS
Keychain is out of scope until a macOS target is approved (D-6).

Until the keystore path for a platform is proven, the detector on that
platform must **refuse to persist a refresh token to disk** and either run
in ephemeral mode (credential in memory only; re-pair on restart) or fail
pairing with an explicit error. Plaintext files, config files, and
`events.jsonl`/`session.log` must never contain a token, code, or secret.
A `0600`-permission encrypted-file fallback is **not** approved as a
substitute; it requires a separate owner decision.

### 3.4 Device authentication, expiry, revocation

- **Token model** (mirrors `sessions`): opaque `secrets.token_urlsafe`
  values, stored only as SHA-256 hashes in `device_tokens`.
  - **Access token:** 15-minute TTL, scopes `detector:events`,
    `detector:heartbeat`, `detector:refresh`. `Authorization: Bearer …`
    only — never a query string.
  - **Refresh token:** rotating. Each use revokes the presented token and
    issues a new access + refresh pair in the same `family_id`.
    Re-presenting a rotated token after a 30-second grace window is
    treated as theft: **the whole family is revoked** and `401` is
    returned. Absolute lifetime **90 days**; idle lifetime **30 days**
    (no heartbeat/refresh → family expires).
    *Grace trade-off (as implemented, M1 final gate):* a consumed token
    re-presented within 30 seconds of its rotation is treated as a
    concurrent duplicate — it always returns `401` and never mints a
    credential, and the window is anchored to the rotation time so it
    cannot be extended by repeated attempts. Delayed reuse detection
    (up to 30 s) is the price of not killing the legitimate session on
    in-flight duplicate refreshes; a lost refresh response has no
    re-issue path (plaintext is never stored), so the safe recovery is
    revoke + re-pair, whereas enrollment issuance is recoverable via
    the enrollment token until its expiry.
- **Ownership enforcement:** every device-scoped handler resolves
  `token → device → user_id` server-side. Bodies never carry `user_id` /
  `steam_id` / `device_id` as identity claims; a `device_id` that does not
  belong to the token's owner is a `404` (not `403`). Session logout does
  **not** revoke devices (separate trust domain); revocation is explicit.
- **Revocation:** `DELETE /v1/devices/{device_id}` (session + CSRF) sets
  `status = revoked`, deletes all token rows, and expires any active alert
  from that device (`expiry_reason = device_revoked`). A revoked device's
  next request gets `401` and the detector must delete its stored
  credentials and require re-pairing.
- **Account switching:** a device is bound to exactly one `user_id` at
  confirmation. If the browser signs in as a different Steam account, the
  previous account's devices remain under that account — they are neither
  transferred nor visible to the new account, and a refresh token issued to
  account A can never authenticate as account B (the token resolves through
  its device's `user_id`). Re-pairing the same physical PC under a new
  account first revokes the old device's token family. Account-switch and
  cross-account isolation are explicit test cases (§11, §12 M1).
- **Clock skew:** ingestion/heartbeat accept client wall clock within
  ±5 minutes of server time for *liveness* purposes; event freshness is
  governed separately by §4.3. Responses include `server_time` so the
  detector can correct drift. Detectors must use NTP.

---

## 4. Event expiration and the detector event contract

### 4.1 Three clocks — validity, deduplication, retention

These must never be conflated. The 300-second value below is the
detector's own `max_event_age_seconds` — a **detection staleness bound**,
not a CS2 acceptance countdown. **No universal CS2 acceptance window is
assumed or displayed**: the game may impose its own (unverified) timing,
and this system never claims to know it. There is no Accept action.

| Concept | Value | Effect |
|---|---|---|
| **Alert validity (display)** | `valid_until = occurred_at_utc + 300 s`, **and** last fresh heartbeat (<90 s old) still reports this `event_id` as active, **and** no `match_expired` accepted | Only while all three hold may an alert be shown as `active`. First failure wins → `expired` with a recorded reason. |
| **Deduplication TTL** | 30 days (`dedup_keys.expires_at = received_at + 30 d`) | Replays of the same `Idempotency-Key` / `event_id` are recognised as duplicates. After expiry, a replay is rejected as **stale** (§4.3) — it cannot re-alert. |
| **Event retention** | 90 days (`match_events`) | Audit/history only. Expiry of an alert never deletes its record; retention never extends validity. |

**Effective status is computed at read time.** `GET /v1/match-alerts`
and `GET /v1/match-alerts/current` never return `active` for a record whose
`valid_until` has passed or whose heartbeat has gone stale, even if the
stored row still says `active` (the 30-second sweep persists the
transition asynchronously). A mobile client that cached an `active` alert
must re-validate before acting on it, and FCM delivery checks validity
before display (§6.3). An alert is never "actionable" in any state: there
is no accept endpoint, and the client only ever navigates to the in-app
alert view.

### 4.2 Versioned transport contract (schema_version 1)

The detector emits one envelope per transition. The server validates it
with `extra="forbid"` (unknown fields → `422`), so a future detector
cannot silently add screenshots, OCR text, or screen content.

| Field | Type | Rules |
|---|---|---|
| `schema_version` | int | Must be `1`. Anything else → `422`. |
| `event_id` | string ≤128 | Detector-assigned, e.g. PR #16's `match_found_{monotonic_ms}_{counter}`. Opaque to the server; deduplication key together with `(device_id, detector_session_id)`. |
| `device_id` | string (UUID) | Assigned at pairing. Must equal the authenticated token's device; a mismatch → `401`. Never trusted from the body alone. |
| `detector_session_id` | string (32-char hex) | PR #16's `MatchDetector._session_id`, attached to every event in M0. New value on every detector start. |
| `sequence_number` | int ≥1 | Monotonic per `(device_id, detector_session_id)`. Starts at 1; never resets within a session. |
| `event_type` | enum | `match_found` \| `match_expired` only. |
| `occurred_at_utc` | ISO-8601 UTC (`…Z`) | Wall clock captured at the first confirming frame (found) or at disappearance/max-age/shutdown (expired). Required. |
| `monotonic_timestamp` | number (seconds) | Detector-local monotonic clock at the same instant. **Ordering only** — never compared with server time. Must be non-decreasing within a session. |
| `confidence` | number 0–1 | Required for `match_found`; for `match_expired`, the last observed confidence (may be `null` if the detector never computed one). |
| Optional: `template_confidence`, `ocr_confidence` (nullable), `frame_size: [w, h]`, `expiry_reason` (required for `match_expired`: `disappearance` \| `age` \| `shutdown` \| `invalidated`), `source: {detector_version, capture_backend}` | — | Pass through unchanged. No screenshots, templates, frames, or raw OCR text, ever. |

Mapping from PR #16's `MatchEvent`: `event_id → event_id`,
`started_at` (monotonic) → `monotonic_timestamp` **plus** a new wall-clock
capture → `occurred_at_utc`, `status` → `event_type`, `confidence`,
`template_confidence`, `ocr_confidence`, `frame_size` unchanged. Expiry
maps to a distinct `match_expired` envelope in M0 (today it is only the
loop firing the expire callback on the same object).

### 4.3 Server-side validation, clock skew, ordering, idempotency

Validation order (first failure wins, no state change on any `4xx`):

1. **Authentication & ownership.** Bearer token → `device_tokens` hash →
   `devices` row. `device_id` in body ≠ token's device → `401`.
   `status ≠ active` → `401`. Payload ≤16 KiB, `Content-Type:
   application/json`, `Idempotency-Key` (UUID) header required → `400` if
   missing.
2. **Schema.** `schema_version == 1`; `event_type` allowlisted; field
   types strict (bools rejected as numbers, as in FACEIT schemas);
   confidence in `[0, 1]`; `sequence_number ≥ 1`; `frame_size` positive
   integers. `match_expired` requires `expiry_reason`; `match_found`
   forbids `expiry_reason`.
3. **Clock skew & freshness.** Future events (`occurred_at_utc` >
   server now + 60 s) → `422 clock_skew_future`. `match_found` older than
   **300 s** on arrival → `409 stale_event` (no alert, no notification —
   this rejects offline-queue resurrections; see §5.2). `match_expired`
   may arrive up to **24 h** late to close a still-active alert; older →
   `409 stale_event`. `expired occurred_at_utc` before the found event's
   → `422`.
4. **Ordering (per `(device_id, detector_session_id)`)**, tracked in
   `detector_sessions` (`last_sequence_number`, `last_monotonic`):
   `sequence_number > last` → accept and advance; `== last` → duplicate
   if same `event_id`, else `409 sequence_out_of_order`; `< last` →
   `409 sequence_out_of_order`, no state change. `monotonic_timestamp`
   decreasing within a session → `422`. Gaps in `sequence_number` are
   tolerated (a dropped heartbeat is not an event) but logged as a metric.
5. **Idempotency & dedup.** Lookup `dedup_keys` by `(device_id,
   idempotency_key)` and `(device_id, detector_session_id, event_id)`.
   Hit → `200 {duplicate: true, match_event_id}` with no state change.
   Miss → insert `match_events` row + `dedup_keys` rows in one
   transaction; a unique-constraint race resolves to the same `200
   duplicate` response. **Out-of-order expiry:** a `match_expired` whose
   `event_id` has no accepted `match_found` is stored as `orphan`; if the
   `match_found` arrives later (lower `sequence_number` is still allowed
   for the found itself), the found is inserted already `expired` and no
   notification or outbox entry is created.

Responses: `202` on first acceptance
(`{match_event_id, status: "accepted", duplicate: false, server_time}`);
`200 {duplicate: true}` on replays; `401`, `422`, `409`, `404`,
`429` (with `Retry-After`) per the rules above.

### 4.4 Deduplication — genuinely new vs. duplicate

Deduplication is **per `device_id`**, never per user: two paired devices
for the same account produce independent alerts (each labelled by device).
A server-side per-user active guard would wrongly suppress a second PC's
genuine match.

Evaluation layers, in order:

1. **Exact replay.** `dedup_keys` hit (§4.3) → `200 duplicate`.
2. **Active-alert guard.** A `match_found` while an alert from the *same
   device* is still valid (§4.1) is coalesced: it refreshes
   `last_seen_at`/confidence of the existing alert and returns `200
   duplicate`. This covers detector restarts (new session, counter reset,
   `event_id` collision) re-detecting a still-visible prompt.
3. **Detector cooldown (understood, not re-implemented).**
   `EventProcessor` suppresses re-emission for 30 s after a disappearance
   expiry and indefinitely while a prompt stays visible after max-age
   expiry. Therefore: a re-appearance within 30 s of an expiry is by
   construction the same prompt and the detector will not send it — the
   backend must not treat silence as "prompt gone"; and a `match_found`
   after an accepted `match_expired` with `occurred_at_utc` more than
   30 s after the previous one is a genuinely new prompt and is accepted.
4. **Lost expiration.** If the detector crashes, the heartbeat's
   `active_event_id` goes null and, once a fresh heartbeat confirms it,
   the sweep closes the alert (`heartbeat_absent`); otherwise the 300 s
   validity cap closes it (`server_timeout`). A lost expiry can never leave
   an alert visible as `active` indefinitely.

**Cases that cannot be distinguished reliably** (explicitly accepted;
the policy is stated, not hidden):

| # | Ambiguous case | Policy |
|---|---|---|
| U-1 | Detector restarts and re-emits a still-visible prompt within 30 s of the previous detection, after the previous alert was already expired. | Active guard applies only while the previous alert is valid; once expired, the new event is accepted as new. A duplicate *display* is possible; a duplicate *notification* is not (the alert is fresh). Flagged `possible_resume: true`. |
| U-2 | Prompt flickers: detector's `disappearance_frames` threshold expires it, then it reappears inside the 30 s cooldown. | Detector suppresses it; backend sees nothing. This is the detector's intended behaviour, not a backend miss. |
| U-3 | Two devices (same PC paired twice, or two PCs) detect the same prompt. | Independent alerts per device. The backend cannot prove they are the same prompt; pairing once per PC is the operational guidance. |
| U-4 | Template false positive vs. genuine prompt. | The backend sees only numeric scores and cannot verify the image. Mitigation is detector-side (thresholds, OCR confirmation) plus the validity cap; the backend never auto-accepts anything. |
| U-5 | Detector wall clock wrong (NTP absent). | Future events are rejected; past events may be rejected as stale. The detector must sync time; `server_time` in responses enables correction. |

### 4.5 Event lifecycle

```
detector detects prompt ──▶ match_found ──▶ validate → order → dedupe
     (on_event, once)         (202)            │
                              ┌─────────────────┴──────────────────┐
                              ▼                                   ▼
             txn: match_event + dedup_keys             Notification row
             + delivery_outbox(sse[, push])            (same txn)
                              │
                              ▼
             SSE / FCM delivery ──▶ mobile shows alert (validity re-checked)
                              │
   ┌──────────────────────────┼───────────────────────────────┐
   ▼                          ▼                               ▼
 match_expired          heartbeat says absent          300 s cap / device
 (detector)             (sweep, fresh heartbeat)       revoked / 30 s sweep
   └────────▶ alert → expired (reason recorded); no re-notification ────────┘
               Effective status re-computed at every read (§4.1).
```

Mobile reads only `GET /v1/match-alerts?status=active|all` and
`GET /v1/match-alerts/current` (owner-scoped, paginated like
`/v1/matches`). Alert payload: `match_event_id`, `device_name`,
`detected_at`, `status`, `valid_until`, `expiry_reason`, confidence
scores — never detector internals or raw frames.

---

## 5. Heartbeat, connection status, and offline handling

### 5.1 Heartbeat

`POST /v1/devices/heartbeat` every 30 s (±5 s jitter), ≤4 KiB:

```jsonc
{
  "schema_version": 1,
  "detector_session_id": "9f2c…",
  "state": "running",              // running | paused
  "detector_version": "0.2.0",
  "capture_backend": "wayland",
  "fps": 5.0,
  "active_event_id": "match_found_…_3",   // null when no prompt is active
  "frames_processed": 12345              // optional, monotonic per session
}
```

One indexed `UPDATE` on `devices`; no event rows, no notifications.
Derived status at read time (never stored): `online` <90 s since last
heartbeat, `degraded` 90–300 s, `offline` >300 s. A heartbeat reporting
`active_event_id` different from a still-`active` alert's `event_id`
(including `null`) closes that alert as `heartbeat_absent` on the next
sweep — this is the lost-expiry path. Expired access token → `401`;
detector refreshes (§3.4) and retries once before backing off.

### 5.2 Reconnection and offline queue (detector side)

- On transport error, detection continues locally; events append to a
  **bounded local outbox** (JSONL, max 100 events, 24 h retention, FIFO by
  `sequence_number`). Local `events.jsonl` logging is retained; the outbox
  is the upload queue.
- Backoff: 1 s → 2 s → 5 s → 15 s → 30 s → 60 s cap, full jitter.
  Heartbeats pause during backoff and resume before event flush.
- On reconnect: heartbeat first, then flush in `sequence_number` order.
  A `match_found` whose `occurred_at_utc` is now >300 s old is rejected
  as stale (§4.3) — the detector discards it and records `stale_dropped`
  in the session summary rather than retrying. `match_expired` entries
  remain flushable for 24 h. Idempotency keys make a mid-flush crash safe.
- Overflow drops the oldest entries with a local warning and an
  `outbox_dropped` summary counter; the server TTL bounds staleness of
  anything missed.
- Shutdown (`close()` / signal) fires a pending `match_expired`
  (`shutdown`) and attempts a best-effort flush (2 s timeout).

### 5.3 Backend-side offline behaviour

No event is fabricated while a device is offline: `/v1/match-alerts`
shows the last accepted state, the sweep expires stale alerts, and
re-pairing never resurrects old alerts.

---

## 6. Mobile delivery: SSE (foreground) + FCM (required)

### 6.1 Evaluation

| Approach | Fit | Verdict |
|---|---|---|
| **SSE** | Cookie auth unchanged; no new dependency; auto-reconnect with `Last-Event-ID`; works through HTTPS/CORS and the Capacitor WebView. Single-process fan-out. | **Foreground, M3.** |
| **WebSocket** | No server→desktop or mobile→backend two-way channel exists (and none may be added: no remote acceptance), so bidirectionality buys nothing. | Not selected. |
| **FCM** | Only transport reaching a backgrounded/killed app or locked screen. Requires Firebase project, native enrollment, permission handling, and delivery logging. | **Required, M4 — production gate.** |
| **Polling** | Exists (`GET /v1/notifications` on load), but up to 15 s of alert latency is unacceptable. | Fallback only (focus/`visibilitychange`, SSE outage). |

Delivery guarantee: **at-least-once, idempotent at the client.** The
acceptance transaction writes the `match_event` row, a `Notification`
row, and `delivery_outbox` rows (channels `sse`, `push`) atomically. A
dispatcher drains pending rows with backoff, dead-letters after 5
attempts, and clients de-duplicate by `match_event_id`. The in-app
notification uses `event_id = "detector:<match_event_id>"` under the
existing `Unique(user_id, event_id)`.

### 6.2 Existing packaging architecture — what M4 must build on

Inspected state: Capacitor 8.7.1 (`core`, `android`, `app`, `browser`);
`apps/mobile/package.json` has **no** `@capacitor/push-notifications`;
`capacitor.config.ts` sets `webDir`, `allowMixedContent: false`, no
`server.url`; `AndroidManifest.xml` declares only `INTERNET` and a bare
`BridgeActivity`; `build.gradle` has the inert `google-services` stub;
`google-services.json` is gitignored and absent; `MainActivity` is an
empty `BridgeActivity` subclass; the only deep link is
`cs2companion://open/notifications`; `scripts/android-prepare.mjs` builds
with `nuxt generate` then `cap sync android` and rejects non-HTTPS/loopback
API bases; `assembleDebug` has passed in CI but emulator/device execution
and release signing have **not** been executed (`docs/ANDROID.md`).

Consequences for M4 (all to be done with the official plugin, not by
hand-editing generated files):

- Add `@capacitor/push-notifications`, run `cap sync android`, and verify
  the merged manifest — `capacitor.build.gradle` / `capacitor.settings.gradle`
  are regenerated on every sync and must not be hand-edited.
- Provision a Firebase project for `com.cs2companion.app` and supply
  `google-services.json` from the secret store at build time (never
  committed — already gitignored). FCM HTTP v1 credentials live only in
  backend environment configuration.
- Register a notification channel (Android 8+) with high importance and
  lock-screen visibility **private** (generic title only).
- `POST_NOTIFICATIONS` (Android 13+/API 33) is a **runtime** permission:
  request it at push enrollment, not at install; if denied, skip FCM
  enrollment and degrade to SSE-only with a visible explanation. No
  permission is required on API <33.
- Enrollment is session-authenticated from the WebView (`current_user` +
  CSRF, same as all writes). Register on login, unregister on logout,
  re-register on token refresh. No native Steam login is involved
  (deliberately disabled; D-8).
- Verification requires an emulator or real device — this task explicitly
  does not require one; M4's exit gate does (§12).

### 6.3 FCM behaviour

- **Payload:** data-only. `{match_event_id, event_type}` and nothing else —
  no confidence scores, device names, screen content, or user data. The app
  fetches `GET /v1/match-alerts/current` and **re-validates validity**
  (§4.1) before displaying; a push for an already-expired alert is dropped
  silently. Notification display is built by the app from the fetched
  alert, so foreground and background handling share one path.
- **Expiration:** FCM `ttl` is set to the alert's remaining validity
  (`min(remaining, 300 s)`); a message delivered after `valid_until` is
  dropped by the app. `match_expired` pushes are sent only if the alert
  was previously delivered and is still on screen — otherwise the SSE /
  durable-API path suffices.
- **Token rotation:** the plugin's `onTokenRefresh` posts the new token to
  `POST /v1/push-devices` (session + CSRF). Server stores only the token's
  SHA-256 hash; the new row supersedes the old for that user+provider.
  `UNREGISTERED` / `INVALID_ARGUMENT` from FCM → the token row is revoked
  immediately and the app re-registers.
- **Delivery failures:** transient (5xx, network) → outbox retry with
  backoff, dead-letter after 5 attempts; permanent → token revoked, no
  retry. Every dispatch writes a `delivery_log` row (no token, no payload
  body). `capabilities.push` flips to `true` only after M4 staging
  verification on a real device/emulator.

---

## 7. Database and compatibility

### 7.1 Migration numbering (verified, re-verify at each milestone)

At `main` = `08256a3` and this branch's base, Alembic head is **`0003`**
(`0001 → 0002 → 0003`, linear, no branches). No open PR adds a migration
(checked #17, #15, #14, #4, #2). Revisions are therefore reserved as:

| Revision | Milestone | Contents |
|---|---|---|
| `0004` | M1 | `device_pairing_challenges`, `devices`, `device_tokens` |
| `0005` | M2 | `detector_sessions`, `match_events`, `dedup_keys`, `delivery_outbox` |
| `0006` | M4 | `push_devices`, `delivery_log` |

**Rule:** at the start of each milestone, run `alembic heads` on the
then-current merged `main`. If another PR has claimed the next number,
renumber this phase's revision and update this table before writing code.
A migration is never edited after merge; corrections are new revisions.

### 7.2 Schema proposal

All revisions are additive; existing tables are unchanged. UUIDs are
`String(36)` (no extension dependency, as today). `DateTime(timezone=True)`
and `ForeignKey(..., ondelete="CASCADE")` throughout.

```sql
-- 0004 (M1)
device_pairing_challenges
  id String(36) PK; user_id FK users.id CASCADE idx; code_hash String(64) UNIQUE NOT NULL;
  device_name String(100) NULL; created_at; expires_at (+5 min); consumed_at NULL;
  claimed_device_id String(36) NULL; failed_attempts Integer NOT NULL DEFAULT 0
devices
  id String(36) PK; user_id FK users.id CASCADE idx; name String(100) NOT NULL;
  platform String(20) NOT NULL; detector_version String(32) NOT NULL; capture_backend String(20) NULL;
  status String(12) NOT NULL -- pending | active | revoked
  created_at; confirmed_at NULL; revoked_at NULL; last_seen_at NULL; last_heartbeat_at NULL;
  enrollment_token_hash String(64) NULL; enrollment_expires_at NULL (+10 min)
device_tokens
  token_hash String(64) PK; device_id FK devices.id CASCADE idx; kind String(8) NOT NULL -- access|refresh
  family_id String(36) NOT NULL idx; expires_at idx; revoked_at NULL; replaced_by_hash NULL;
  created_at; last_used_at NULL

-- 0005 (M2)
detector_sessions
  id String(36) PK; device_id FK devices.id CASCADE idx; detector_session_id String(64) NOT NULL;
  last_sequence_number Integer NOT NULL DEFAULT 0; last_monotonic Float NULL;
  started_at NULL; first_seen_at; last_seen_at; ended_at NULL
  UNIQUE(device_id, detector_session_id)
match_events
  id String(36) PK -- server match_event_id; user_id FK CASCADE idx; device_id FK CASCADE idx
  kind String(12) NOT NULL -- match_found | match_expired; event_id String(128) NOT NULL
  detector_session_id String(64) NOT NULL; sequence_number Integer NOT NULL
  occurred_at_utc DateTime(tz) NOT NULL; monotonic_timestamp Float NOT NULL
  expired_at NULL; expiry_reason String(20) NULL; confidence Float NULL;
  template_confidence Float NULL; ocr_confidence Float NULL; frame_width Integer NULL; frame_height Integer NULL
  schema_version Integer NOT NULL DEFAULT 1; idempotency_key String(64) NOT NULL
  received_at DateTime(tz) NOT NULL; status String(12) NOT NULL -- active|expired|duplicate|orphan
  valid_until DateTime(tz) NOT NULL -- occurred_at_utc + 300 s (found only)
  related_event_id String(36) NULL -- FK match_events.id (expired → its found)
  UNIQUE(device_id, detector_session_id, event_id) -- found events only
  INDEX(user_id, received_at DESC)
dedup_keys  -- deduplication TTL is independent of match_events retention
  id String(36) PK; device_id FK devices.id CASCADE idx; key_type String(16) NOT NULL -- idempotency|event_id
  key_value String(256) NOT NULL; match_event_id String(36) NULL; created_at; expires_at (+30 d)
  UNIQUE(device_id, key_type, key_value)
delivery_outbox
  id Integer PK; match_event_id FK CASCADE idx; channel String(8) NOT NULL -- sse|push
  status String(10) NOT NULL -- pending|sent|failed|dead; attempts Integer DEFAULT 0
  next_attempt_at; created_at; sent_at NULL; UNIQUE(match_event_id, channel)

-- 0006 (M4)
push_devices
  id String(36) PK; user_id FK users.id CASCADE idx; provider String(12) NOT NULL -- fcm
  token_hash String(64) NOT NULL; platform String(12) NOT NULL; created_at; last_seen_at;
  revoked_at NULL; UNIQUE(provider, token_hash)
delivery_log
  id Integer PK; match_event_id FK CASCADE idx; channel String(8) NOT NULL;
  status String(10) NOT NULL; attempts Integer NOT NULL; created_at; sent_at NULL
```

**Retention & cleanup** (same 30 s sweep job): pairing challenges >24 h;
expired `device_tokens` +7 d; `dedup_keys` past `expires_at` (30 d);
`match_events` >90 d (expired only — the sweep guarantees none remain
active past `valid_until`); `delivery_outbox`/`delivery_log` >7 d in
terminal states.

### 7.3 Concurrent PR compatibility

| PR | Touches `main.py` / `packages` / `openapi.json`? | Risk & rule |
|---|---|---|
| #16 Detector | No (only `tools/cs2-match-detector/`, `detector.yml`) | Clean. M0 builds on its merge. |
| #17 Inventory | Yes — `backend/app/main.py`, `packages/types`, `packages/api-client`, `docs/openapi.json` | **Hotspot.** M1–M4 put new code in new modules (`backend/app/api/devices.py`, `backend/app/services/detector/*`, `backend/app/api/push.py`), registering routers from `main.py` in a single small diff. Rebase and re-run the OpenAPI contract test before each milestone's PR. |
| #15 UI redesign | Yes — `backend/app/main.py`, `packages`, `openapi.json` (base is `ui/farzad-ui-ux-pro-max`, not `main`) | Treat as unmerged experiment; do not rebase Phase 02-B onto it. If it merges first, re-verify `main.py` registration points. |
| #14 UI experiment | No backend changes | Low risk. |
| #4 v2 rewrite | Whole tree | Out of scope; Phase 02-B targets `main` only. |
| #2 Android | `AndroidManifest.xml`, `android-prepare.mjs` | M4 re-checks manifest/deep-link handling if it merges first. |

Steam and FACEIT functionality is preserved by construction: no existing
route, table, or worker is modified in M1–M5 except the additive
`main.py` router registration and the `capabilities` flag fields (gated by
the feature flag). The existing test suites must pass unmodified at every
milestone gate.

### 7.4 Rollback and migration testing

- **Primary rollback is the feature flag**, not a downgrade:
  `DETECTOR_INGESTION_ENABLED=false` makes every new route return `404`
  and stops dispatchers, without touching data.
- **Migration downgrades are disposable-databases-only** (same rule as the
  `0002` downgrade, `docs/API.md`): production rollback is flag-off +
  restore-from-backup if a migration itself is defective. Forward-fix
  with a new revision is preferred.
- **Required migration tests** (CI, mirroring existing practice):
  `alembic upgrade head → downgrade base → upgrade head` on PostgreSQL
  **and** SQLite; seeded-data preservation test proving existing
  `users`/`sessions`/`snapshots`/`notifications` rows survive `0004`–`0006`;
  `alembic heads` assertion (exactly one head) after each revision.
- **Data safety:** `0004`–`0006` create tables only; no backfill, no
  `ALTER` on existing tables. `0004` ships while the flag is off, so a
  bad migration cannot affect live traffic.

---

## 8. Sequence diagrams

### 8.1 Pairing (owner-confirmed, single-use code)

```mermaid
sequenceDiagram
    autonumber
    participant M as Mobile/Web (Steam session)
    participant B as Backend
    participant D as Detector (gaming PC)
    M->>B: POST /v1/devices/pairing-challenges (cookie + CSRF)
    B-->>M: {challenge_id, qr_payload (128-bit secret), expires_at (+5 min)}
    D->>B: POST /v1/devices/pair {secret | typed code, device_name, platform}
    B->>B: hash, conditional consume (rowcount == 1 or 410), insert pending device
    B-->>D: {device_id, enrollment_token (once)}
    loop every 2 s until confirmed
        D->>B: GET /v1/devices/{id}/enrollment-status (enrollment token)
        B-->>D: {status: pending}
    end
    M->>B: POST /v1/devices/{device_id}/confirm (cookie + CSRF)
    B-->>M: {device: active}
    D->>B: GET /v1/devices/{id}/enrollment-status
    B-->>D: {status: confirmed, refresh_token (once)} → credential store (§3.3)
    D->>B: POST /v1/devices/refresh → access token (15 min)
```

### 8.2 Match found → mobile alert

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    participant M as Mobile (SSE open)
    D->>D: prompt detected (template + OCR), transition only
    D->>B: POST /v1/devices/events {schema_version: 1, event_type: match_found, …} + Idempotency-Key
    B->>B: token→device→user; schema; skew/freshness; sequence; dedup_keys
    B->>B: txn: match_event(active, valid_until=+300 s) + dedup_keys + Notification + delivery_outbox(sse)
    B-->>D: 202 {match_event_id, duplicate: false}
    B-->>M: SSE match_found {match_event_id, occurred_at_utc, valid_until}
    M->>B: GET /v1/match-alerts/current (re-validate validity on resume)
```

### 8.3 Match expired (and server-side closure)

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    participant M as Mobile
    D->>B: POST /v1/devices/events {event_type: match_expired, event_id, expiry_reason}
    B->>B: find accepted match_found for (device, event_id)
    alt found and still valid
        B->>B: alert → expired (reason recorded); no re-notification
        B-->>D: 202 {duplicate: false}
    else already expired / orphan / stale
        B-->>D: 200 {duplicate: true} (orphan stored for audit only)
    end
    B-->>M: SSE match_expired {match_event_id, expiry_reason}
    Note over B: No match_expired? Fresh heartbeat with a different active_event_id<br/>closes it (heartbeat_absent); otherwise the 300 s validity cap closes it.
```

### 8.4 Heartbeat, offline queue, and reconnect

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    loop every 30 s ± jitter
        D->>B: POST /v1/devices/heartbeat {detector_session_id, state, active_event_id}
        B-->>D: 204 {server_time}
    end
    Note over D: Backend unreachable → keep detecting;<br/>append to bounded local outbox (100, 24 h)
    D->>D: match_found / match_expired queued (Idempotency-Key + sequence_number persisted)
    Note over D: Backoff 1→60 s; heartbeat paused
    D->>B: POST /v1/devices/heartbeat (reconnect)
    B-->>D: 204
    loop flush outbox in sequence_number order
        D->>B: POST /v1/devices/events (same Idempotency-Key)
        B-->>D: 202 | 200 duplicate | 409 stale_event (found >300 s old: discard)
    end
```

### 8.5 Refresh and reuse detection

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    D->>B: POST /v1/devices/refresh {refresh_token}
    B->>B: hash → lookup; rotated/revoked ⇒ revoke whole family, 401
    B->>B: revoke presented token; mint new access (15 min) + refresh
    B-->>D: {access_token, refresh_token, expires_in}
```

### 8.6 FCM background wake-up (M4)

```mermaid
sequenceDiagram
    autonumber
    participant B as Backend (dispatcher)
    participant F as FCM
    participant M as Android app (background/killed)
    B->>F: data-only message {match_event_id, event_type} ttl = remaining validity
    F-->>M: wake-up (locked screen, generic channel title)
    M->>B: GET /v1/match-alerts/current (session)
    alt still valid
        M->>M: show in-app alert; tap → /match-alerts (no Accept action)
    else expired
        M->>M: drop silently
    end
```

---

## 9. Security threat model

| # | Threat | Mitigation |
|---|---|---|
| T1 | Pairing-code theft (photograph/shared within 5 min) | 128-bit QR secret / 60-bit typed code, 5-min TTL, atomic single-use consume, 3-failure burn, owner confirmation gate, pending-device visibility, instant revocation. Code is never the credential. |
| T2 | Device-token theft | Proven keystore storage only (§3.3); hashed at rest; rotation with reuse → family revocation; 15-min access tokens; 30-day idle / 90-day absolute expiry; owner-visible device list. |
| T3 | Cross-account injection | Identity only from `token → device → user_id`; body-supplied IDs rejected/ignored; mismatch → `404`; account switching never transfers devices (§3.4). |
| T4 | Event replay / forgery | `Idempotency-Key` + `dedup_keys` (30 d); token-bound ingestion; ±60 s future / 300 s stale-found window; per-session `sequence_number` + monotonic ordering; expired events only transition an accepted found event for the same device. |
| T5 | Flood / notification spam | One valid alert per device; per-device rate limits; strict schema/confidence validation; outbox dead-letter after 5 attempts. |
| T6 | Man-in-the-middle | HTTPS only (Capacitor already rejects cleartext/non-HTTPS bases); tokens never in query strings; pairing over HTTPS only. |
| T7 | Privacy / anti-cheat exposure | By contract only numeric scores and frame size leave the PC. No screenshots, templates, frames, OCR text, memory, or input. User-authorised OS screen capture only. |
| T8 | Backend compromise | Only SHA-256 hashes of codes, enrollment tokens, device tokens, and (unchanged) session tokens are stored. Provider/FCM credentials are environment-only. |
| T9 | FACEIT "ready" mistaken for a native prompt | Kept separate end-to-end (`detector:<match_event_id>` vs FACEIT `event_id`); `matchCompanion` stays `unsupported`. |
| T10 | Availability | SSE capped at 2 connections/user (oldest evicted), 15 s keep-alive; heartbeat is one indexed `UPDATE`; flag-off rollback. |
| T11 | FCM token theft / misuse | Tokens stored hashed; payload carries only `match_event_id`; app re-validates from the durable API; `UNREGISTERED` revokes immediately. |

Residual risks accepted: restart ambiguity U-1 (§4.4), single-process SSE
fan-out (D-7), unproven real-game detection accuracy until M0's owner
validation passes.

---

## 10. Owner decisions (none marked approved)

Status of every decision: **UNRESOLVED — not owner-approved.** Implementation
of a milestone may proceed only when its blocking decisions are resolved.

| ID | Question | Options | Recommended | Reasoning | Risks if wrong | Blocks |
|---|---|---|---|---|---|---|
| D-1 | Foreground transport: SSE or WebSocket? | A) SSE · B) WebSocket | **A — SSE** | Cookie auth, no new dependency, auto-reconnect; no two-way channel exists to justify WS. | Fan-out complexity if WS chosen later — mitigated: durable API is the source of truth either way. | No — rationale recorded. |
| D-2 | Push vendor and production gate: is FCM required before "production-ready"? | A) FCM required (M4 gate) · B) SSE-only is production-ready · C) APNs first | **A — FCM required** | Background/locked-screen alerts are the core use case; SSE cannot reach a killed app. APNs has no iOS build. | Delay to production readiness until Firebase provisioning is done — accepted; M3 is explicitly foreground-only. | **Yes — M4 / production readiness.** |
| D-3 | Token and TTL lifetimes: pairing 5 min, access 15 min, refresh 30 d idle / 90 d absolute, alert validity 300 s? | A) As recommended · B) Longer (e.g. 24 h access, 1 y refresh) · C) Shorter (5 min access, 7 d refresh) | **A** | Mirrors existing 5-min `login_states` / 7-day sessions; short access limits theft window; 300 s mirrors the detector's own staleness bound. | Too short → more refresh traffic; too long → longer theft window. All values are environment-tunable. | **Yes — M1 (token lifetimes), M2 (validity).** |
| D-4 | Detector restart re-emitting a prompt within 30 s of an expired alert: duplicate or new? | A) Accept as new, flag `possible_resume` · B) Suppress 30 s server-side regardless | **A** | B would swallow genuinely new matches; the detector's own cooldown already covers the common case. | Occasional duplicate display (never a duplicate notification). | **Yes — M2 acceptance criteria.** |
| D-5 | Pairing UX: QR-only, typed code, or both? | A) QR primary + 12-char typed fallback · B) QR only · C) 6-digit code | **A** | QR gives 128-bit entropy; typed fallback keeps a phone-less path at ~60 bits with a 3-attempt burn. 6-digit codes (~20 bits) are brute-forceable despite rate limits. | Typed path is weaker than QR — mitigated by confirmation gate. | **Yes — M1.** |
| D-6 | Credential storage: which platforms, and what until keystores are proven? | A) Windows DPAPI + Linux Secret Service first; ephemeral-only until proven · B) Plaintext `0600` file · C) macOS Keychain first | **A** | Matches PR #16 CI platforms; B is a known-weak fallback that must not be normalised. | Linux Secret Service availability varies by desktop — ephemeral mode is the safe degradation. | **Yes — M0/M1.** |
| D-7 | Deployment topology: single-process SSE fan-out, or broker from the start? | A) Single process (current `compose.yaml`) · B) Redis pub/sub from day one | **A** | Current deployment is single-worker; broker adds an operational dependency with no current need. | Scaling past one worker needs a broker later — revisit at M5 load test. | **Yes — M3.** |
| D-8 | Pairing from a native Capacitor app, or web session only? | A) Web (Steam-session) pairing only in M1–M3 · B) Native pairing via one-use PKCE exchange | **A** | Native Steam login is already documented as pending (`docs/ANDROID.md`); cookie auth works from the WebView. | Mobile pairing UI waits for a native-login decision — accepted for M1–M3. | **Yes — M1 (scope), M4 (enrollment UX).** |
| D-9 | Retention: `dedup_keys` 30 days, `match_events` 90 days? | A) 30 d / 90 d · B) 7 d / 30 d · C) Indefinite | **A** | Dedup must outlive any plausible retry window; retention serves audit without affecting validity. | Storage growth — bounded by the 30 s sweep and daily volume (≤ dozens of events/device). | **Yes — M2.** |
| D-10 | Alert validity: hard 300 s cap, or heartbeat-extended? | A) Hard cap + heartbeat freshness (earliest failure wins) · B) Extend while heartbeat confirms activity | **A** | B could keep an alert "active" indefinitely if a prompt is never expired; A is bounded, predictable, and never displays stale state as active. | A genuine prompt visible >300 s is shown as expired (detector itself expires it at 300 s) — consistent. | **Yes — M2.** |

---

## 11. Testing strategy

**Isolation rules:** synthetic events only — stub capture frames and
synthetic HTTP payloads. No real game, no real Steam/FACEIT calls, no
shared production data. PostgreSQL tests use ephemeral databases created
and dropped by the test (existing `PG_TEST_DATABASE_URL` pattern); SQLite
for local runs. Detector tests use only the `stub` backend. The feature
flag is on only in the integration environment.

**Unit / backend tests (`backend/tests/`):** pairing (concurrent
double-redeem → exactly one winner; expired/reused → `410`; unconfirmed
device cannot ingest; confirmation by another user → `404`); device auth
(access expiry, rotation, **reuse revokes family**, idle/absolute expiry,
revoked → `401`, CSRF on session writes, ownership on every device route,
account-switch and cross-account isolation); ingestion (strict schema,
extra-field rejection, confidence range, future `422`, stale-found `409`,
late-expired acceptance, sequence duplicate/`409` ordering, monotonic
decrease, orphan-then-found suppression, active-guard coalescing, new
found after accepted expired, restart-session resume, multi-device
independence, server TTL + heartbeat-absence closure, effective-status
read-time expiry); heartbeat (89/90 s, 299/300 s boundaries; no event
rows); delivery (atomic event+notification+outbox write; dead-letter
after 5 attempts; SSE de-duplication). Migration: `upgrade → downgrade
base → upgrade` on SQLite and PostgreSQL; seeded-data preservation;
single-head assertion; OpenAPI contract regenerated and asserted.

**Detector-side tests (`tools/cs2-match-detector/tests/`, after merge):**
wall-clock stamping against a fake clock; sequence monotonicity;
`session_id` propagation; `match_expired` emission; offline outbox FIFO
flush with persisted idempotency keys across a simulated restart;
backoff schedule; stale-drop on flush; credential-store round-trip against
a fake keystore backend (and refusal to persist when no keystore exists).

**Integration tests (CI):** full HTTP flow against a real backend +
ephemeral PostgreSQL: pair → confirm → refresh → heartbeat →
`match_found` → assert `202`, durable `GET /v1/match-alerts/current`, and
SSE frame; replay → `200 duplicate` with no second notification; then
`match_expired` and assert closure. A second device for the same user and
a device for a different user prove isolation. M4 adds an emulator/device
FCM test (permission grant/deny, token rotation, background delivery,
expired-push drop) — not runnable in this sandbox, required at the M4 gate.

**Frontend tests (after M3, no UI redesign):** SSE client unit tests
(reconnect, `Last-Event-ID` resume, de-duplication) with mocked streams;
existing Playwright suite must remain green.

---

## 12. Implementation milestones

All milestones preserve Steam OpenID and FACEIT behaviour, keep
`matchCompanion` at `unsupported` / `canAccept: false`, and are gated by
the feature flag. Expected file lists are plans, re-verified against
merged `main` at each milestone start.

### M0 — Contracts and architecture foundation

- **Scope:** PR #16 merged + owner real-game validation; detector emits the
  §4.2 contract (wall clock, `sequence_number`, `session_id`,
  `match_expired`), local offline outbox, credential-store abstraction
  with proven Windows DPAPI + Linux Secret Service (or ephemeral mode).
  Backend work is limited to contract fixtures/tests — no production routes.
- **Dependencies:** PR #16 merge (head `ff7ce91…`); owner validation.
- **Expected changed files:** `tools/cs2-match-detector/detector/{events,
  detector_loop,config}.py`, new `detector/{transport,credential_store,
  outbox}.py`, `tools/cs2-match-detector/tests/test_contract_*.py`,
  `backend/tests/fixtures/detector_events.py` (synthetic fixtures only).
- **Security:** no credential persisted without a proven keystore; no
  screen content in any emitted field.
- **Tests:** detector contract tests (fake clock, stub backend only).
- **Acceptance:** PR #16 merged; detector CI green on Ubuntu + Windows; a
  synthetic replay emits schema-v1 events with wall-clock timestamps,
  monotonic sequences, and attached session IDs.

### M1 — Device registration, pairing and authentication

- **Scope:** Alembic `0004`; pairing challenges, claim, confirm, device
  CRUD, refresh rotation with reuse detection, per-device rate limits,
  feature flag.
- **Dependencies:** M0; D-3, D-5, D-6, D-8 resolved.
- **Expected changed files:** `backend/alembic/versions/0004_detector_devices.py`,
  `backend/app/models/database.py` (new models only),
  `backend/app/api/devices.py`, `backend/app/services/detector/{pairing,
  tokens}.py`, `backend/app/api/security.py` (device-auth dependency only),
  `backend/app/core/config.py`, `backend/app/main.py` (router registration
  only), `backend/tests/test_devices_*.py`.
- **Security:** atomic single-use consumption; hash-only storage; owner
  scoping on every route; account-switch isolation tests.
- **Tests:** pairing/auth suites on SQLite and PostgreSQL (§11).
- **Acceptance:** `pytest -q` green; OpenAPI contract updated; flag off →
  all new routes `404` and existing tests untouched.

### M2 — Event ingestion and lifecycle

- **Scope:** Alembic `0005`; `POST /v1/devices/events`, heartbeat,
  `GET /v1/match-alerts*`, `dedup_keys`, expiry sweep + retention cleanup,
  in-app `Notification` integration, outbox writer (SSE drain in M3).
- **Dependencies:** M1; D-3, D-4, D-9, D-10 resolved.
- **Expected changed files:** `backend/alembic/versions/0005_detector_events.py`,
  `backend/app/api/detector_events.py`,
  `backend/app/services/detector/{ingestion,dedup,heartbeat,sweep}.py`,
  `backend/app/workers/sweep.py` (or extension of `sync.py` — decided at
  implementation), `backend/tests/test_detector_events_*.py`.
- **Security:** full §4.3 validation order; stale rejection; per-device
  dedup scope; no event accepted from a revoked or unconfirmed device.
- **Tests:** dedup matrix, ordering, freshness, and lifecycle suites (§11).
- **Acceptance:** synthetic `match_found` → exactly one durable alert and
  one notification; replay → `200 duplicate`; lost expiry closed by
  heartbeat absence or 300 s cap; effective status never returns `active`
  after `valid_until`.

### M3 — Foreground mobile delivery

- **Scope:** `GET /v1/events/stream` SSE fan-out (single-process registry),
  `Last-Event-ID` resume, client de-duplication, focus polling fallback,
  shared types/client additions. No visual UI changes.
- **Dependencies:** M2; D-7 resolved.
- **Expected changed files:** `backend/app/api/stream.py`,
  `packages/types/index.ts`, `packages/api-client/index.ts`,
  `apps/mobile/app/composables/useMatchStream.ts`,
  `apps/mobile/app/stores/companion.ts` (stream wiring only),
  `backend/tests/test_sse_*.py`, frontend unit tests.
- **Security:** session-cookie authentication only; connection cap per user;
  no data beyond the alert payload.
- **Tests:** SSE unit/integration tests; Playwright suite green.
- **Acceptance:** detection → SSE frame → durable alert within 2 s on
  loopback; forced drop + reconnect replays without duplicates. **Still
  not production-ready** (foreground only).

### M4 — Android push notifications (FCM)

- **Scope:** Alembic `0006`; Firebase provisioning, `@capacitor/push-notifications`,
  channel + Android 13+ runtime permission, enrollment/rotation/revocation,
  HTTP v1 dispatcher, `delivery_log`, `capabilities.push` gating.
- **Dependencies:** M3; D-2, D-8 resolved; Firebase project and
  `google-services.json` supplied from the secret store.
- **Expected changed files:** `backend/alembic/versions/0006_push_devices.py`,
  `backend/app/api/push.py`, `backend/app/services/detector/push.py`,
  `apps/mobile/package.json`, `apps/mobile/app/plugins/push.client.ts`,
  `apps/mobile/android/` (via `cap sync` only — no hand-edits to generated
  files), `backend/tests/test_push_*.py`.
- **Security:** data-only payloads (`match_event_id` only); hashed tokens;
  validity re-check before display; `UNREGISTERED` revocation.
- **Tests:** backend push suites with a mocked FCM client; emulator/device
  test for permission, rotation, background, and expired-push handling.
- **Acceptance:** backgrounded/killed app receives a wake-up and fetches
  the alert; denied permission degrades to SSE-only with an explanation;
  `capabilities.push` flips only after staging verification. **This is
  the production-readiness gate for delivery.**

### M5 — End-to-end integration and production hardening

- **Scope:** end-to-end synthetic pipeline test (detector stub → backend →
  SSE + FCM), per-device rate-limit hardening, observability (pairing,
  dedup hits, outbox depth, SSE connections), runbooks, retention
  verification, single-worker load test, final security review against §9.
- **Dependencies:** M0–M4; D-7 re-verified at load-test time.
- **Expected changed files:** `backend/tests/test_end_to_end_detector.py`,
  `tests/e2e/` additions, `docs/OPERATIONS_DETECTOR.md` (new),
  `docs/MATCH_BACKEND_INTEGRATION_PLAN.md` (status update only).
- **Security:** secret-leak test via the existing real-socket Uvicorn
  pattern extended to device/push routes.
- **Tests:** E2E integration suite; load test at 2× expected single-user
  load (p95 ingestion < 500 ms); flag-off rollback demonstration.
- **Acceptance:** all prior gates green; rollback demonstrated by flag-off
  with no data loss; owner sign-off required before any production deploy.

---

## 13. Dependencies on PR #16

| Dependency | Why it blocks 02-B | Status |
|---|---|---|
| PR #16 merge (head `ff7ce9101ea29d7f47c039dd8f26a71094e6a079`) | The detector does not exist in the base commit; M0's detector changes have no base until it merges. | OPEN / DRAFT, unmerged. |
| Owner real-game validation | Detection accuracy is unproven; thresholds and the 300 s staleness bound cannot be calibrated without it. | Pending (owner-only). |
| `MatchEvent` contract gaps (§1.5) | Wall clock, sequence, session-on-event, `match_expired` are required by §4.2. | To be added in M0, after merge. |
| Detector CI (Ubuntu + Windows, `detector.yml`) | Guards the M0 changes on both target platforms. | Present in PR #16. |

If PR #16 is not merged, Phase 02-B implementation is blocked; this plan
itself does not require the merge. No work in this phase modifies PR #16's
branch.

---

## 14. Constraint compliance

- PR #16: not merged, detector branch not modified. ✓
- Remote match acceptance: not implemented, not designed here; capability
  stays `unsupported`. ✓
- Game input, memory access, anti-cheat bypass: none, in detector or
  backend. ✓
- Fabricated production data / demo mode: none; tests use synthetic events
  in isolated environments. ✓
- Steam OpenID and FACEIT functionality: untouched; new code is additive
  behind a default-off flag. ✓
- Existing UI: not modified (planning only). ✓
- Merge into `main`: not performed. ✓
- New dependencies: none required for M1–M3; the push plugin is evaluated
  in M4. ✓

---

## 15. M2 implementation record (event ingestion)

Implemented per owner authorization on the M2 session branch (draft PR
targeting `main`; not merged). Verified base:
`c2dd4506783dbdc9426ff78303b2a4d65dea212c` (= `origin/main`, Alembic
head `0004` — re-verified at M2 start; no open PR adds a migration:
#16 detector-only, #17/#15 touch `main.py`/`config.py` only, #19
frontend-only). PR #16 was inspected read-only: its
`MatchEvent(event_id=match_found_{monotonic_ms}_{counter}, type,
confidence, …, started_at/last_seen_at/expired_at monotonic floats)`
maps onto the §4.2 envelope exactly as §1.5/§4.2 describe; M0 detector
changes remain pending that PR's merge. The M1 status follow-up commit
`d49ed72…` (docs-only, unmerged) was incorporated into the header above
without cherry-picking.

**Endpoints** (all `404` while `DETECTOR_INGESTION_ENABLED=false`;
device routes also require `DETECTOR_DEVICES_ENABLED=true` via the
shared M1 token validation in `tokens.authenticate_device_token`):

| Route | Auth | Notes |
|---|---|---|
| `POST /v1/devices/events` | device bearer | `match_found`/`match_expired`; `Idempotency-Key` required; 16 KiB; 10/min/device. `202` new, `200` duplicate. |
| `POST /v1/devices/sessions` | device bearer | Register a detector session; returns server-issued `session_generation` (idempotent; 10/min/device). Required before heartbeating (see completion addendum #12). |
| `POST /v1/devices/heartbeat` | device bearer | 30 s cadence; 4 KiB; ~4/min/device; schema v2 (`heartbeat_sequence` + `session_generation`); returns `server_time` + derived presence. |
| `GET /v1/match-alerts/current` | Steam session | Effectively-active alerts (`current` + `active[]`). |
| `GET /v1/match-alerts` | Steam session | Bounded history (`status`, `limit`, `offset`; newest first). |
| `GET /v1/match-alerts/{match_event_id}` | Steam session | Owner-scoped (`404` cross-account). |
| `GET /v1/devices/presence` | Steam session | Per-device derived presence + active alert. |

**Contract resolutions** (ambiguities fixed explicitly, covered by tests):

1. *Heartbeat is the third event type, on its own endpoint.* §4.2's
   `event_type` stays `match_found | match_expired`; `heartbeat` uses
   `POST /v1/devices/heartbeat` with the `HeartbeatV1` shape (§5.1).
   `event_type: "heartbeat"` on `/v1/devices/events` → `422`.
2. *Exact-replay dedup precedes freshness/ordering.* A byte-identical
   replay (same `Idempotency-Key` or same `(device, session, kind,
   event_id)` with equal canonical payload hash) returns `200
   duplicate` at any age inside retention, so network retries can never
   turn into `409 stale_event`. Freshness (future >60 s → `422`;
   found >300 s → `409`; expired >24 h → `409`) applies to genuinely
   new events only. Same key/identity with a *different* payload →
   `409`, except a further expiry envelope for an already-closed match,
   which is a safe `200` duplicate (first closure wins).
3. *Ordering exceptions cannot resurrect.* `sequence_number` must
   advance per `(device, detector_session)` for new alerts; gaps OK;
   `== last` → `409`; `< last` → `409` **except** (a) a late
   `match_expired` closing a known still-closable found, and (b) a
   `match_found` whose expiry was already stored as orphan (inserted
   already-`expired`, no notification). Monotonic timestamps are only
   compared within a session (or against the found they expire).
4. *120 s actionable vs 300 s ceiling.* `valid_until = occurred + 120 s`
   (merged M0 policy default) gates actionability; `occurred + 300 s`
   is the absolute ceiling after which nothing reads active. Both are
   recomputed at read time; the sweep persists only `server_timeout`
   (ceiling) and `heartbeat_absent` closures.
5. *Correlation is session-scoped for expiry* (revised in the M2
   security review): a `match_expired` closes only a `match_found`
   from the **same** `detector_session_id`. The detector emits expiry
   in the session that detected the prompt (its shutdown expiry fires
   in-process before any restart), and event IDs can collide across
   sessions after a counter reset, so device-wide correlation could
   let one session's expiry close another session's match. A
   cross-session expiry is stored as an orphan (audit only) and closes
   nothing. Found identity is likewise
   `(device_id, detector_session_id, event_id)` (partial unique index).
   Superseded (ended) sessions additionally cannot create new alerts
   (`409 stale_session`): neither can delayed pre-restart traffic from
   a never-seen session while another session's heartbeat is fresh.
   Coalescing and same-session closure from an ended session remain
   allowed because neither can resurrect or duplicate an alert.
6. *Heartbeat staleness:* `frames_processed` regression → `409`
   (no state change); equal counts are idempotent liveness, but equal
   counts with a *different* snapshot are a conflicting replay (`409`)
   *(liveness half revised by the Final Gate addendum #7 below)*.
   Beats from superseded sessions → `409 stale_session` (no liveness
   extension, no closure). Beats without `frames_processed` carry no
   ordering evidence: once a session has a frames baseline they are
   liveness-only (no snapshot overwrite, no closure). A running
   heartbeat reporting a different/no `active_event_id` closes
   stored-active alerts (`heartbeat_absent`); paused heartbeats never
   close alerts. Presence is server-receipt derived (`online` <90 s,
   `degraded` <300 s, else `offline`; revoked devices never online;
   a heartbeat is inferred freshness -- only the detector's own
   `match_found` confirms prompt presence).

**Schema (revision `0005`, additive; `0004` untouched):**
`detector_sessions` (per-session sequence/monotonic/heartbeat state,
`UNIQUE(device_id, detector_session_id)`), `match_events` (found =
alert; partial unique indexes per kind; `payload_hash` retained for
post-dedup-TTL replay recognition; check constraints), `dedup_keys`
(`UNIQUE(device_id, key_type, key_value)`, 30 d `expires_at`).
`delivery_outbox` is **deferred to M3**: §7.1's reservation is
renumbered (M3 takes the next revision; push follows). One in-app
`Notification` (`detector:<match_event_id>`) is written in the same
transaction as a genuinely new found; duplicates/coalesced/orphaned
found arrivals never notify. Retention runs opportunistically on the
ingestion/heartbeat hot paths (dedup >30 d, events >90 d deleted);
inside the window a purged dedup row still cannot resurrect an alert
(event-row payload hash recognises the replay; beyond 90 d freshness
rejects it).

**Concurrency:** PostgreSQL `SELECT … FOR UPDATE` on device → session
rows (bounded `lock_timeout`); SQLite `BEGIN IMMEDIATE`; unique
constraints as backstop with deterministic loser handling (duplicate /
conflict). Exactly one creator commits per (device, session, event).

**Verification (synthetic fixtures only; no Windows/CS2):** backend
suite + PostgreSQL suite green locally (see PR description for exact
commands/counts); `alembic heads` = `0005`; upgrade from empty and from
`0004`, downgrade/re-upgrade on SQLite **and** PostgreSQL (CI + local
ephemeral PG); frontend unit/typecheck/lint/build unaffected (no
frontend changes). Known limitations: in-process per-device rate
buckets (single worker, as today); read endpoints sweep-persist on GET (bounded stored-active set);
no SSE/push (M3/M4); detector-side M0 items (outbox, keystore,
real-game validation) remain blocked on PR #16 + owner hardware.

**Focused Final Gate addendum (post-review; revises #5/#6):**

7. *Heartbeat freshness is generation-based* (revises #6). Receipt
   times (`Device.last_heartbeat_at`, session snapshot receipt) advance
   only on a new `frames_processed` generation or a paused beat. An
   exact retransmission of an already-seen generation (equal count,
   identical snapshot — with or without a fresh `Idempotency-Key`,
   which the heartbeat route does not use) is accepted `200` but
   refreshes nothing, closes nothing, and cannot keep a disconnected
   detector online or revive a stale alert (probe-confirmed defect:
   pre-fix, replaying the last beat after receipts aged 100 s restored
   `actionable`). Paused beats are the explicit exception: a paused
   detector's counter is static by definition, so paused beats keep
   refreshing receipts as before. Residual ambiguity, accepted: an
   exact *paused* retransmission is indistinguishable from a genuine
   paused beat with schema-v1 fields; it requires a valid device
   token, paused beats never close alerts, and alert
   validity/ceiling still bound actionability independently.
   Frames-less running beats refresh only on first sight when no
   frames baseline exists; with a baseline they refresh nothing.
   Conflicting-snapshot detection at equal counts applies between two
   running beats (pause/resume transitions apply normally).
8. *Only heartbeats establish/supersede sessions* (extends #5). Event
   first-sight never ends other sessions (`ensure_session(...,
   supersede_existing=False)` on the ingestion path): events are
   queued and flushed late by design, and a delayed never-seen
   session's event previously ended the live session row when it
   coalesced, bricking the running detector's heartbeats with `409
   stale_session` (probe-confirmed defect). A legitimate restart
   establishes its session immediately via its first heartbeat (even
   while the previous session's receipt is fresh); delayed
   pre-restart *events* from a never-seen session still cannot create
   alerts while another session's heartbeat is fresh (`409`), and
   coalescing into a live alert / recording an already-expired found
   remain allowed for outbox flushes because neither can close or
   resurrect an alert. Heartbeat first-sight supersession remains
   trusted-as-restart: the contract cannot distinguish a genuine
   restart beat from a first-ever beat delivered late after a restart
   (documented residual ambiguity; heartbeats are never queued by the
   client, so under the flush contract below first-sight heartbeat =
   restart).
9. *Replay traffic is bounded per device* (extends #2). Exact event
   replays draw from a separate 120/min/device replay bucket instead
   of the 10/min new-event bucket: lost-response retries can never
   starve a later legitimate `match_expired`, while each replay still
   costs authentication plus locked-transaction revalidation under a
   hard per-device bound independent of source IP (the global
   120/min/IP middleware limiter remains as backstop). Pre-fix,
   replays were bounded only by that shared IP limiter.

**Desktop client flush-order contract (binding for the M3 client):**

1. On (re)connect/restart, send a fresh heartbeat for the *current*
   `detector_session_id` **before** flushing queued events. The
   heartbeat establishes the session server-side; events sent first
   from a new session are rejected `409 stale_session` while the
   previous session's heartbeat is fresh, and the client must then
   heartbeat and retry.
2. Heartbeats are never queued for later replay; each beat is sent
   live with a strictly advancing `frames_processed` while running.
3. Queued events flush after the establishing heartbeat, in sequence
   order, each with its original `Idempotency-Key` (exact replays are
   safe `200` duplicates inside retention).
4. Include `frames_processed` in every running heartbeat; a beat
   without it proves liveness only on first sight (no baseline) and
   cannot sustain presence afterwards.

**Gate verification:** backend SQLite suite 239 passed, 16 skipped
(all PG-gated); real-PostgreSQL suite (`PG_TEST_DATABASE_URL` +
`SEEDED_PG_DATABASE_URL`, ephemeral local server) 255 passed,
0 skipped, including migration `0005` roundtrips and the seeded-data
upgrade tests; OpenAPI contract test green against the committed
snapshot; frontend typecheck/lint/test (24)/build green locally
(node 22; CI node 24 authoritative). Six targeted gate regressions in
`test_detector_ingestion.py` cover #7–#9 above. M3 not started; PR
#16 untouched; no merge.

**Targeted Completion addendum (F1–F3; extends #2/#5/#7–#9):**

10. *Notifications require confirmed presence at creation* (F1). A
    genuinely new `match_found` writes its audit row as before, but
    the in-app `Notification` is created only when the arrival is
    inside the 120 s actionable validity window **and** the device's
    latest heartbeat is fresh (<=90 s), `running`, and from the
    event's own session (`_presence_confirmed`). Validity-elapsed
    arrivals (120–300 s) and arrivals with missing/stale/paused/
    mismatched heartbeat evidence are retained as audit records with
    **no** fresh Match Found notification. Probe-confirmed pre-fix
    defect: a 150 s-old found created a notification while reading
    `actionable: false` (`validity_elapsed`). Historical notifications
    are never rewritten; no countdown is exposed.
11. *Heartbeat schema v2: sequence + generation* (F2; supersedes the
    paused ambiguity accepted in #7). Every beat carries
    `heartbeat_sequence` (strictly increasing per session) and
    `session_generation`. Sequence-new beats apply their snapshot and
    refresh receipts; `sequence <= last` is an accepted no-op for
    running **and** paused beats — identical paused retransmissions
    no longer extend freshness, while genuine new paused beats (fresh
    sequences) still refresh connectivity (never detection; paused
    beats never close alerts). Frames-less beats are ordered by
    sequence like any other beat; equal-frames snapshot conflicts are
    subsumed by sequencing (newer sequence wins, same-sequence copies
    no-op); `frames_processed` regression on a sequence-new beat still
    `409`s. Schema-v1 heartbeats are rejected (`422`).
12. *Session registration and establishment* (F3; extends #8 without
    relying on client promises). `POST /v1/devices/sessions` (device
    bearer, 10/min/device) idempotently assigns the device's next
    `session_generation`; migration `0006` adds `session_generation`
    (partial-unique per device) and `heartbeat_sequence_last` to
    `detector_sessions` (`0004`/`0005` untouched). Only the current
    (highest) generation's beats are accepted: unregistered sessions
    `409 session_not_registered`; generation mismatch (beat or event
    claim) `409 stale_session`; older-generation beats `409` once a
    newer generation registers. The first accepted beat from the
    current generation ends all predecessors — including
    NULL-generation rows previously created by event ingestion — so
    delayed first-seen traffic cannot supersede a newer established
    session, and ended sessions can neither re-register nor beat.
    Event envelopes may claim `session_generation` (optional additive
    v1 field); absence remains guarded by the freshest-heartbeat rule
    from #5. Probe-confirmed pre-fix defects: a delayed never-seen
    heartbeat ended the live session (its next beat `409`), and an
    event-created row's first heartbeat left two live sessions.

**Completion verification:** backend SQLite suite 256 passed,
16 skipped (PG-gated); real-PostgreSQL suite 272 passed, 0 skipped
(`PG_TEST_DATABASE_URL` + `SEEDED_PG_DATABASE_URL`, ephemeral local
server; includes concurrency races and migration `0005`/`0006`
roundtrips on SQLite and PostgreSQL); OpenAPI snapshot regenerated
(new sessions path; heartbeat/event bodies are raw-Request parsed, so
no component-schema change); frontend typecheck/lint/test (24)/build
green locally (node 22; CI node 24 + Playwright authoritative). 17
new targeted regressions (F1 x5, F2 x3, F3 x8, contracts x1) plus
v2-semantics rewrites of the frames-less/equal-frames tests.
Contract changes: `HeartbeatV1` -> `HeartbeatV2` (schema_version 2,
+`heartbeat_sequence`, +`session_generation`); `DetectorEventV1`
+optional `session_generation`; new `SessionRegistrationV1` +
`POST /v1/devices/sessions`. Feature flags remain default-off; M3 not
started; PR #16 untouched; no merge.
