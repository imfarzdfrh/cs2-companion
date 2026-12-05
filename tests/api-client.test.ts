import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createApi, ApiError } from '../packages/api-client/index.ts'

test('mutations include CSRF and same-origin credentials', async t => {
  t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, '/api/v2/favorites/amber')
    assert.equal(init.credentials, 'same-origin')
    assert.equal(new Headers(init.headers).get('X-CSRF-Token'), 'token')
    return Response.json({ ok: true })
  })
  assert.deepEqual(await createApi('/api/v2', () => 'token')('/favorites/amber', { method: 'PUT' }), { ok: true })
})

test('401 invokes session invalidation and returns typed error', async t => {
  let invalidated = false
  t.mock.method(globalThis, 'fetch', async () => Response.json({ detail: 'Expired' }, { status: 401 }))
  await assert.rejects(createApi('/api/v2', () => '', () => { invalidated = true })('/stats'),
    (error: unknown) => error instanceof ApiError && error.status === 401)
  assert.equal(invalidated, true)
})

test('invalid success body is rejected', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('<html>oops</html>'))
  await assert.rejects(createApi()('/stats'), /Invalid server response/)
})

test('network failures do not produce sample data', async t => {
  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('offline') })
  await assert.rejects(createApi()('/stats'), (error: unknown) => error instanceof ApiError && error.status === 0)
})


test('timeouts work without AbortSignal.any or AbortSignal.timeout', async t => {
  t.mock.method(globalThis, 'fetch', async (_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
    init.signal?.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
  }))
  await assert.rejects(createApi()('/stats', { timeoutMs: 10 }), /timed out/)
})

test('a stale 401 does not invalidate a new session', async t => {
  let token = 'old'
  let invalidated = false
  t.mock.method(globalThis, 'fetch', async () => { token = 'new'; return Response.json({ detail: 'Expired' }, { status: 401 }) })
  await assert.rejects(createApi('/api/v2', () => token, () => { invalidated = true })('/stats'))
  assert.equal(invalidated, false)
})
