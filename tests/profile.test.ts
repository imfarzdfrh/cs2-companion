import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  avatarInitial,
  normalizeDisplayName,
  profileSyncDue,
  PROFILE_SYNC_INTERVAL_MS,
} from '../apps/mobile/app/utils/profile.ts'

test('Steam persona names keep Unicode, special characters and spacing', () => {
  assert.equal(normalizeDisplayName('  علی رضایی | CS2  '), 'علی رضایی | CS2')
  assert.equal(normalizeDisplayName('玩家名字 🎯'), '玩家名字 🎯')
  assert.equal(normalizeDisplayName('xX_Dr4g0n $l4y3r™ [VIP]'), 'xX_Dr4g0n $l4y3r™ [VIP]')
  assert.equal(normalizeDisplayName('A'.repeat(255)), 'A'.repeat(255))
})

test('missing or blank names normalize to an empty string, never a placeholder', () => {
  assert.equal(normalizeDisplayName(''), '')
  assert.equal(normalizeDisplayName('   '), '')
  assert.equal(normalizeDisplayName(null), '')
  assert.equal(normalizeDisplayName(undefined), '')
  assert.equal(normalizeDisplayName(42), '')
})

test('avatar initial uses the first grapheme, including emoji and non-Latin scripts', () => {
  assert.equal(avatarInitial('m0NESY'), 'M')
  assert.equal(avatarInitial('علی'), 'ع')
  assert.equal(avatarInitial('玩家名字'), '玩')
  assert.equal(avatarInitial('🎯 Sniper'), '🎯')
  assert.equal(avatarInitial('   '), '')
})

test('a Steam profile sync is due when missing, stale or forced by age', () => {
  const now = Date.UTC(2026, 11, 21, 12, 0, 0)
  const iso = (offsetMs: number) => new Date(now + offsetMs).toISOString()
  // No stored name and no recorded sync: always due.
  assert.equal(profileSyncDue(null, 0, now, PROFILE_SYNC_INTERVAL_MS), true)
  // Freshly synced on the server: not due.
  assert.equal(profileSyncDue(iso(-60_000), 0, now, PROFILE_SYNC_INTERVAL_MS), false)
  // Older than the freshness window: due again (picks up Steam name changes).
  assert.equal(
    profileSyncDue(iso(-PROFILE_SYNC_INTERVAL_MS - 1), 0, now, PROFILE_SYNC_INTERVAL_MS),
    true
  )
  // A fresh in-memory sync counts even if the server timestamp is absent.
  assert.equal(profileSyncDue(null, now - 1000, now, PROFILE_SYNC_INTERVAL_MS), false)
})
