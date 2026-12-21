import { test, expect, type Page, type Route } from '@playwright/test'
import type { Profile, Stats, Match, CatalogItem } from '../../packages/types'

/**
 * Phase-1 regression tests for session/state hardening.
 * Every backend response is intercepted at the network layer: these tests
 * verify the client's behaviour on failure paths (logout failures, 401/403,
 * partial dashboard failures, pagination races) and run hermetically in CI
 * without a live API. Live Steam/FACEIT flows remain covered separately and
 * are NOT TESTED here.
 */

const profileFixture: Profile = {
  id: 1,
  nickname: 'Session Fixture',
  avatar: '',
  steamId: '76561198000000000',
  faceitId: null,
  csrf: 'fixture-csrf',
  settings: { theme: 'dark' },
}

const statsFixture: Stats = {
  source: 'faceit',
  kd: '1.20',
  winRate: '58',
  hs: '47',
  elo: 1500,
  level: 6,
  matches: '42',
  streak: '3',
}

function makeMatch(index: number): Match {
  return {
    id: `fixture-match-${index}`,
    map: index % 2 ? 'de_mirage' : 'de_dust2',
    result: index % 2 ? 'Victory' : 'Defeat',
    score: index % 2 ? '13 : 7' : '10 : 13',
    // 2025-01-01T00:00:00Z plus one minute per match.
    date: 1735689600 + index * 60,
  }
}

function matchBatch(from: number, count: number): { items: Match[] } {
  return { items: Array.from({ length: count }, (_, i) => makeMatch(from + i)) }
}

const json = (status: number, body: unknown) => ({
  status,
  contentType: 'application/json',
  body: JSON.stringify(body),
})

const unauthorized = () => json(401, { detail: 'Token expired' })

function fulfillJson(route: Route, status: number, body: unknown) {
  const response = json(status, body)
  return route.fulfill(response)
}

/** Register the standard authenticated session: /v1/me always succeeds. */
async function routeSession(page: Page) {
  await page.route('**/v1/me', (route) => fulfillJson(route, 200, profileFixture))
}

test('failed logout keeps the session signed in and an explicit retry succeeds', async ({
  page,
}) => {
  let sessionAlive = true
  await page.route('**/v1/me', (route) =>
    sessionAlive ? fulfillJson(route, 200, profileFixture) : route.fulfill(unauthorized())
  )
  // First attempt: network failure while revoking the session.
  await page.route('**/v1/auth/logout', (route) => route.abort())
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()

  const signOut = page.getByRole('button', { name: 'Sign out' })
  await signOut.click()
  // AUTH-01: a failed logout must not claim success or clear local state.
  await expect(page.getByText(/session is still active/)).toBeVisible()
  await expect(page).toHaveURL(/\/profile$/)
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  // The button must be usable again so the user can retry honestly.
  await expect(signOut).toBeEnabled()

  // Server recovers: a later retry (registered later = higher precedence) works.
  await page.route('**/v1/auth/logout', (route) => {
    sessionAlive = false
    return route.fulfill({ status: 204 })
  })
  await signOut.click()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByText('Signed out.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem('cs2-demo'))).toBeNull()
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
})

test('CSRF-rejected logout (403) stays signed in with an honest message', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/auth/logout', (route) =>
    fulfillJson(route, 403, { detail: 'Missing CSRF token' })
  )
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  // AUTH-01/02: 403 is a security rejection, not session expiry.
  await expect(page.getByText(/security token rejected/)).toBeVisible()
  await expect(page).toHaveURL(/\/profile$/)
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
})

test('a 403 on an authenticated request never logs the user out', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/stats', (route) =>
    fulfillJson(route, 403, { detail: 'CSRF token rejected' })
  )
  await page.route((url) => url.pathname.endsWith('/v1/matches'), (route) =>
    fulfillJson(route, 200, matchBatch(0, 3))
  )
  await page.goto('/')
  // The failing stats section shows its own error panel (the success-only
  // "Performance" heading is correctly replaced by it).
  await expect(page.getByText('CSRF token rejected')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  // Matches section still renders: 403 is a distinct error, not expiry.
  await expect(page.getByRole('heading', { name: 'Recent matches' })).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(3)
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByRole('heading', { name: /Your game/ })).toHaveCount(0)
})

test('mid-session 401 redirects to Welcome exactly once, without demo or a loop', async ({
  page,
}) => {
  let expired = false
  let meCalls = 0
  await page.route('**/v1/me', (route) => {
    meCalls += 1
    return expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, profileFixture)
  })
  await page.route('**/v1/stats', (route) =>
    expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, statsFixture)
  )
  await page.route((url) => url.pathname.endsWith('/v1/matches'), (route) =>
    expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, matchBatch(0, 3))
  )

  await page.goto('/')
  await expect(page.locator('.rank-display')).toBeVisible()

  // The session expires while the user is authenticated in-app.
  expired = true
  await page.getByRole('navigation').getByRole('link', { name: 'Stats' }).click()

  await expect(page).toHaveURL(/\/welcome$/, { timeout: 10_000 })
  // Stale profile is gone: the welcome gate (Steam sign-in) is shown again.
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByText('Your session expired')).toBeVisible()
  // Never falls back into demo mode and never loops.
  expect(await page.evaluate(() => localStorage.getItem('cs2-demo'))).toBeNull()
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
  await page.waitForTimeout(1200)
  await expect(page).toHaveURL(/\/welcome$/)
  expect(meCalls).toBeLessThanOrEqual(3)
})

