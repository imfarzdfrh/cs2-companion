# Match Detector → Backend Integration — Phase 02-B Architecture Plan

- **Status:** Architecture and planning only. **No production functionality is
  implemented by this document.** Implementation requires explicit owner
  approval after this plan is reviewed.
- **Base commit (recorded):** `08256a35f06c90ff5e82dacae5846d40de5ea9e1`
  (`feat(branding): replace legacy marks with new CS2 logo`), `main` at the
  time of writing.
- **Date:** 2026-12-23
- **Previous phase:** PR #16 — Phase 02-A Match Detector POC
  (`arena/bc9acce7-cs2-companion`, head
  `ff7ce9101ea29d7f47c039dd8f26a71094e6a079`, **OPEN / DRAFT, unmerged**).
  This plan was written by inspecting the base commit and reviewing PR #16's
  diff. PR #16 was not merged and its branch was not modified.
- **Scope guardrails (unchanged):** detection and notification only. No remote
  match acceptance, no synthetic game input, no game-memory access, no
  anti-cheat bypass, no fabricated production data or demo mode. Existing
  Steam OpenID and FACEIT behaviour is preserved. No existing UI is modified
  by this phase's planning work. `/v1/capabilities` continues to report
  `matchCompanion.status = "unsupported"` and `canAccept = false`.

---

## 1. Current repository architecture (as inspected)

### 1.1 Topology

| Layer | What exists | Key facts |
|---|---|---|
| Mobile web | `apps/mobile` — Nuxt 4, `ssr: false`, Pinia, Capacitor 8 Android shell (`com.cs2companion.app`) | Phone-first SPA; single client auth state in `stores/companion.ts`; `localStorage` holds only the theme preference. |
| Website | `apps/website` — independent SSR Nuxt build | Marketing/support only; not part of the match pipeline. |
| Backend | `backend/` — FastAPI 0.168, SQLAlchemy 2.0, Alembic, PostgreSQL (production) / SQLite (local/test) | All routes live in one module, `backend/app/main.py` (762 lines). No Redis, no message broker, no background queue beyond `app/workers/sync.py`. |
| Shared | `packages/types`, `packages/api-client`, `packages/config`, `packages/ui` | `createApi` uses cookie credentials + `X-CSRF-Token`; `MatchCompanionStatus` already enumerates `disconnected … expired … unsupported`. |
| Detector | **Not present in the base commit.** It exists only in unmerged PR #16 under `tools/cs2-match-detector/` | See §1.4. |

### 1.2 Authentication — the patterns Phase 02-B must reuse

- **Steam OpenID** (`backend/app/services/steam/auth.py`, routes in `main.py`):
  a short-lived (5 min) login `state` is stored **as a SHA-256 hash** in
  `login_states`, compared with `secrets.compare_digest`, and **atomically
  deleted (consumed) before** provider verification. Expired, forged,
  cancelled, or replayed callbacks never create a session.
- **Browser sessions** (`sessions` table): opaque `secrets.token_urlsafe(40)`
  token, stored only as its SHA-256 hash (primary key), 7-day expiry, per-session
  CSRF token. `backend/app/api/security.py::current_user` requires the
  `HttpOnly cs2_session` cookie, checks expiry, and enforces CSRF on all
  non-GET/HEAD/OPTIONS requests. Logout deletes the server row.
- **FACEIT webhooks** (`/v1/webhooks/faceit`): constant-time shared-secret
  header check, 64 KiB body cap, allowlisted event types only, participant
  resolution server-side from the FACEIT API (never trusting submitted user
  IDs), and deduplication via `UniqueConstraint(user_id, event_id)` on
  `notifications`.

These three idioms — *hash-only storage, atomic single-use consumption,
constant-time comparison, owner-scoped lookups* — are the security baseline
for device pairing and device tokens. No JWT library, OAuth server, or new
auth dependency is introduced.

### 1.3 Data model and API surface today

Tables (Alembic `0001`–`0003`): `users` (unique `steam_id`), `sessions`,
`login_states`, `favorites`, `snapshots` (with per-account `dedupe_key`),
`notifications` (`Unique(user_id, event_id)`). Endpoints: `/health`,
`/v1/capabilities`, Steam login/callback, `/v1/me`, FACEIT link/stats/matches,
catalog, favorites, settings, notifications (read/mark-read), FACEIT webhook.
Rate limiting is a **process-local** per-IP bucket (120 req/min) in the
`guards` middleware; a single worker is assumed throughout (`docs/ARCHITECTURE.md`).
There is **no** WebSocket, SSE, push, device, outbox, or delivery-log code
anywhere in the repository, and `capabilities.push = false`. The "pending
push architecture" sketched in `docs/ARCHITECTURE.md` (enrollment, rotation,
transactional outbox, FCM dispatcher, retry/dead-letter) is explicitly
*not operational* and is reused as the starting point in §6/§8.

### 1.4 The detector as delivered by PR #16 (unmerged)

`tools/cs2-match-detector/` is a standalone Python 3.10+ program
(`mss` / native Wayland portal capture, OpenCV template matching, optional
Tesseract OCR, `psutil` resource reporting). Detection only: no input
synthesis, no memory access, no backend connection, nothing uploaded.

Its event contract, from `detector/events.py` and `detector/detector_loop.py`:

- `MatchEvent`: `event_id = "match_found_{monotonic_ms}_{counter}"`,
  `type = "match_found"`, `confidence`, `template_confidence`,
  `ocr_confidence` (nullable), `location`, `frame_size`, and
  `started_at` / `last_seen_at` / `expired_at` — **all `time.monotonic()`
  floats, not wall-clock timestamps**. `status ∈ {active, expired, invalidated}`.
- `EventProcessor` (defaults in `detector/config.py`): `dedup_window_seconds
  = 30.0`, `disappearance_frames = 3`, `max_event_age_seconds = 300.0`.
  One event per pending prompt: while a prompt is continuously visible it
  never re-emits, including after a max-age expiry (suppression until
  `disappearance_frames` consecutive absent frames), and re-detection after
  a disappearance expiry is suppressed by the **30-second dedup cooldown**.
- `MatchDetector` fires `set_event_callback` / `set_expire_callback` on
  *transitions only*. Loop default 5 FPS; OCR runs only when the template
  fires. `close()` calls `invalidate_all()` and fires a pending expire.
  Events are written only to a local `events.jsonl` when `--log-dir` is set.
