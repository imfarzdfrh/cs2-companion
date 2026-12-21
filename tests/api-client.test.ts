import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'
import { createApi, ApiError } from '../packages/api-client/index.ts'
const original = globalThis.fetch
afterEach(() => {
  globalThis.fetch = original
})
test('API includes credentials and CSRF without exposing keys', async () => {
  globalThis.fetch = async (input, init) => {
    assert.equal(input, 'https://api.test/v1/settings')
    assert.equal(init?.credentials, 'include')
    assert.equal((init?.headers as Record<string, string>)['X-CSRF-Token'], 'nonce')
    assert.equal(init?.body, '{"theme":"dark"}')
    return new Response('{"ok":true}', { status: 200 })
  }
  assert.deepEqual(
    await createApi('https://api.test', () => 'nonce')('/v1/settings', 'PUT', { theme: 'dark' }),
    { ok: true }
  )
})
test('Provider errors remain errors; never fall back to sample data', async () => {
  globalThis.fetch = async () =>
    new Response('{"detail":"FACEIT is not configured"}', { status: 503 })
  await assert.rejects(
    () => createApi('https://api.test')('/v1/stats'),
    (e: unknown) =>
      e instanceof ApiError && e.status === 503 && e.message === 'FACEIT is not configured'
  )
})
test('Structured validation errors receive safe UI message', async () => {
  globalThis.fetch = async () => new Response('{"detail":[{"msg":"invalid"}]}', { status: 422 })
  await assert.rejects(() => createApi('https://api.test')('/v1/settings'), /Request failed/)
})


test('successful empty responses are accepted and base URLs are normalized', async () => {
  globalThis.fetch = async (input) => {
    assert.equal(input, 'https://api.test/v1/favorites/amber')
    return new Response(null, { status: 204 })
  }
  assert.equal(await createApi('https://api.test///')('v1/favorites/amber', 'DELETE'), null)
})

test('non-JSON gateway failures become predictable API errors', async () => {
  globalThis.fetch = async () => new Response('upstream unavailable', { status: 502 })
  await assert.rejects(
    () => createApi('https://api.test')('/v1/stats'),
    (error: unknown) =>
      error instanceof ApiError && error.status === 502 && error.message === 'Request failed'
  )
})

test('invalid successful JSON responses are not silently accepted', async () => {
  globalThis.fetch = async () => new Response('<html>proxy error</html>', { status: 200 })
  await assert.rejects(
    () => createApi('https://api.test')('/v1/me'),
    (error: unknown) =>
      error instanceof ApiError && error.status === 200 && error.message.includes('invalid response')
  )
})

test('request timeouts surface a friendly ApiError, never a raw AbortError', async () => {
  globalThis.fetch = (_input, init) =>
    new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(init?.signal?.reason))
    })
  await assert.rejects(
    () => createApi('https://api.test', () => '', 10)('/v1/stats'),
    (error: unknown) =>
      error instanceof ApiError &&
      error.status === 0 &&
      error.message === 'Request timed out. Please try again.'
  )
})

test('401 invalidates the session through the callback exactly once, then throws', async () => {
  let calls = 0
  globalThis.fetch = async () => new Response('{"detail":"Token expired"}', { status: 401 })
  await assert.rejects(
    () =>
      createApi('https://api.test', () => '', 15000, () => {
        calls += 1
      })('/v1/me'),
    (error: unknown) =>
      error instanceof ApiError && error.status === 401 && error.message === 'Token expired'
  )
  assert.equal(calls, 1)
})

test('403 (CSRF/security rejection) never triggers session invalidation', async () => {
  let calls = 0
  globalThis.fetch = async () => new Response('{"detail":"Missing CSRF token"}', { status: 403 })
  await assert.rejects(
    () =>
      createApi('https://api.test', () => '', 15000, () => {
        calls += 1
      })('/v1/settings', 'PUT', { theme: 'dark' }),
    (error: unknown) =>
      error instanceof ApiError && error.status === 403 && error.message === 'Missing CSRF token'
  )
  assert.equal(calls, 0)
})

test('server errors other than 401 never trigger session invalidation', async () => {
  let calls = 0
  globalThis.fetch = async () => new Response('{"detail":"Provider unavailable"}', { status: 503 })
  await assert.rejects(
    () =>
      createApi('https://api.test', () => '', 15000, () => {
        calls += 1
      })('/v1/stats'),
    (error: unknown) =>
      error instanceof ApiError && error.status === 503 && error.message === 'Provider unavailable'
  )
  assert.equal(calls, 0)
})