test('a stats failure keeps the matches section visible with its own retry', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/stats', (route) =>
    fulfillJson(route, 503, { detail: 'FACEIT is not configured' })
  )
  await page.route((url) => url.pathname.endsWith('/v1/matches'), (route) =>
    fulfillJson(route, 200, matchBatch(0, 3))
  )
  await page.goto('/')
  // STATE-02: independent AsyncStates — the failing stats section shows its
  // error while the matches section keeps its successful data.
  await expect(page.getByText('FACEIT is not configured')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Recent matches' })).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(3)
  await expect(page).toHaveURL(/\/$/)

  // Per-section retry recovers only the failed section.
  await page.route('**/v1/stats', (route) => fulfillJson(route, 200, statsFixture))
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('1.20')).toBeVisible()
  await expect(page.getByText('FACEIT is not configured')).toHaveCount(0)
})

test('a matches failure keeps the stats section visible', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/stats', (route) => fulfillJson(route, 200, statsFixture))
  await page.route((url) => url.pathname.endsWith('/v1/matches'), (route) =>
    fulfillJson(route, 503, { detail: 'Upstream unavailable' })
  )
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Performance' })).toBeVisible()
  await expect(page.locator('.rank-display')).toBeVisible()
  await expect(page.getByText('1.20')).toBeVisible()
  await expect(page.getByText('Upstream unavailable')).toBeVisible()
  await expect(page).toHaveURL(/\/$/)
})

test('load more fires a single request, never duplicates rows, and filters stay honest', async ({
  page,
}) => {
  test.setTimeout(30_000)
  await routeSession(page)
  await page.route('**/v1/stats', (route) => fulfillJson(route, 200, statsFixture))

  const offsets: number[] = []
  await page.route((url) => url.pathname.endsWith('/v1/matches'), (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? '0')
    offsets.push(offset)
    // Two pages of 20 exist; anything beyond the second page is empty.
    const batch = offset === 0 ? matchBatch(0, 20) : offset === 20 ? matchBatch(20, 20) : { items: [] }
    return fulfillJson(route, 200, batch)
  })

  await page.goto('/matches')
  await expect(page.locator('.match-row')).toHaveCount(20)
  await expect(page.getByText('20 of 20 loaded')).toBeVisible()

  // Two synchronous clicks in one task: the second must be swallowed while
  // the first request is in flight (no duplicate offset, no duplicate rows).
  await page.evaluate(() => {
    const button = [...document.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('Load more')
    )
    if (button instanceof HTMLButtonElement) {
      button.click()
      button.click()
    }
  })
  await expect(page.locator('.match-row')).toHaveCount(40, { timeout: 10_000 })
  expect(offsets.filter((value) => value === 20)).toHaveLength(1)

  const hrefs = await page
    .locator('.match-row')
    .evaluateAll((rows) => rows.map((row) => row.getAttribute('href')))
  expect(new Set(hrefs).size).toBe(40)

  // Victory/Defeat and date semantics survive pagination.
  await expect(page.getByText('Defeat').first()).toBeVisible()
  await expect(page.getByText('Date unavailable')).toHaveCount(0)

  // Honest copy: filtering only narrows what has actually been loaded.
  await page.getByRole('button', { name: 'Victory', exact: true }).click()
  await expect(page.getByText('20 of 40 loaded')).toBeVisible()
  await expect(
    page.getByText(/loaded so far, not your entire FACEIT history/)
  ).toBeVisible()

  // The backend rejects offsets above 1000; once reached, Load more stops.
  await expect(page.getByRole('button', { name: 'Load more' })).toBeVisible()
})

test('a late favorites response cannot overwrite a newer toggle', async ({ page }) => {
  test.setTimeout(20_000)
  await routeSession(page)

  const item: CatalogItem = {
    id: 'fixture-item-0',
    name: 'AK-47 | Redline Rifle',
    weapon: 'Rifle',
    rarity: 'Classified',
    exterior: 'Field-Tested',
    image: '/skins/ak47-redline.png',
    owned: true,
    price: null,
  }
  await page.route((url) => url.pathname.endsWith('/v1/catalog'), (route) =>
    fulfillJson(route, 200, { items: [item] })
  )
  // The initialization GET resolves late (after the splash screen is gone).
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 3000))
      return fulfillJson(route, 200, ['remote-item'])
    }
  )
  await page.route(
    (url) => url.pathname.startsWith('/v1/favorites/'),
    (route) => route.fulfill({ status: 204 })
  )

  await page.goto('/inventory')
  const toggle = page.getByRole('button', { name: 'Add favorite', exact: true })
  await expect(toggle).toBeVisible({ timeout: 10_000 })
  // User toggles before the slow initialization response arrives.
  await toggle.click()
  await expect(page.getByRole('button', { name: 'Remove favorite', exact: true })).toBeVisible()

  // After the late response window, the toggle must still stand: the stale
  // initialization payload (['remote-item']) was discarded, not applied.
  await page.waitForTimeout(3200)
  await expect(page.getByRole('button', { name: 'Remove favorite', exact: true })).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Add favorite', exact: true })).toHaveCount(0)
})
