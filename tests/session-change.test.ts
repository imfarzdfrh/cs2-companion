import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  notifySessionChange,
  sessionChangeValue,
} from '../apps/mobile/app/utils/sessionChange.ts'

test('cross-tab session signals are unique even within one millisecond', () => {
  // A repeated identical storage value would not fire the other tabs'
  // `storage` event, so rapid switch/logout sequences must still differ.
  const values = new Set(Array.from({ length: 100 }, () => sessionChangeValue(1_700_000_000_000)))
  assert.equal(values.size, 100)
  for (const value of values) assert.ok(value.startsWith('1700000000000.'))
})

test('cross-tab signal writes only the invalidation key and no identity data', () => {
  const written = new Map<string, string>()
  const storage = {
    getItem: (key: string) => written.get(key) ?? null,
    setItem: (key: string, value: string) => void written.set(key, value),
  }
  const globalRecord = globalThis as unknown as { localStorage?: unknown }
  const previous = globalRecord.localStorage
  globalRecord.localStorage = storage
  try {
    notifySessionChange()
    notifySessionChange()
  } finally {
    if (previous === undefined) delete globalRecord.localStorage
    else globalRecord.localStorage = previous
  }
  assert.deepEqual([...written.keys()], ['cs2:session-change'])
  const value = written.get('cs2:session-change')!
  assert.ok(!/steam|csrf|token|session|password/i.test(value.replace('cs2:session-change', '')))
})

test('session change notification never throws when storage is unavailable', () => {
  const globalRecord = globalThis as unknown as { localStorage?: unknown }
  const previous = globalRecord.localStorage
  delete globalRecord.localStorage
  try {
    assert.doesNotThrow(() => notifySessionChange())
  } finally {
    if (previous !== undefined) globalRecord.localStorage = previous
  }
  globalRecord.localStorage = {
    setItem: () => {
      throw new Error('quota')
    },
  }
  try {
    assert.doesNotThrow(() => notifySessionChange())
  } finally {
    delete globalRecord.localStorage
  }
})

test('app shell reloads other tabs on session change and logout notifies', () => {
  const app = readFileSync('apps/mobile/app/app.vue', 'utf8')
  assert.ok(app.includes('addEventListener("storage", sessionChanged)'))
  assert.ok(app.includes('window.location.reload()'))
  const store = readFileSync('apps/mobile/app/stores/companion.ts', 'utf8')
  assert.ok(store.includes("from '../utils/sessionChange'"))
  assert.ok(store.includes('notifySessionChange()'))
  const source = readFileSync('apps/mobile/app/utils/sessionChange.ts', 'utf8')
  assert.ok(!source.includes('cs2_session'))
  assert.ok(!source.includes('document.cookie'))
})
