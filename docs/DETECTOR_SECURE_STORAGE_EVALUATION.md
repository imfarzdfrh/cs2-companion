# Detector credential storage — evaluation (M0, evidence pending)

Status: **requirements only. No credential persistence support is claimed
for any platform.** The detector in PR #16 has no credential storage at
all. This document records what must be proven before persistent desktop
credentials are enabled; until then, a detector must not write a refresh
token to disk (ephemeral, in-memory mode only, or refuse pairing).

Backend side (M1, implemented): the refresh token is returned **once**
over HTTPS by `GET /v1/devices/{id}/enrollment-status` and stored
server-side only as a SHA-256 hash. The backend cannot enforce client
storage, so this document is the client-side contract.

## Windows — DPAPI (CryptProtectData)

- Scope: current-user DPAPI (no entropy parameter required for the first
  implementation; adding app-specific entropy is a hardening option).
- Integration point: a dedicated detector `credential_store` module, not
  a config file. Store a single opaque blob (refresh token) under a
  fixed application identifier.
- Evidence required before claiming support: automated test on Windows
  10/11 (CI or owner machine) proving round-trip, that a different Windows
  user profile cannot decrypt it, and that deletion removes it. The
  owner has no Windows access during M1 — this evidence is an explicit
  M0 blocker (see plan §12 M0).
- Known limitation: DPAPI current-user protection does not defend against
  a process already running as the same user.

## Linux — Secret Service (libsecret / D-Bus)

- Preferred backend: freedesktop Secret Service via `libsecret`, with a
  D-Bus `org.freedesktop.secrets` fallback only if libsecret is absent.
- Evidence required: tests on GNOME and KDE sessions (the two desktop
  environments PR #16 targets) proving round-trip, lock/unlock behaviour,
  and behaviour in a headless/no-agent session.
- Fallback rule: **no agent / no daemon → ephemeral mode**. A
  `0600`-permission plaintext or app-encrypted file is **not** an approved
  substitute; it would need a separate owner decision with its own
  key-management story.

## macOS — Keychain

- Out of scope for M0/M1 (no macOS target approved). If a macOS target is
  approved later, Keychain item access control (current-user-only) is the
  expected backend, with the same evidence bar.

## Non-negotiables

- Tokens, pairing secrets, and enrollment tokens are never written to
  `events.jsonl`, `session.log`, session summaries, stdout, or config
  files, and never logged.
- Credential storage failure must fail pairing, not fall back to disk.
- Revoking a device server-side must delete the local credential on the
  next detector start (detector-side behaviour, M0 pending PR #16).