- A `session_id` (`uuid.uuid4().hex`) exists, but only for the local
  `[SUMMARY]` / `session-<id>.json` observability output — it is **not**
  part of `MatchEvent`.

**Contract gaps Phase 02-B must close before ingestion can be trustworthy**
(all are detector-side changes, to be made *after* PR #16 merges, not in it):

1. No wall-clock timestamps — monotonic values are meaningless on the
   server and cannot order or expire alerts server-side.
2. No per-session sequence number — the backend cannot detect gaps,
   reordering, or a detector restart reusing the counter.
3. `session_id` is not attached to events.
4. No network transport, credential storage, offline queue, or pairing client.
5. `status = "invalidated"` is reachable only via `invalidate_all()` on
   shutdown; there is no distinct `match_expired` event type — expiry is
   inferred by the loop firing the expire callback on the same object.

PR #16 also carries explicit, unmet validation gates: 95 detector tests pass
(synthetic frames only) and real-game validation (positive/negative/
continuous-prompt/resource tests in
`tools/cs2-match-detector/docs/manual_verification.md`) is **owner-only and
pending**. No real-game evidence exists yet.

---

## 2. Proposed architecture

### 2.1 Principles

1. **Outbound-only desktop.** The detector makes HTTPS requests to the
   backend; the PC opens no inbound port and accepts no remote control.
   This matches the pre-existing design note in
   `docs/MATCH_ACCEPT_FEASIBILITY.md` and keeps the detector usable behind
   NAT/firewalls.
2. **The backend is the system of record.** Detector events are hints, not
   truth. The backend owns pairing, device identity, deduplication, alert
   lifecycle, expiry, and delivery. A restart of the detector, a missed
   expiry, or a replayed payload can never create a second alert or resurrect
   an old one.
3. **Durable first, realtime second.** Every accepted event writes an
   in-app record in the same transaction as the event itself. SSE/push are
   wake-up transports over that record, never the source of truth — the
   mobile client can always recover via `GET /v1/match-alerts`.
4. **Reuse, then extend.** Hash-only tokens, atomic single-use consumption,
   constant-time comparison, owner-scoped lookups, `UniqueConstraint`
   deduplication, and the transactional-outbox sketch from
   `docs/ARCHITECTURE.md`. No new dependency is needed for Milestones 1–3;
   push (Milestone 4) is the only place a vendor SDK would be evaluated.
5. **Feature-flagged, default-off.** `DETECTOR_INGESTION_ENABLED=false`
   (new setting, default off). All new routes return `404` while disabled, so
   Phase 02-B can ship dark behind a flag and be rolled back by flipping it.
   `matchCompanion` capability stays `unsupported` / `canAccept: false`
   until a separate, authorised acceptance integration exists (out of scope).

### 2.2 Components

```
┌──────────────────────────── Gaming PC ────────────────────────────┐
│  Detector (PR #16, +02-B client)                                  │
│   capture → template/OCR → EventProcessor                          │
│   + wall-clock/sequence stamping, offline outbox, OS keystore     │
│   HTTPS POST only: pair / refresh / heartbeat / events            │
└──────────────┬─────────────────────────────────────────────────────┘
               │ TLS 1.2+, Authorization: Bearer <device access token>
┌──────────────▼─────────────────────────────────────────────────────┐
│  FastAPI backend (single process, PostgreSQL)                       │
│   • pairing challenges (session-authenticated, single-use)          │
│   • device auth: rotating refresh → short-lived access tokens     │
│   • ingestion: validate → dedupe → persist (match_events)         │
│   • heartbeat: liveness / device status                            │
│   • expiry sweep (worker interval): server-side alert TTL          │
│   • transactional outbox → SSE fan-out (foreground)                │
│   • existing: Steam OpenID, FACEIT, in-app notifications          │
└──────────────┬─────────────────────────────────────────────────────┘
               │ HTTPS, cookie session
┌──────────────▼─────────────────────────────────────────────────────┐
│  Mobile (Nuxt SPA + Capacitor Android)                             │
│   SSE GET /v1/events/stream (foreground) + durable poll fallback   │
│   GET /v1/match-alerts (source of truth, on resume/reconnect)     │
└─────────────────────────────────────────────────────────────────────┘
        Push (FCM/APNs) — Milestone 4 only, wake-up only, not in 02-B core
```

### 2.3 Transport decisions (summary; full evaluation in §7)

| Path | Decision |
|---|---|
| Detector → backend | **HTTPS REST only** (pair, refresh, heartbeat, events). No WebSocket from the desktop: heartbeats and events are retryable, idempotent POSTs that work through NAT and proxies, and the detector needs no server-initiated channel. |
| Backend → mobile (foreground) | **SSE** (`GET /v1/events/stream`). Cookie-authenticated, auto-reconnecting, no new dependency (Starlette `StreamingResponse`), and honest about the single-process deployment. |
| Backend → mobile (background/killed) | **Push deferred to Milestone 4** (FCM first; APNs when iOS exists). Push carries only an opaque alert ID; the app re-fetches from the durable API. |

---

## 3. Device pairing, authentication, and ownership

### 3.1 Pairing flow (normative)

Pairing is a two-step, owner-confirmed flow modelled on the Steam
`login_states` pattern. A pairing code alone never grants a credential.

1. **Create challenge** — the authenticated browser/mobile session
   (`current_user` + CSRF, as for all writes) calls
   `POST /v1/devices/pairing-challenges` with `{device_name?}`. The server
   generates a 128-bit `secrets.token_urlsafe` secret, stores **only its
   SHA-256 hash**, sets a **5-minute** TTL, and returns the human-readable
   code plus a QR payload (`cs2companion://pair?challenge=<id>&code=<secret>`,
   where `challenge` is a non-secret UUID). One active challenge per user;
   creating a new one supersedes the old. At most 5 challenges/hour/user.
2. **Detector claims** — the detector calls `POST /v1/devices/pair`
   (unauthenticated, HTTPS only) with `{code, device_name, platform,
   detector_version, capture_backend}`. The server hashes the submitted
   code, looks it up, and **atomically consumes it** (conditional
   `DELETE`/`UPDATE … WHERE consumed_at IS NULL`, exactly like
   `steam_callback`'s `rowcount != 1` check) inside one transaction that
   inserts a `pending` device row. A replayed or raced code gets `410`.
   Per-code failures are capped (5 attempts → challenge burned); per-IP
   attempts go through the existing `guards` bucket plus a stricter
   pairing bucket (20 req/min/IP).
3. **Owner confirms** — the pending device appears in `GET /v1/devices`.
   The owner calls `POST /v1/devices/{device_id}/confirm` (session + CSRF).
   Until confirmation the device holds **no credential** and cannot send
   events or heartbeats.
4. **Credential issuance** — on confirmation, the server mints a device
   refresh token (see §3.2) and returns its plaintext **once**, via the
   detector's pending poll `GET /v1/devices/{device_id}/enrollment-status`
   authorised by a single-use, hashed *enrollment token* issued at claim
   time (10-minute TTL). The first poll that observes `confirmed` returns
   the refresh token and marks it issued; subsequent polls return `410`.
   The detector stores the refresh token in the OS keystore (Windows DPAPI,
   Linux Secret Service/libsecret, macOS Keychain) — never in plaintext
   config files. If the detector is not polling when confirmation happens,
   it re-runs claim with a fresh challenge; no credential is ever emailed
   or logged.

Rationale for confirmation over code-only issuance: a photographed or
shoulder-surfed code can claim a device, but cannot make the owner confirm
it, and the owner sees every pending device. The code is treated as a
bearer secret for 5 minutes only.

### 3.2 Device authentication, expiry, and revocation

- **Token model** (mirrors `sessions`): opaque `secrets.token_urlsafe`
  values, stored only as SHA-256 hashes in `device_tokens`.
  - **Access token:** 15-minute TTL, scopes `detector:events`,
    `detector:heartbeat`, `detector:refresh`. Sent as
    `Authorization: Bearer …` (never in a query string).
  - **Refresh token:** rotating. Each use revokes the presented token and
    issues a new access + refresh pair in the same `family_id`. Re-presenting
    a previously rotated token is treated as theft: the **entire family is
    revoked** and a `401` returned (refresh-token-reuse detection, standard
    practice). Absolute lifetime **90 days**, idle lifetime **30 days**
    (no heartbeat/refresh for 30 days → family expires).
- **Ownership enforcement:** every device-scoped handler resolves
  `token → device → user_id` server-side. Request bodies never carry
  `user_id`, `steam_id`, or `device_id` as identity claims; a mismatched
  `device_id` in the path is a `404` (not `403`, to avoid leaking existence).
  Session logout does **not** revoke devices (different trust domain, as in
  the current design); device revocation is explicit.
- **Revocation:** `DELETE /v1/devices/{device_id}` (session + CSRF) sets
  `status = revoked`, deletes all token rows for the device, and marks any
  active alert from that device `expired` with reason `device_revoked`.
  A revoked device's next request gets `401` and the detector must delete
  its stored credentials and require re-pairing. Owner-side listing
  (`GET /v1/devices`) shows only the caller's devices, with status,
  platform, version, `last_seen_at`, and alert count.
- **Clock skew:** ingestion and heartbeat accept client wall-clock within
  ±5 minutes of server time; outside that window → `422` with
  `clock_skew` detail and no state change (detectors must use NTP; the
  response includes `server_time` so the client can correct itself).
- **No bearer tokens in logs.** Existing log hygiene (SQLAlchemy
  `hide_parameters`, access-log redaction) is extended: device tokens,
  pairing codes, and enrollment tokens must never appear in exception
  text, access logs, or the detector's `session.log`.

---

## 4. Event ingestion

### 4.1 Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /v1/devices/events` | Device access token | Ingest one `match_found` or `match_expired` event (§4.2). |
| `POST /v1/devices/heartbeat` | Device access token | Liveness + detector metadata (§5.1). |
| `POST /v1/devices/refresh` | Refresh token | Rotate refresh token, mint access token (§3.2). |

All return `404` while `DETECTOR_INGESTION_ENABLED=false`. Payload cap 16 KiB
(same idiom as the 64 KiB FACEIT webhook cap, sized for this payload).
`Idempotency-Key: <uuid>` header is **required** on `/v1/devices/events`;
missing → `400`. `Content-Type: application/json` only.

### 4.2 Schemas (versioned)

`schema_version: 1`. Unknown fields are rejected (`extra="forbid"`), so a
future detector cannot silently add sensitive fields (screenshot paths,
screen text, memory dumps). Timestamps are ISO-8601 UTC (`…Z`), required.

```jsonc
// match_found — emitted once, on the transition into an active prompt
{
  "schema_version": 1,
  "kind": "match_found",
  "detector_event_id": "match_found_1734512345678_3",   // detector's own ID, opaque
  "detector_session_id": "9f2c…(uuid4 hex, 32 chars)",   // NEW: PR #16 does not attach this yet
  "sequence": 12,                                          // NEW: monotonic per detector_session_id
  "detected_at": "2026-12-23T14:02:11Z",                   // NEW: wall clock at first confirming frame
  "confidence": 0.93,
  "template_confidence": 0.88,
  "ocr_confidence": 0.91,                                  // null if OCR not run/failed
  "frame_size": [1920, 1080],
  "source": { "detector_version": "0.2.0", "capture_backend": "wayland" }
}

// match_expired — emitted once, on disappearance / max-age / shutdown
{
  "schema_version": 1,
  "kind": "match_expired",
  "detector_event_id": "match_found_1734512345678_3",     // refers to the found event
  "detector_session_id": "9f2c…",
  "sequence": 13,
  "detected_at": "2026-12-23T14:02:11Z",                  // original detection (echoed)
  "expired_at": "2026-12-23T14:02:29Z",
  "expiry_reason": "disappearance",                       // disappearance | age | shutdown | invalidated
  "source": { "detector_version": "0.2.0", "capture_backend": "wayland" }
}
```

Mapping from PR #16's `MatchEvent`: `event_id → detector_event_id`,
`started_at` → `detected_at` (wall clock must be captured at the same
moment; the monotonic value is retained locally only), `expired_at` →
`expired_at`, `status` → `kind`/`expiry_reason`. `confidence`,
`template_confidence`, `ocr_confidence`, `frame_size` pass through
unchanged. **No screenshots, template images, raw frames, OCR text, or
screen content are ever transmitted** — only the numeric scores above.
The backend stores the server-assigned `match_event_id` (UUID) as the
authoritative identifier; detector IDs are deduplication keys only.

### 4.3 Acceptance and response rules

- `202 Accepted` on first acceptance, body
  `{match_event_id, status: "accepted", duplicate: false, server_time}`.
- `200 OK` with `{duplicate: true}` on idempotent replays (see §4.4) —
  same response shape, no state change, no re-notification.
- `401` unknown/expired/revoked token; `422` validation, clock skew,
  `expired_at < detected_at`, `sequence` regression within a session;
  `404` unknown `device_id` in path (ownership-safe); `429` with
  `Retry-After` when throttled.
- An `match_expired` whose `detector_event_id` has no accepted
  `match_found` for that device is stored as an `orphan` (audit only, no
  notification, no alert transition). An expired event never creates an
  alert. A late `match_expired` for an already server-expired alert is a
  `200 duplicate`.

### 4.4 Idempotency, replay protection, and "genuinely new" detection

Three independent layers, in order of evaluation:

1. **Exact replay (transport level).** Unique
   `(device_id, idempotency_key)` and unique
   `(device_id, detector_session_id, detector_event_id)` for `match_found`.
   A byte-for-byte or same-key resend (crash, retry, offline-queue flush)
   is a duplicate. `Idempotency-Key` is generated by the detector per
   logical event and persisted with it in the offline outbox, so a flush
   after restart replays safely.
2. **Active-alert guard (lifecycle level).** At most one `active` alert per
   device. A `match_found` arriving while an alert from the same device is
   still active is coalesced: it updates `last_seen_at`/confidence of the
   existing alert and returns `200 duplicate`, regardless of whether the
   detector assigned a new ID. This is the backstop for detector restarts
   (new `detector_session_id`, counter reset) re-detecting a prompt that is
   still on screen — the case the detector's own suppression cannot cover.
3. **30-second detector cooldown (detector level, understood by the
   backend).** `EventProcessor` suppresses re-emission for 30 s after a
   disappearance expiry and indefinitely while a prompt remains visible
   after max-age expiry. Consequences the backend must respect:
   - A re-appearance within 30 s of an expiry is **by construction** the
     same prompt, and the detector will not send it — the backend must not
     treat "no new event" as "prompt gone" (the mobile alert stays until
     the detector's expiry or the server TTL, §5.3).
   - A `match_found` that arrives **after** an accepted `match_expired`
     for the same session, with `detected_at` more than 30 s after the
     previous `detected_at`, is a genuinely new prompt and is accepted
     normally.
   - A new `detector_session_id` (detector restart) breaks the cooldown
     guarantee: if the new `detected_at` is within 30 s of the previous
     alert's `detected_at` and the previous alert was not expired, layer 2
     coalesces it; if the previous alert *was* expired, it is accepted as
     new but flagged `possible_resume: true` for observability. This
     residual ambiguity is an accepted risk (see §10, D-4): the alternative
     — a blanket server-side 30 s suppression — would swallow genuinely new
     matches that arrive quickly after a false prompt.

The server TTL is a fourth safety net: any alert still `active` 300 s
after `detected_at` (mirroring `max_event_age_seconds`) is swept to
`expired` with reason `server_timeout`, even if the detector died mid-prompt.

### 4.5 Event lifecycle

```
detector detects prompt ──▶ match_found ──▶ server validates/dedupes
     (on_event, once)         (202)            │
                              ┌─────────────────┴──────────────────┐
                              ▼                                   ▼
                      persist match_event (active)      notification row
                      + outbox entry (same txn)          (same txn)
                              │
                              ▼
                      SSE delivery (foreground) ──▶ mobile shows alert
                              │
        ┌─────────────────────┼──────────────────────────┐
        ▼                     ▼                          ▼
 prompt disappears      server TTL 300 s          device revoked
 (match_expired)        (sweep)                   (admin action)
        │                     │                          │
        └──────▶ alert → expired (reason recorded) ◀────┘
                 no re-notification; mobile re-fetches /v1/match-alerts
```

Mobile reads alerts only through `GET /v1/match-alerts?status=active|all`
(owner-scoped, paginated like `/v1/matches`) and
`GET /v1/match-alerts/current`. The alert payload exposes
`match_event_id`, `detected_at`, `status`, `expiry_reason`, confidence
scores, and `device_name` — never detector internals or raw frames.

---

## 5. Heartbeat, connection status, and offline handling

### 5.1 Heartbeat

`POST /v1/devices/heartbeat` every 30 s (±5 s jitter), payload capped at
4 KiB:

```jsonc
{
  "schema_version": 1,
  "detector_session_id": "9f2c…",
  "state": "running",              // running | paused
  "detector_version": "0.2.0",
  "capture_backend": "wayland",
  "fps": 5.0,
  "active_event_id": "match_found_…_3",   // null when no prompt is active
  "frames_processed": 12345                // optional, monotonic per session
}
```

Heartbeat writes only `last_seen_at` / `last_heartbeat_at` on the `devices`
row (one indexed `UPDATE`); it creates no notifications and no event rows.
Derived status, computed at read time (never stored as a flag that can
drift): `online` < 90 s since last heartbeat, `degraded` 90–300 s,
`offline` > 300 s. `GET /v1/devices` returns this derived status plus the
timestamps. A heartbeat with an expired access token returns `401`; the
detector refreshes (§3.2) and retries once before backing off.

### 5.2 Reconnection and offline queue (detector side)

- On any transport error the detector keeps detecting locally and appends
  events to a **bounded local outbox** (JSONL, max 100 events, 24 h
  retention, FIFO by `sequence`). Local `events.jsonl` logging from PR #16
  is retained; the outbox is the upload queue, not a second log.
- Backoff: 1 s → 2 s → 5 s → 15 s → 30 s → 60 s cap, with full jitter;
  heartbeats pause during backoff and resume before event flush.
- On reconnect: heartbeat first (re-establishes liveness), then flush the
  outbox in `sequence` order, awaiting each `202`/`200 duplicate` before
  removing the entry. Idempotency keys (§4.4) make a mid-flush crash safe.
- If the outbox overflows, the oldest entries are dropped with a local
  warning and the session summary records `outbox_dropped` — dropping is
  preferable to unbounded disk growth on a gaming PC, and the server TTL
  (§4.4) bounds staleness of anything missed.
- Detector shutdown (`close()` / signal) fires the pending `match_expired`
  with reason `shutdown` and attempts a best-effort flush (2 s timeout);
  failure leaves the entry queued for the next run's flush.

### 5.3 Backend-side offline behaviour

No event is ever fabricated while a device is offline: `/v1/match-alerts`
simply shows the last accepted state, and the expiry sweep marks stale
alerts `expired`/`server_timeout` rather than guessing. A device that has
been `offline` > 300 s is shown as such in the device list; its alerts
still expire on the server TTL. Re-pairing after long absence does not
resurrect old alerts.

---

## 6. Mobile delivery evaluation

| Approach | Fit with this codebase | Verdict |
|---|---|---|
| **SSE** (`text/event-stream`) | Cookie auth works unchanged (`current_user` is header/cookie based, no bearer token needed); no new dependency; auto-reconnect with `Last-Event-ID` in the browser; works through the existing HTTPS/CORS setup and Capacitor WebView. Single-process fan-out is an in-process registry keyed by `user_id`; multi-worker scaling would need a broker (deferred, §10 D-7). Latency ≈ 1 request round-trip after detection (~100–500 ms locally). | **Primary for foreground, Milestone 3.** |
| **WebSocket** | Bidirectional, but the detector and mobile client need no server→desktop channel, so bidirectionality buys nothing here. Auth handshake (cookie vs. token), proxy timeout handling, and connection lifecycle are strictly more complex than SSE; fan-out has the same single-process limit. | **Not selected.** Revisit only if a genuine two-way mobile→backend realtime channel is ever approved (it is not: no remote acceptance). |
| **Push (FCM / APNs)** | Only transport that reaches a backgrounded or killed app. Requires native enrollment, token rotation/revocation, provider credentials, and delivery logging — the exact "pending push architecture" already deferred in `docs/ARCHITECTURE.md`. Adds vendor lock-in and a second privacy surface (push payloads). Current state: `capabilities.push = false`, no FCM/APNs configuration, Capacitor Android only. | **Deferred to Milestone 4, Android/FCM first.** Push is a wake-up only: payload `{match_event_id}` and nothing else; the app fetches the alert from the durable API. The SSE + durable-API design means Milestone 4 is additive, not a rewrite. |
| **Polling** | Already exists (`GET /v1/notifications` on page load). Simple and correct, but a 15 s poll adds up to 15 s of alert latency — unacceptable for a "match found" prompt whose window is measured in tens of seconds. | **Fallback only** (on `visibilitychange`/focus and when the SSE stream is down). |

Delivery guarantee: **at-least-once, idempotent at the client.** The
acceptance transaction writes the `match_event` row, a `Notification` row,
and `delivery_outbox` rows (channels: `sse`, later `push`) atomically.
A dispatcher (in-process task, later the existing worker) drains pending
outbox rows, marks `sent`, and retries with backoff to a dead-letter state
after 5 attempts. SSE clients de-duplicate by `match_event_id`; the
in-app notification uses the existing `Unique(user_id, event_id)` with
`event_id = "detector:<match_event_id>"`. A duplicate SSE frame or a
re-delivered push can therefore never create a second notification.

---

## 7. Database schema proposal

Alembic revision **0004** (`0004_detector_devices.py`, down_revision `0003`),
additive only, no changes to existing tables. Types follow the existing
models (`DateTime(timezone=True)`, `ForeignKey(..., ondelete="CASCADE")`,
`now()` default). UUIDs are stored as `String(36)` to stay compatible with
the current SQLite/PostgreSQL setup (no extension dependency).

```sql
device_pairing_challenges
  id            String(36) PK            -- non-secret challenge UUID (QR)
  user_id       FK users.id CASCADE, idx
  code_hash     String(64) UNIQUE NOT NULL   -- SHA-256 of pairing secret
  device_name   String(100) NULL          -- requested label, if any
  created_at    DateTime(tz) NOT NULL
  expires_at    DateTime(tz) NOT NULL     -- created_at + 5 min
  consumed_at   DateTime(tz) NULL         -- set atomically on claim
  claimed_device_id String(36) NULL       -- FK devices.id (set at claim)

devices
  id            String(36) PK             -- device_id
  user_id       FK users.id CASCADE, idx  -- owner; ALL lookups are owner-scoped
  name          String(100) NOT NULL
  platform      String(20) NOT NULL       -- windows | linux | macos
  detector_version String(32) NOT NULL
  capture_backend String(20) NULL        -- mss | wayland | x11 | stub
  status        String(12) NOT NULL      -- pending | active | revoked
  created_at    DateTime(tz) NOT NULL
  confirmed_at  DateTime(tz) NULL
  revoked_at    DateTime(tz) NULL
  last_seen_at  DateTime(tz) NULL        -- heartbeat / any authenticated call
  last_heartbeat_at DateTime(tz) NULL
  enrollment_token_hash String(64) NULL   -- hashed, single-poll, 10 min TTL
  enrollment_expires_at DateTime(tz) NULL

device_tokens
  token_hash    String(64) PK            -- SHA-256, like sessions
  device_id     FK devices.id CASCADE, idx
  kind          String(8) NOT NULL       -- access | refresh
  family_id     String(36) NOT NULL, idx -- rotation family (reuse ⇒ revoke all)
  expires_at    DateTime(tz) NOT NULL, idx
  revoked_at    DateTime(tz) NULL
  replaced_by_hash String(64) NULL       -- set on rotation (audit)
  created_at    DateTime(tz) NOT NULL
  last_used_at  DateTime(tz) NULL

detector_sessions
  id            String(36) PK
  device_id     FK devices.id CASCADE, idx
  detector_session_id String(64) NOT NULL
  started_at    DateTime(tz) NULL        -- client wall clock, first seen
  first_seen_at DateTime(tz) NOT NULL
  last_seen_at  DateTime(tz) NOT NULL
  ended_at      DateTime(tz) NULL        -- shutdown heartbeat / inactivity
  UNIQUE(device_id, detector_session_id)

match_events
  id            String(36) PK            -- server match_event_id (UUID)
  user_id       FK users.id CASCADE, idx -- denormalised for owner-scoped reads
  device_id     FK devices.id CASCADE, idx
  kind          String(12) NOT NULL     -- match_found | match_expired
  detector_event_id String(128) NOT NULL
  detector_session_id String(64) NOT NULL
  sequence      Integer NOT NULL
  detected_at   DateTime(tz) NOT NULL    -- client wall clock
  expired_at    DateTime(tz) NULL
  expiry_reason String(20) NULL         -- disappearance|age|shutdown|invalidated|server_timeout|device_revoked
  confidence    Float NULL
  template_confidence Float NULL
  ocr_confidence Float NULL
  frame_width   Integer NULL
  frame_height  Integer NULL
  schema_version Integer NOT NULL DEFAULT 1
  idempotency_key String(64) NOT NULL
  received_at   DateTime(tz) NOT NULL
  status        String(12) NOT NULL     -- active | expired | duplicate | orphan
  related_event_id String(36) NULL      -- FK match_events.id (expired → its found)
  server_expired_at DateTime(tz) NULL
  UNIQUE(device_id, idempotency_key)
  UNIQUE(device_id, detector_session_id, detector_event_id)  -- found events only
  INDEX(user_id, received_at DESC)

delivery_outbox
  id            Integer PK
  match_event_id String(36) FK match_events.id CASCADE, idx
  channel       String(8) NOT NULL       -- sse | push
  status        String(10) NOT NULL     -- pending | sent | failed | dead
  attempts      Integer NOT NULL DEFAULT 0
  next_attempt_at DateTime(tz) NOT NULL
  created_at    DateTime(tz) NOT NULL
  sent_at       DateTime(tz) NULL
  UNIQUE(match_event_id, channel)
```

**Retention & cleanup** (worker sweep, same job as the alert TTL sweep):
pairing challenges older than 24 h; expired `device_tokens` + 7 days;
`match_events` older than 90 days (expired only — active alerts are never
deleted, and the sweep guarantees none remain active past 300 s);
`delivery_outbox` rows older than 7 days in terminal states. Downgrade of
0004 drops the new tables only; it is **disposable-databases-only** for the
same reason as the 0002 downgrade (docs/API.md), and rollback in production
is by feature flag, not by downgrade.

**Future revision 0005 (push, not in Milestone 1–3):** `push_devices`
(`user_id`, `provider`, `token_hash`, `platform`, `created_at`,
`last_seen_at`, `revoked_at`, unique on `(provider, token_hash)`) with
provider tokens stored hashed and dispatch credentials kept only in
environment configuration. No push table is created before Milestone 4.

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
    B-->>M: {challenge_id, code, qr_payload, expires_at (+5 min)}
    D->>B: POST /v1/devices/pair {code, device_name, platform, ...}
    B->>B: hash code, atomic consume (rowcount == 1 or 410)
    B-->>D: {device_id, enrollment_token (once)}
    loop every 2 s until confirmed
        D->>B: GET /v1/devices/{id}/enrollment-status (enrollment token)
        B-->>D: {status: pending}
    end
    M->>B: POST /v1/devices/{device_id}/confirm (cookie + CSRF)
    B-->>M: {device: active}
    D->>B: GET /v1/devices/{id}/enrollment-status
    B-->>D: {status: confirmed, refresh_token (once)} → store in OS keystore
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
    D->>B: POST /v1/devices/events {kind: match_found, Idempotency-Key}
    B->>B: token→device→user; validate; dedupe (key, event id, active guard)
    B->>B: txn: match_event(active) + Notification + delivery_outbox(sse)
    B-->>D: 202 {match_event_id, duplicate: false}
    B-->>M: SSE event: match_found {match_event_id, detected_at, ...}
    M->>B: GET /v1/match-alerts/current (on resume / fallback)
```

### 8.3 Match expired (and server-side TTL fallback)

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    participant M as Mobile
    D->>B: POST /v1/devices/events {kind: match_expired, detector_event_id}
    B->>B: find accepted match_found for (device, detector_event_id)
    alt found and still active
        B->>B: match_event → expired (reason); outbox: none (no re-alert)
        B-->>D: 202 {duplicate: false}
    else already expired / orphan
        B-->>D: 200 {duplicate: true} (orphan stored for audit only)
    end
    B-->>M: SSE event: match_expired {match_event_id, expiry_reason}
    Note over B: If no match_expired arrives, the 30 s sweep marks the<br/>alert expired with reason server_timeout after 300 s.
```

### 8.4 Heartbeat, offline queue, and reconnect

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    loop every 30 s ± jitter
        D->>B: POST /v1/devices/heartbeat {detector_session_id, state, ...}
        B-->>D: 204 {server_time}
    end
    Note over D: Backend unreachable → keep detecting;<br/>append to bounded local outbox (100, 24 h)
    D->>D: match_found / match_expired queued (Idempotency-Key persisted)
    Note over D: Backoff 1→60 s; heartbeat paused
    D->>B: POST /v1/devices/heartbeat (reconnect)
    B-->>D: 204
    loop flush outbox in sequence order
        D->>B: POST /v1/devices/events (same Idempotency-Key)
        B-->>D: 202 or 200 duplicate
    end
```

### 8.5 Token refresh and reuse detection

```mermaid
sequenceDiagram
    autonumber
    participant D as Detector
    participant B as Backend
    D->>B: POST /v1/devices/refresh {refresh_token}
    B->>B: hash → lookup; if rotated/revoked ⇒ revoke whole family, 401
    B->>B: revoke presented token; mint new access (15 min) + refresh
    B-->>D: {access_token, refresh_token, expires_in}
```

---

## 9. Security threat model

| # | Threat | Scenario | Mitigation (in this design) |
|---|---|---|---|
| T1 | Pairing-code theft | Code photographed/shared within 5 min; attacker claims device first. | Short TTL, single-use atomic consume, 5-attempt cap, owner confirmation gate, pending-device visibility, immediate revocation. Code is never the credential. |
| T2 | Device-token theft | Refresh token exfiltrated from disk/process memory. | OS-keystore storage only; hashed at rest; rotation with reuse → family revocation; 15-min access tokens; 30-day idle / 90-day absolute expiry; owner-visible device list. |
| T3 | Cross-account injection | Device sends events claiming another user's identity. | Identity is derived only from `token → device → user_id`. Body-supplied `user_id`/`device_id` are rejected or ignored; owner mismatch → `404`. |
| T4 | Event replay / forgery | Captured event re-sent to inflate alerts, or forged `match_expired` to suppress a real alert. | `Idempotency-Key` + unique `(device, session, detector_event_id)`; token-bound ingestion; ±5 min clock window; `sequence` regression check; expired events only transition an accepted found event for the same device. |
| T5 | Duplicate / flood abuse | Buggy or malicious detector spams `match_found`, spamming mobile notifications. | One active alert per device (active guard); per-device event rate limit (10/min, stricter than the global 120/min IP bucket); outbox dead-letter after 5 dispatch attempts; confidence fields validated (0–1, strict types). |
| T6 | Man-in-the-middle | Detector or mobile talking to an attacker endpoint. | HTTPS only (Capacitor build already rejects cleartext/non-HTTPS `NUXT_PUBLIC_API_BASE`); no token in query strings; pairing over HTTPS only. Local-dev HTTP remains possible only in the existing dev configuration. |
| T7 | Privacy / anti-cheat exposure | Detector captures more than the prompt, or uploads screen content. | By contract: only numeric confidence scores and frame size leave the PC. No screenshots, templates, OCR text, frames, game memory, or input. Capture is user-authorised OS screen capture (PR #16); the detector never reads game memory or simulates input. Template files stay local. |
| T8 | Backend compromise | Database leak exposes credentials. | Only SHA-256 hashes of pairing codes, enrollment tokens, access/refresh tokens, and (unchanged) session tokens are stored. Provider keys never leave the backend (existing invariant). |
| T9 | Alert spoofing via FACEIT confusion | A FACEIT "ready" webhook is mistaken for a native CS2 prompt. | Kept separate end-to-end: FACEIT webhooks stay in-app-only with their own `event_id` scheme; detector alerts use `detector:<match_event_id>`. `matchCompanion` capability stays `unsupported` until an authorised acceptance path exists. |
| T10 | Availability / resource exhaustion | Long-lived SSE connections or heartbeats exhaust a single-process backend. | SSE: one connection per user, 15 s keep-alive comment, cap connections per user (2) with oldest-connection eviction; heartbeat is a single indexed `UPDATE`; all new routes are behind the flag; global rate bucket retained. |

Residual risks accepted (and surfaced in §10): the restart/ambiguity case
in §4.4 (D-4), single-process SSE fan-out (D-7), and unproven real-game
detection accuracy until owner validation passes (PR #16 gate).

---

## 10. Risks and unresolved decisions

| ID | Decision / risk | Recommendation in this plan | Owner decision needed? |
|---|---|---|---|
| D-1 | SSE vs. WebSocket final call. | SSE (see §6). | No — rationale is recorded; revisit only with a two-way requirement. |
| D-2 | Push vendor and timing. | FCM/Android in Milestone 4; APNs only with iOS. | Yes — vendor/credential ownership before M4. |
| D-3 | Token lifetimes (15 min / 30 d idle / 90 d absolute; 5 min pairing; 300 s alert TTL). | Defaults above, all environment-tunable. | Yes — confirm before M1. |
| D-4 | New match within 30 s of a detector restart (cooldown guarantee broken). | Active guard + `possible_resume` flag; no blanket server suppression. | Yes — accept residual ambiguity or fund a prompt-fingerprinting study. |
| D-5 | QR vs. typed code. | Both, same challenge (QR payload is the same secret, shown for 5 min only). | No. |
| D-6 | Credential storage on the gaming PC. | OS keystore (DPAPI / Secret Service / Keychain). | Yes — confirm target platforms for M1 (Windows + Linux first, per PR #16 CI). |
| D-7 | Multi-worker SSE fan-out. | Single-process in-process registry for M3; broker (Redis pub/sub) only if a second worker is deployed. | Yes — deployment topology before M3. |
| D-8 | Pairing from a native (Capacitor) app. | M1–M3 pair from the authenticated web session only; native Steam login is already documented as pending (`docs/ANDROID.md`). | Yes — native login decision gates mobile pairing UI. |
| D-9 | Retention (90 d events, 7 d outbox, 24 h challenges). | As proposed in §7. | Yes — privacy review before M2. |
| D-10 | Template distribution. | User-supplied local template only (PR #16 model); no bundled/shipped template images. | No. |
| R-1 | PR #16 unmerged, real-game validation pending. | M0 is a hard gate (§11). No backend work assumes the detector exists. | Yes — owner runs `manual_verification.md`. |
| R-2 | Single-scale template matching is resolution-sensitive; Wayland/exclusive-fullscreen capture unproven. | Detection quality is a detector concern; the backend must tolerate false positives via dedup/TTL, never by auto-accepting. | No. |
| R-3 | Process-local rate limiting does not scale past one worker. | Acceptable for M1–M3 single-worker deployment; revisit with D-7. | No. |

---

## 11. Testing strategy

**Isolation rules (non-negotiable):** synthetic events only — stub capture
frames and synthetic HTTP payloads. No real game, no real Steam/FACEIT
calls, no shared production data, separate test databases
(PostgreSQL ephemeral databases created/dropped by the test, following the
existing `PG_TEST_DATABASE_URL` pattern in `tests/test_seeded_migration.py`;
SQLite for local runs). Detector tests run only against the `stub` backend.
The feature flag is on only in the integration environment.

**Unit / backend tests (pytest, `backend/tests/`):**

- Pairing: atomic consume under concurrent double-redeem (exactly one
  winner); expired code → `410`; reuse → `410`; unconfirmed device cannot
  ingest or heartbeat; confirmation by a different user → `404`.
- Device auth: access expiry, refresh rotation, **reuse revokes the whole
  family**, idle/absolute expiry, revoked device → `401`, owner-scoping on
  every device route, CSRF required for session-authenticated writes,
  `Idempotency-Key` required.
- Ingestion: schema strictness (extra fields rejected, confidence range,
  `expired_at < detected_at`, clock skew ±5 min); duplicate matrix —
  same key, same `(session, event_id)`, second found while active,
  expired-before-found (orphan), late expired after server TTL,
  new found after accepted expired (>30 s) accepted, restart-session
  resume coalesced by the active guard; server TTL sweep transitions
  `active → expired/server_timeout`.
- Heartbeat: status derivation boundaries (89/90 s, 299/300 s), heartbeat
  writes no event/notification rows, expired token → `401`.
- Delivery: acceptance transaction writes event + notification + outbox
  atomically (rollback on notification failure); dispatcher retries to
  dead-letter after 5 attempts; duplicate SSE delivery de-duplicates by
  `match_event_id`.
- Migration: Alembic `0004` upgrade/downgrade round-trip on SQLite and
  PostgreSQL (mirroring the existing CI step); OpenAPI contract test
  regenerated and asserted (`tests/test_openapi_contract.py`).

**Detector-side tests (in `tools/cs2-match-detector/tests/`, after merge):**
wall-clock stamping against a fake clock; sequence monotonicity across
frames; `session_id` propagation into every emitted event; offline outbox
FIFO flush with idempotency-key persistence across a simulated restart;
backoff schedule; `shutdown` expire on `close()`; credential storage round
-trip against a fake keystore backend. All with the `stub` capture backend —
synthetic replay is not presented as real-game evidence.

**Integration tests (CI, `docker compose` test profile or equivalent):**
full HTTP flow against a real backend + ephemeral PostgreSQL: pair →
confirm → refresh → heartbeat → `match_found` → assert `202`, assert the
durable `GET /v1/match-alerts/current` and the SSE frame arrive, assert a
replayed submission returns `200 duplicate` with no second notification,
then `match_expired` and assert the alert closes. A second device for the
same user and a device for a different user prove isolation.

**Frontend tests (after M3, no UI redesign):** SSE client unit tests
(reconnect, `Last-Event-ID` resume, de-duplication) using mocked streams;
existing Playwright suite must remain green. No UI changes are made in the
planning phase or in M1–M2.

---

## 12. Implementation milestones

Each milestone has an exit gate. Work stops at each gate for owner review.
All milestones preserve Steam OpenID and FACEIT behaviour and keep
`matchCompanion` at `unsupported` / `canAccept: false`.

### M0 — Detector readiness gate (depends on PR #16 merge)

- Owner completes `tools/cs2-match-detector/docs/manual_verification.md`
  (5-prompt positive, 15-minute negative, continuous-prompt, resource tests)
  on real hardware; PR #16 is merged.
- Detector changes (separate PR, on the merged detector): wall-clock
  stamping, `sequence`, `session_id` on every event, distinct
  `match_expired` emission, local offline outbox, OS-keystore credential
  storage, pairing client.
- **Acceptance:** PR #16 merged; detector test suite green on Ubuntu +
  Windows CI; a synthetic replay through the new client emits schema-v1
  events with wall-clock timestamps and monotonically increasing sequences.

### M1 — Backend: pairing and device authentication (flag off)

- Alembic `0004` (§7); pairing challenges, claim, confirm, device CRUD,
  refresh rotation with reuse detection, feature flag.
- **Acceptance:** pairing/atomic-consume, rotation, reuse-revocation, and
  ownership test suites pass on SQLite and PostgreSQL; `pytest -q` green;
  OpenAPI contract updated; with the flag off every new route returns `404`
  and existing tests are untouched. No UI changes.

### M2 — Backend: ingestion, deduplication, heartbeat, alerts

- `POST /v1/devices/events`, heartbeat, `GET /v1/match-alerts*`, expiry
  sweep, retention cleanup, in-app `Notification` integration, outbox
  writer (dispatcher drains to in-app only; SSE arrives in M3).
- **Acceptance:** the full dedup matrix (§4.4, §11) passes; a synthetic
  `match_found` produces exactly one durable alert and one notification;
  replay produces `200 duplicate`; server TTL expires stale alerts;
  heartbeat status boundaries verified.

### M3 — Mobile foreground delivery (SSE)

- `GET /v1/events/stream` with in-process fan-out, `Last-Event-ID` resume,
  client-side de-duplication, focus/visibility polling fallback, types in
  `packages/types` + `packages/api-client`.
- **Acceptance:** integration test shows detection → SSE frame → durable
  alert within 2 s on loopback; reconnect after a forced drop replays
  without duplicates; existing Playwright/E2E suite green; no visual UI
  changes beyond showing device/alert state through existing components.

### M4 — Push delivery (Android/FCM first)

- `push_devices` (revision `0005`), FCM enrollment/rotation/revocation,
  dispatcher channel `push`, delivery logs, wake-up-only payloads.
- **Acceptance:** backgrounded Capacitor app receives a wake-up and fetches
  the alert; token rotation and revocation tested; `capabilities.push`
  flips only when the dispatcher is verified in a staging environment.
  APNs is a follow-on gated on an iOS build.

### M5 — Hardening and operations

- Per-device rate limits, observability (structured metrics for pairing,
  dedup hits, outbox depth, SSE connections), runbooks, retention
  verification, load test at the documented single-worker ceiling, and a
  final security review of the threat model (§9).
- **Acceptance:** load test at 2× expected single-user load with p95
  ingestion latency < 500 ms; no secrets in logs verified by the existing
  real-socket Uvicorn test pattern; rollback demonstrated by flag-off.

---

## 13. Dependencies on PR #16

| Dependency | Why it blocks 02-B | Status |
|---|---|---|
| PR #16 merge (head `ff7ce9101ea29d7f47c039dd8f26a71094e6a079`) | The detector does not exist in the base commit; M0's detector changes have no base until it merges. | OPEN / DRAFT, unmerged. |
| Owner real-game validation | Detection accuracy is unproven; ingestion thresholds (confidence, TTL) cannot be calibrated without it. | Pending (owner-only). |
| `MatchEvent` contract (§1.4 gaps 1–5) | Wall-clock, sequence, session-on-event, and `match_expired` are required by §4.2. | To be added in M0, after merge. |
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
- Fabricated production data / demo mode: none; all tests use synthetic
  events in isolated environments. ✓
- Steam OpenID and FACEIT functionality: untouched; new code is additive
  behind a default-off flag. ✓
- Existing UI: not modified (planning only; M3 is additive client code). ✓
- Merge into `main`: not performed. ✓
- New dependencies: none required for M1–M3; push SDK deferred to M4. ✓
