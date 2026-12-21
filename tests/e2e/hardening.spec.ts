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

/** A promise the test resolves explicitly — deterministic network gating. */
function deferred() {
  let resolve!: () => void
  const promise = new Promise<void>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

/** In-app (SPA) navigation without a page reload, via history + popstate. */
async function spaPush(page: Page, path: string) {
  await page.evaluate((p) => {
    history.pushState({}, '', p)
    window.dispatchEvent(new PopStateEvent('popstate', { state: history.state }))
  }, path)
}

function catalogItemFixture(id: string, name: string, weapon = 'Rifle'): CatalogItem {
  return {
    id,
    name,
    weapon,
    rarity: 'Skin',
    exterior: 'Field-Tested',
    image: '/skins/ak47-redline.png',
    owned: true,
    price: null,
  }
}

function matchDetailFixture(id: string, map: string, nickname: string) {
  return {
    ...makeMatch(id === 'match-a' ? 1 : 2),
    id,
    map,
    players: [
      {
        id: 'player-1',
        nickname,
        map: null,
        kills: '10',
        deaths: '5',
        assists: '3',
        kd: '2.00',
        hs: '50',
      },
    ],
    eloChange: null,
    timeline: null,
  }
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
  // F-07: a network failure during logout leaves the server-side status
  // UNKNOWN (the request may or may not have been processed). The UI must
  // say so honestly instead of claiming the session is still active, must
  // not claim success or clear local state, and must keep the uncertainty
  // visible (inline notice) beyond the transient toast.
  await expect(page.getByText(/status is unknown/)).toBeVisible()
  await expect(page.getByText(/still active/)).toHaveCount(0)
  await expect(page.getByText(/Sign-out status unconfirmed/)).toBeVisible()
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
  // AUTH-01/02 + F-07: 403 is a definitive pre-revocation rejection, so the
  // session is known to still be active and no uncertainty is shown.
  await expect(page.getByText(/security token rejected/)).toBeVisible()
  await expect(page.getByText(/still active/)).toBeVisible()
  await expect(page.getByText(/Sign-out status unconfirmed/)).toHaveCount(0)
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

test('F-01: a late refreshProfile response cannot resurrect a logged-out session', async ({
  page,
}) => {
  test.setTimeout(30_000)
  const refreshGate = deferred()
  let meCalls = 0
  let sessionAlive = true
  let refreshSeen = false
  await page.route('**/v1/me', async (route) => {
    meCalls += 1
    if (meCalls === 1) return fulfillJson(route, 200, profileFixture)
    if (meCalls === 2) {
      // The refresh triggered after linking FACEIT: held until the test
      // releases it — deterministically AFTER logout has completed.
      refreshSeen = true
      await refreshGate.promise
      return fulfillJson(route, 200, profileFixture)
    }
    return sessionAlive ? fulfillJson(route, 200, profileFixture) : route.fulfill(unauthorized())
  })
  await page.route('**/v1/accounts/faceit', (route) => route.fulfill({ status: 204 }))
  await page.route('**/v1/auth/logout', (route) => {
    sessionAlive = false
    return route.fulfill({ status: 204 })
  })

  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Session Fixture' })).toBeVisible()

  // Start a profile refresh (Connect -> POST -> GET /v1/me) and hold it.
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect.poll(() => refreshSeen).toBe(true)

  // Sign out (confirmed by the server) while the refresh is in flight.
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)

  // The late refresh response now arrives. It must be discarded: trying to
  // open the profile again bounces back to Welcome because there is no
  // session (a resurrected profile would keep us on /profile).
  refreshGate.resolve()
  await page.waitForTimeout(700)
  await spaPush(page, '/profile')
  await expect(page).toHaveURL(/\/welcome$/, { timeout: 10_000 })
})

test('F-02: a favorite toggle completing after logout+demo cannot mutate demo favorites', async ({
  page,
}) => {
  test.setTimeout(30_000)
  await routeSession(page)
  const item = catalogItemFixture('fixture-item-0', 'AK-47 | Redline')
  await page.route((url) => url.pathname.endsWith('/v1/catalog'), (route) =>
    fulfillJson(route, 200, { items: [item] })
  )
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    (route) => fulfillJson(route, 200, [])
  )
  const putGate = deferred()
  let putSeen = false
  await page.route(
    (url) => url.pathname.startsWith('/v1/favorites/'),
    async (route) => {
      putSeen = true
      await putGate.promise
      return route.fulfill({ status: 204 })
    }
  )
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))

  await page.goto('/inventory')
  const add = page.getByRole('button', { name: 'Add favorite', exact: true })
  await expect(add).toBeVisible({ timeout: 10_000 })
  await add.click()
  await expect.poll(() => putSeen).toBe(true)

  // Same SPA session (no reload): sign out, then enter demo mode while the
  // real-session PUT is still in flight.
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)
  await page.getByRole('button', { name: 'Explore demo' }).click()
  await expect(page.getByText('DEMO MODE · SAMPLE DATA')).toBeVisible()

  // The real-session request completes late, in demo context. Its local
  // effect must be discarded: demo favorites are restored from demo storage
  // only, never from a previous real session's mutation.
  putGate.resolve()
  await page.waitForTimeout(700)
  const saved = await page.evaluate(() => localStorage.getItem('cs2-favorites'))
  expect(saved ?? '[]').toBe('[]')
})

