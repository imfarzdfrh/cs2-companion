import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import {
  isProtectedRoutePath,
  isWelcomePath,
  normalizeRoutePath,
  steamLoginErrorMessage,
  isFaceitUnlinkedError,
  STEAM_LOGIN_ERRORS,
  PROTECTED_PATHS,
} from '../apps/mobile/app/utils/session.ts'

test('protected route matcher covers all app screens and never trusts lookalike prefixes', () => {
  for (const path of [
    '/',
    '/stats',
    '/matches',
    '/matches/abc-123',
    '/matches/abc-123/',
    '/matches/',
    '/inventory',
    '/inventory/catalog',
    '/profile',
    '/notifications',
    '/companion',
    '/stats/',
    '/profile?tab=favorites',
  ]) {
    assert.equal(isProtectedRoutePath(path), true, `${path} must be protected`)
  }
  for (const path of [
    '/welcome',
    '/welcome/',
    '/demo',
    '/login',
    '/stats-public',
    '/profile-other',
    '/matches/a/b',
    '/__font-fallback-test__',
    '/favicon.ico',
  ]) {
    assert.equal(isProtectedRoutePath(path), false, `${path} must not match protected routes`)
  }
  for (const path of PROTECTED_PATHS) {
    assert.equal(isProtectedRoutePath(path + '/'), true)
  }
  assert.equal(isWelcomePath('/welcome'), true)
  assert.equal(isWelcomePath('/welcome/'), true)
  assert.equal(isWelcomePath('/welcome/extra'), false)
  assert.equal(normalizeRoutePath('///'), '/')
})

test('Steam login error copy is strictly allowlisted and XSS/prototype safe', () => {
  const expectedKeys = ['cancelled', 'expired', 'unavailable', 'failed', 'invalid']
  assert.deepEqual(Object.keys(STEAM_LOGIN_ERRORS).sort(), expectedKeys.sort())
  for (const key of expectedKeys) {
    const message = steamLoginErrorMessage(key)
    assert.equal(typeof message, 'string')
    assert.ok(message!.length > 10)
    assert.ok(!/demo/i.test(message!))
  }
  for (const bad of [
    '__proto__',
    'constructor',
    'toString',
    'hasOwnProperty',
    '<img src=x onerror=alert(1)>',
    'unknown-reason',
    'INVALID',
    '',
    null,
    undefined,
    123,
    ['invalid'],
    { code: 'invalid' },
  ]) {
    assert.equal(steamLoginErrorMessage(bad), null, `must reject ${String(bad)}`)
  }
})

test('FACEIT unlinked detector matches only HTTP 409 status', () => {
  assert.equal(isFaceitUnlinkedError({ status: 409 }), true)
  assert.equal(isFaceitUnlinkedError({ status: 401 }), false)
  assert.equal(isFaceitUnlinkedError({ status: 503 }), false)
  assert.equal(isFaceitUnlinkedError(new Error('Connect FACEIT')), false)
  assert.equal(isFaceitUnlinkedError(null), false)
  assert.equal(isFaceitUnlinkedError(undefined), false)
})

function collectSourceFiles(dir: string, acc: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (entry.isDirectory()) collectSourceFiles(full, acc)
    else if (/\.(ts|vue|css|mjs|py)$/.test(entry.name)) acc.push(full)
  }
  return acc
}

test('production mobile runtime has zero demo identifiers, labels or localStorage flags', () => {
  const files = collectSourceFiles('apps/mobile/app')
  assert.ok(files.length > 10)
  for (const file of files) {
    const text = readFileSync(file, 'utf8')
    assert.ok(!/demo/i.test(text), `demo reference left in ${file}`)
    assert.ok(!text.includes('cs2-favorites'), `local demo favorites cache referenced in ${file}`)
  }
  assert.equal(existsSync('apps/mobile/app/pages/demo.vue'), false)
  assert.equal(existsSync('apps/mobile/app/pages/guest.vue'), false)
})

test('shared types and backend config contain no demo capability or source', () => {
  const types = readFileSync('packages/types/index.ts', 'utf8')
  assert.ok(!/demo/i.test(types))
  assert.ok(types.includes("source: 'faceit'"))

  const config = readFileSync('backend/app/core/config.py', 'utf8')
  assert.ok(!/demo_mode|DEMO_MODE/i.test(config))

  const envExample = readFileSync('.env.example', 'utf8')
  assert.ok(!/^DEMO_MODE=/m.test(envExample))
})

test('mobile store persists only non-sensitive theme preference in localStorage', () => {
  const store = readFileSync('apps/mobile/app/stores/companion.ts', 'utf8')
  const writeStorageCalls = [...store.matchAll(/\bwriteStorage\((['"][^'"]+['"]),/g)].map((m) => m[1]!.trim())
  assert.deepEqual(writeStorageCalls, ["'cs2-theme'"])
  const readStorageCalls = [...store.matchAll(/\breadStorage\((['"][^'"]+['"])\)/g)].map((m) => m[1]!.trim())
  assert.deepEqual(readStorageCalls, ["'cs2-theme'"])
  assert.ok(store.includes('localStorage.setItem(key, value)'))
  assert.ok(!store.includes('localStorage.getItem(\'cs2-favorites\')'))
  assert.ok(!/localStorage\.(setItem|removeItem)\(['"][^'"]+['"]/.test(store))
  assert.ok(!store.includes('document.cookie'))
})