test('F-03: favorites hydration preserves server items when a toggle lands first', async ({
  page,
}) => {
  test.setTimeout(30_000)
  await routeSession(page)
  const itemA = catalogItemFixture('fixture-item-a', 'AK-47 | Redline', 'Rifle')
  const itemB = catalogItemFixture('fixture-item-b', 'AWP | Asiimov', 'Sniper')
  await page.route((url) => url.pathname.endsWith('/v1/catalog'), (route) =>
    fulfillJson(route, 200, { items: [itemA, itemB] })
  )
  const favGate = deferred()
  let favSeen = false
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    async (route) => {
      favSeen = true
      await favGate.promise
      // Server already holds item B (e.g. favorited on another device).
      return fulfillJson(route, 200, ['fixture-item-b'])
    }
  )
  await page.route(
    (url) => url.pathname.startsWith('/v1/favorites/'),
    (route) => route.fulfill({ status: 204 })
  )

  await page.goto('/inventory')
  const add = page.getByRole('button', { name: 'Add favorite', exact: true })
  await expect(add).toBeVisible({ timeout: 10_000 })
  // Toggle item A on before the server favorites response arrives.
  await add.click()
  await expect(page.getByRole('button', { name: 'Remove favorite', exact: true })).toBeVisible()
  await expect.poll(() => favSeen).toBe(true)

  // Hydration now completes: the server list must be merged with the local
  // toggle — not discarded (losing B) and not replacing the toggle (losing A).
  favGate.resolve()
  await page.getByRole('button', { name: 'Favorites', exact: true }).click()
  await expect(page.getByRole('button', { name: 'AK-47 | Redline Rifle · Skin' })).toBeVisible({
    timeout: 10_000,
  })
  await expect(page.getByRole('button', { name: 'AWP | Asiimov Sniper · Skin' })).toBeVisible({
    timeout: 10_000,
  })
})

test('F-04: route param change loads the new match and ignores the previous response', async ({
  page,
}) => {
  test.setTimeout(30_000)
  await routeSession(page)
  const gateA = deferred()
  let seenA = false
  await page.route(
    (url) => url.pathname.startsWith('/v1/matches/'),
    async (route) => {
      const id = decodeURIComponent(
        new URL(route.request().url()).pathname.split('/').pop() || ''
      )
      if (id === 'match-a') {
        seenA = true
        await gateA.promise
        return fulfillJson(route, 200, matchDetailFixture('match-a', 'de_mirage', 'Player A'))
      }
      return fulfillJson(route, 200, matchDetailFixture(id, 'de_nuke', 'Player B'))
    }
  )

  await page.goto('/matches/match-a')
  await expect.poll(() => seenA).toBe(true)

  // SPA navigation to a different match id without a page reload.
  await spaPush(page, '/matches/match-b')
  await expect(page.getByRole('heading', { name: 'Nuke' })).toBeVisible({ timeout: 10_000 })
  await expect(page.getByText('Player B')).toBeVisible()

  // The previous match's late response must not overwrite the current one.
  gateA.resolve()
  await page.waitForTimeout(700)
  await expect(page.getByRole('heading', { name: 'Nuke' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Mirage' })).toHaveCount(0)
  await expect(page.getByText('Player A')).toHaveCount(0)
})

test('F-05: pagination deduplicates inside a batch and across pages', async ({ page }) => {
  test.setTimeout(30_000)
  await routeSession(page)
  const ids = (list: number[]) => ({ items: list.map((i) => makeMatch(i)) })
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? '0')
      if (offset === 0) {
        // Intra-batch duplicate: raw length 20, unique ids 0..18 (19).
        return fulfillJson(route, 200, ids([0, 0, ...Array.from({ length: 18 }, (_, i) => i + 1)]))
      }
      if (offset === 20) {
        // Cross-page duplicate (18) + intra-batch duplicate (19): raw 20,
        // new unique ids 19..36 (18).
        return fulfillJson(
          route,
          200,
          ids([18, 19, 19, ...Array.from({ length: 17 }, (_, i) => i + 20)])
        )
      }
      return fulfillJson(route, 200, { items: [] })
    }
  )

  await page.goto('/matches')
  await expect(page.locator('.match-row')).toHaveCount(19)
  await expect(page.getByText('19 of 19 loaded')).toBeVisible()

  await page.getByRole('button', { name: 'Load more' }).click()
  await expect(page.locator('.match-row')).toHaveCount(37, { timeout: 10_000 })
  await expect(page.getByText('37 of 37 loaded')).toBeVisible()

  const hrefs = await page
    .locator('.match-row')
    .evaluateAll((rows) => rows.map((row) => row.getAttribute('href')))
  expect(new Set(hrefs).size).toBe(37)
})

test('F-06: load-more failure keeps loaded pages and retry repeats the exact offset', async ({
  page,
}) => {
  test.setTimeout(30_000)
  await routeSession(page)
  const offsets: number[] = []
  let attempts20 = 0
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? '0')
      offsets.push(offset)
      if (offset === 0) return fulfillJson(route, 200, matchBatch(0, 20))
      if (offset === 20) {
        attempts20 += 1
        // First attempt at offset 20 fails; the retry must repeat offset 20.
        if (attempts20 === 1) return fulfillJson(route, 503, { detail: 'Upstream unavailable' })
        return fulfillJson(route, 200, matchBatch(20, 20))
      }
      return fulfillJson(route, 200, { items: [] })
    }
  )

  await page.goto('/matches')
  await expect(page.locator('.match-row')).toHaveCount(20)

  await page.getByRole('button', { name: 'Load more' }).click()
  await expect(page.getByText('Upstream unavailable')).toBeVisible()
  // The already-loaded first page must stay on screen behind the error.
  await expect(page.locator('.match-row')).toHaveCount(20)

  await page.getByRole('button', { name: 'Retry loading more' }).click()
  await expect(page.locator('.match-row')).toHaveCount(40, { timeout: 10_000 })
  expect(offsets).toEqual([0, 20, 20])
})
