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
  await page.route('**/v1/me/profile/refresh', (route) =>
    fulfillJson(route, 200, profileFixture)
  )
  await page.route('**/v1/favorites', (route) => fulfillJson(route, 200, []))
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
  await routeSession(page)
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
  // AUTH-01 + F-07: a failed logout must not claim success or clear local
  // state, and must honestly report the unknown status (never "still
  // active") with a persistent inline notice, not only a transient toast.
  await expect(page.getByText(/session status is unknown/)).toBeVisible()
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
  // AUTH-01/02 + F-07: 403 is a definitive pre-revocation rejection, so
  // the session is known to still be active and no uncertainty is shown.
  await expect(page.getByText(/server rejected the security token/)).toBeVisible()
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
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => fulfillJson(route, 200, matchBatch(0, 3))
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
  await routeSession(page)
  let expired = false
  let meCalls = 0
  await page.route('**/v1/me', (route) => {
    meCalls += 1
    return expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, profileFixture)
  })
  await page.route('**/v1/stats', (route) =>
    expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, statsFixture)
  )
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => (expired ? route.fulfill(unauthorized()) : fulfillJson(route, 200, matchBatch(0, 3)))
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
  await expect(page).toHaveURL(/\/welcome$/)
  expect(meCalls).toBeLessThanOrEqual(3)
})

test('a stats failure keeps the matches section visible with its own retry', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/stats', (route) =>
    fulfillJson(route, 503, { detail: 'FACEIT is not configured' })
  )
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => fulfillJson(route, 200, matchBatch(0, 3))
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
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => fulfillJson(route, 503, { detail: 'Upstream unavailable' })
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
  await page.route(
    (url) => url.pathname.endsWith('/v1/matches'),
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? '0')
      offsets.push(offset)
      // Two pages of 20 exist; anything beyond the second page is empty.
      const batch =
        offset === 0 ? matchBatch(0, 20) : offset === 20 ? matchBatch(20, 20) : { items: [] }
      return fulfillJson(route, 200, batch)
    }
  )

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
  await expect(page.getByText(/loaded so far, not your entire FACEIT history/)).toBeVisible()

  // The backend rejects offsets above 1000; once reached, Load more stops.
  await expect(page.getByRole('button', { name: 'Load more' })).toBeVisible()
})

// Use real network interception, not wall-clock delays. The probe observes the
// running Pinia actions (and router) only in tests, allowing assertions after
// an old action actually settles rather than merely after a fixed sleep.
type Probe = {
  store: {
    profile: Profile | null
    authStatus: string
    favorites: string[]
    favoritesReady: boolean
    toast: string
    refreshProfile(): Promise<Profile | null>
    toggleFavorite(id: string): Promise<void>
    api(path: string): Promise<unknown>
    beginSteamLogin(): void
  }
  router: { push(path: string): Promise<unknown> }
  started: string[]
  settled: string[]
  navigations: string[]
}
declare global {
  interface Window {
    regressionProbe: Probe
  }
}

async function installProbe(page: Page) {
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  await page.evaluate(() => {
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: {
          globalProperties: {
            $pinia: {
              _s: Map<
                string,
                Probe['store'] & {
                  $onAction(
                    callback: (action: {
                      name: string
                      args: unknown[]
                      after: (callback: () => void) => void
                      onError: (callback: () => void) => void
                    }) => void
                  ): void
                }
              >
            }
            $router: Probe['router'] & { afterEach(callback: (to: { path: string }) => void): void }
          }
        }
      }
    }
    const { $pinia, $router } = root.__vue_app__.config.globalProperties
    const store = $pinia._s.get('companion')!
    const started: string[] = [],
      settled: string[] = [],
      navigations: string[] = []
    store.$onAction(({ name, args, after, onError }) => {
      const label = name + ':' + String(args[0] ?? '')
      started.push(label)
      const record = () => settled.push(label)
      after(record)
      onError(record)
    })
    $router.afterEach((to) => navigations.push(to.path))
    window.regressionProbe = { store, router: $router, started, settled, navigations }
  })
}

function deferred() {
  let release!: () => void
  const promise = new Promise<void>((resolve) => {
    release = resolve
  })
  return { promise, release, resolve: release }
}

const item: CatalogItem = {
  id: 'ak47-redline',
  name: 'AK-47 | Redline',
  weapon: 'Rifle',
  rarity: 'Classified',
  exterior: 'Field-Tested',
  image: '/skins/ak47-redline.png',
  owned: false,
  price: null,
}
async function routeCatalog(page: Page) {
  await page.route(
    (url) => url.pathname === '/v1/catalog',
    (route) => fulfillJson(route, 200, { items: [item] })
  )
}
async function snapshot(page: Page) {
  return page.evaluate(() => {
    const { store, navigations } = window.regressionProbe
    return {
      profile: store.profile,
      authStatus: store.authStatus,
      favorites: [...store.favorites],
      favoritesReady: store.favoritesReady,
      toast: store.toast,
      navigations: [...navigations],
      savedFavorites: localStorage.getItem('cs2-favorites'),
      savedDemo: localStorage.getItem('cs2-demo'),
    }
  })
}

// Delayed initialization must not block first render or allow a mutation to
// guess at existing state. The authoritative GET establishes membership first.
test('a delayed favorites hydration completes before a queued toggle', async ({ page }) => {
  await routeSession(page)
  await routeCatalog(page)
  const hydration = deferred()
  let started = false
  const writes: string[] = []
  await page.route('**/v1/favorites', async (route) => {
    started = true
    await hydration.promise
    await fulfillJson(route, 200, ['remote-item', 'remote-item'])
  })
  await page.route('**/v1/favorites/*', (route) => {
    writes.push(route.request().method())
    return route.fulfill({ status: 204 })
  })
  try {
    await page.goto('/inventory/catalog')
    await installProbe(page)
    await expect.poll(() => started).toBe(true)
    await expect(page.getByRole('button', { name: 'Toggle favorite' })).toBeVisible()
    const action = page.evaluate((id) => window.regressionProbe.store.toggleFavorite(id), item.id)
    await expect
      .poll(() => page.evaluate(() => window.regressionProbe.started))
      .toContain('toggleFavorite:' + item.id)
    expect(writes).toEqual([])
    hydration.release()
    await action
    expect(writes).toEqual(['PUT'])
    expect((await snapshot(page)).favorites).toEqual(['remote-item', item.id])
    await expect(page.getByRole('button', { name: 'Remove favorite' })).toBeVisible()
  } finally {
    hydration.release()
  }
})

test('late profile refresh after confirmed logout cannot restore identity', async ({ page }) => {
  await routeSession(page)
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  await page.goto('/profile')
  await installProbe(page)
  const pending = deferred()
  let requested = false
  await page.route('**/v1/me', async (route) => {
    requested = true
    await pending.promise
    await fulfillJson(route, 200, { ...profileFixture, nickname: 'Late profile' })
  })
  const refresh = page.evaluate(() => window.regressionProbe.store.refreshProfile())
  try {
    await expect.poll(() => requested).toBe(true)
    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page).toHaveURL(/\/welcome$/)
    pending.release()
    expect(await refresh).toBeNull()
    expect(await snapshot(page)).toMatchObject({
      profile: null,
      authStatus: 'anonymous',
      favorites: [],
      savedFavorites: null,
      savedDemo: null,
    })
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  } finally {
    pending.release()
  }
})

test('simultaneous authenticated 401s expire the session only once', async ({ page }) => {
  await routeSession(page)
  await page.goto('/profile')
  await installProbe(page)
  const pending = deferred()
  const requests: string[] = []
  await page.route(
    (url) => ['/v1/stats', '/v1/matches', '/v1/notifications'].includes(url.pathname),
    async (route) => {
      requests.push(new URL(route.request().url()).pathname)
      await pending.promise
      await route.fulfill(unauthorized())
    }
  )
  const results = page.evaluate(() =>
    Promise.allSettled(
      ['/v1/stats', '/v1/matches', '/v1/notifications'].map((path) =>
        window.regressionProbe.store.api(path)
      )
    ).then((all) => all.map((r) => r.status))
  )
  try {
    await expect.poll(() => requests.length).toBe(3)
    pending.release()
    expect(await results).toEqual(['rejected', 'rejected', 'rejected'])
    await expect(page).toHaveURL(/\/welcome$/)
    expect(await snapshot(page)).toMatchObject({
      profile: null,
      authStatus: 'anonymous',
      favorites: [],
      navigations: ['/welcome'],
      savedDemo: null,
      savedFavorites: null,
    })
    await expect(page.getByText('Your session expired. Please sign in again.')).toBeVisible()
  } finally {
    pending.release()
  }
})

for (const status of [204, 503] as const) {
  test(`queued and in-flight favorites are fenced off on logout (late ${status})`, async ({
    page,
  }) => {
    await routeSession(page)
    await routeCatalog(page)
    await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
    await page.goto('/inventory/catalog')
    await installProbe(page)
    await expect(page.getByRole('button', { name: 'Add favorite' })).toBeVisible()
    const pending = deferred()
    const writes: string[] = []
    await page.route('**/v1/favorites/*', async (route) => {
      writes.push(route.request().method())
      await pending.promise
      // A stale failure must not overwrite a new session's toast either.
      if (status === 204) await route.fulfill({ status: 204 })
      else await fulfillJson(route, 503, { detail: 'Old favorite failure' })
    })
    const old = page.evaluate((id) => {
      const { store } = window.regressionProbe
      return Promise.all([store.toggleFavorite(id), store.toggleFavorite(id)])
    }, item.id)
    try {
      await expect.poll(() => writes.length).toBe(1)
      await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
      await page.getByRole('button', { name: 'Sign out' }).click()
      await expect(page).toHaveURL(/\/welcome$/)
      pending.release()
      await old
      expect(writes).toEqual(['PUT'])
      const state = await snapshot(page)
      expect(state.profile).toBeNull()
      expect(state.toast).not.toContain('Old favorite failure')
      expect(state).toMatchObject({
        authStatus: 'anonymous',
        favorites: [],
        favoritesReady: false,
        savedDemo: null,
        savedFavorites: null,
      })
      await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
    } finally {
      pending.release()
    }
  })
}

for (const lateStatus of [204, 503] as const) {
  test(`an account switch never lets the previous account's queued favorites write into the new session (late ${lateStatus})`, async ({
    page,
  }) => {
    let currentUser = 'A'
    const profileA = { ...profileFixture, steamId: '76561198000000001', csrf: 'csrf-a', nickname: 'Account A' }
    const profileB = { ...profileFixture, steamId: '76561198000000002', csrf: 'csrf-b', nickname: 'Account B' }
    await page.route('**/v1/me', (route) =>
      fulfillJson(route, 200, currentUser === 'A' ? profileA : profileB)
    )
    await page.route(
      (url) => url.pathname === '/v1/favorites',
      (route) => fulfillJson(route, 200, [])
    )
    await routeCatalog(page)
    await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))

    const writes: { csrf: string; method: string }[] = []
    const firstPutGate = deferred()
    const oldPutSettled = deferred()
    await page.route('**/v1/favorites/*', async (route) => {
      const csrf = route.request().headers()['x-csrf-token'] ?? ''
      writes.push({ csrf, method: route.request().method() })
      if (csrf === 'csrf-a') {
        await firstPutGate.promise
        try {
          if (lateStatus === 204) await route.fulfill({ status: 204 })
          else await fulfillJson(route, 503, { detail: 'Old favorite failure' })
        } catch {
          // Old request's browser context navigated away — server attempt still tracked.
        }
        oldPutSettled.release()
        return
      }
      await route.fulfill({ status: 204 })
    })

    await page.goto('/inventory/catalog')
    await installProbe(page)
    await expect(page.getByRole('button', { name: 'Add favorite' })).toBeVisible()

    const oldWrites = page.evaluate((id) => {
      const { store } = window.regressionProbe
      return Promise.all([store.toggleFavorite(id), store.toggleFavorite(id)])
    }, item.id)
    // This test intentionally navigates away while the old write is pending.
    // Handle the expected context-destruction rejection immediately; the
    // original promise is still awaited below and all write assertions remain.
    oldWrites.catch(() => {})
    try {
      await expect.poll(() => writes.length).toBe(1)

      // Sign out of account A, then sign in to account B through a fresh Steam session load.
      await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
      await page.getByRole('button', { name: 'Sign out' }).click()
      await expect(page).toHaveURL(/\/welcome$/)
      currentUser = 'B'
      await page.goto('/inventory/catalog')
      await expect(page.getByRole('button', { name: 'Add favorite' })).toBeVisible()

      // Account B toggles the same item while A's write is still stuck in flight.
      // B must NOT wait on A's pendingFavoriteToggles queue.
      await page.getByRole('button', { name: 'Add favorite' }).click()
      await expect(page.getByRole('button', { name: 'Remove favorite' })).toBeVisible()

      firstPutGate.release()
      await oldPutSettled.promise
      await oldWrites.catch(() => {})

      expect(writes).toEqual([
        { csrf: 'csrf-a', method: 'PUT' },
        { csrf: 'csrf-b', method: 'PUT' },
      ])
      // B's own toggle is still the only active favorite on B's screen.
      await expect(page.getByRole('button', { name: 'Remove favorite' })).toBeVisible()
      await page.getByRole('button', { name: 'Favorites', exact: true }).click()
      await expect(page.locator('.catalog-row')).toHaveCount(1)
      expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
      expect(await page.evaluate(() => localStorage.getItem('cs2-demo'))).toBeNull()
    } finally {
      firstPutGate.release()
    }
  })
}

test('toggles queued during hydration are fenced off when beginning Steam login', async ({ page }) => {
  await page.route('**/v1/me', (route) => fulfillJson(route, 200, profileFixture))
  await routeCatalog(page)
  const hydration = deferred()
  let hydrationRequested = false
  await page.route('**/v1/favorites', async (route) => {
    hydrationRequested = true
    await hydration.promise
    await fulfillJson(route, 200, ['late-server-item'])
  })
  const writes: string[] = []
  await page.route('**/v1/favorites/*', (route) => {
    writes.push(route.request().method())
    return route.fulfill({ status: 204 })
  })

  await page.goto('/inventory/catalog')
  await installProbe(page)
  await expect(page.getByRole('button', { name: 'Toggle favorite' })).toBeVisible()
  const queued = page.evaluate((id) => {
    const { store } = window.regressionProbe
    return Promise.all([store.toggleFavorite(id), store.toggleFavorite(id)])
  }, item.id)
  try {
    await expect.poll(() => hydrationRequested).toBe(true)
    await expect
      .poll(() =>
        page.evaluate(
          (key) => window.regressionProbe.started.filter((l) => l === key).length,
          'toggleFavorite:' + item.id
        )
      )
      .toBe(2)
    expect(writes).toEqual([])

    await page.evaluate(() => window.regressionProbe.store.beginSteamLogin())
    hydration.release()
    await queued

    expect(writes).toEqual([])
    const state = await snapshot(page)
    expect(state.profile).toBeNull()
    expect(state.favorites).toEqual([])
    expect(state.favoritesReady).toBe(false)
  } finally {
    hydration.release()
  }
})

test('failed hydration blocks writes; retry uses existing server favorites', async ({ page }) => {
  await routeSession(page)
  await routeCatalog(page)
  let loads = 0
  let recovered = false
  const writes: string[] = []
  await page.route('**/v1/favorites', (route) => {
    loads++
    return recovered
      ? fulfillJson(route, 200, [item.id, 'keep'])
      : fulfillJson(route, 503, { detail: 'Unavailable' })
  })
  await page.route('**/v1/favorites/*', (route) => {
    writes.push(route.request().method())
    return route.fulfill({ status: 204 })
  })
  await page.goto('/inventory/catalog')
  await installProbe(page)
  await expect.poll(() => loads).toBeGreaterThanOrEqual(1)
  await page.evaluate((id) => window.regressionProbe.store.toggleFavorite(id), item.id)
  expect(writes).toEqual([])
  expect((await snapshot(page)).favoritesReady).toBe(false)
  await expect(page.getByText(/Could not load favorites/)).toBeVisible()
  recovered = true
  await page.evaluate((id) => window.regressionProbe.store.toggleFavorite(id), item.id)
  expect(writes).toEqual(['DELETE'])
  expect(await snapshot(page)).toMatchObject({ favoritesReady: true, favorites: ['keep'] })
  await expect(page.getByRole('button', { name: 'Add favorite' })).toBeVisible()
})

test('match A finishing after route changes to match B cannot replace B', async ({ page }) => {
  await routeSession(page)
  const pending = deferred()
  let aRequested = false
  await page.route('**/v1/matches/fixture-match-0', async (route) => {
    aRequested = true
    await pending.promise
    await fulfillJson(route, 200, { ...makeMatch(0), players: [], eloChange: null, timeline: null })
  })
  await page.route('**/v1/matches/fixture-match-1', (route) =>
    fulfillJson(route, 200, { ...makeMatch(1), players: [], eloChange: null, timeline: null })
  )
  // Start on profile to register the probe before either request begins.
  await page.goto('/profile')
  await installProbe(page)
  try {
    await page.evaluate(() => window.regressionProbe.router.push('/matches/fixture-match-0'))
    await expect.poll(() => aRequested).toBe(true)
    await page.evaluate(() => window.regressionProbe.router.push('/matches/fixture-match-1'))
    await expect(page.getByRole('heading', { name: 'Mirage' })).toBeVisible()
    pending.release()
    await expect
      .poll(() => page.evaluate(() => window.regressionProbe.settled))
      .toContain('api:/v1/matches/fixture-match-0')
    await expect(page.getByRole('heading', { name: 'Mirage' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Dust II' })).toHaveCount(0)
    await expect(page).toHaveURL(/fixture-match-1$/)
  } finally {
    pending.release()
  }
})

test('pagination deduplicates within and across batches and retries the failed offset', async ({
  page,
}) => {
  await routeSession(page)
  const offsets: number[] = []
  let failed = false
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset'))
      offsets.push(offset)
      if (offset === 0)
        return fulfillJson(route, 200, { items: [...matchBatch(0, 19).items, makeMatch(0)] })
      if (offset === 20 && !failed) {
        failed = true
        return fulfillJson(route, 503, { detail: 'Page unavailable' })
      }
      if (offset === 20)
        return fulfillJson(route, 200, {
          items: [makeMatch(18), ...matchBatch(19, 18).items, makeMatch(19)],
        })
      return fulfillJson(route, 200, { items: [makeMatch(37)] })
    }
  )
  await page.goto('/matches')
  const rows = page.locator('.match-row')
  const more = page.getByRole('button', { name: 'Load more' })
  await expect(rows).toHaveCount(19)
  await more.click()
  await expect(page.getByRole('alert')).toHaveText('Page unavailable')
  await expect(rows).toHaveCount(19)
  await more.click()
  await expect(rows).toHaveCount(37)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await more.click()
  await expect(rows).toHaveCount(38)
  await expect(more).toHaveCount(0)
  expect(offsets).toEqual([0, 20, 20, 40])
  expect(
    await rows.evaluateAll((elements) => elements.map((el) => el.getAttribute('href')))
  ).toEqual(Array.from({ length: 38 }, (_, index) => `/matches/fixture-match-${index}`))
})

test('a full raw batch at offset 1000 stops pagination without requesting 1020', async ({
  page,
}) => {
  test.setTimeout(60_000)
  await routeSession(page)
  const offsets: number[] = []
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset'))
      offsets.push(offset)
      // Raw full pages with duplicates: keep the DOM small while exercising the
      // real UI and each request up to the exact API boundary.
      return fulfillJson(route, 200, { items: Array.from({ length: 20 }, () => makeMatch(offset)) })
    }
  )
  await page.goto('/matches')
  const more = page.getByRole('button', { name: 'Load more' })
  const rows = page.locator('.match-row')
  await expect(rows).toHaveCount(1)
  for (let offset = 20; offset <= 1000; offset += 20) {
    await expect(more).toBeEnabled()
    await more.evaluate((button: HTMLButtonElement) => button.click())
    await expect(rows).toHaveCount(offset / 20 + 1)
  }
  await expect(more).toHaveCount(0)
  expect(offsets).toEqual(Array.from({ length: 51 }, (_, index) => 20 * index))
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

test('F-02: a favorite toggle completing after logout and account switch cannot mutate the new session', async ({
  page,
}) => {
  test.setTimeout(30_000)
  const profileA = { ...profileFixture, steamId: '76561198000000011', csrf: 'csrf-a', nickname: 'Account A' }
  const profileB = { ...profileFixture, steamId: '76561198000000022', csrf: 'csrf-b', nickname: 'Account B' }
  let who: 'A' | 'B' = 'A'
  await page.route('**/v1/me', (route) =>
    fulfillJson(route, 200, who === 'A' ? profileA : profileB)
  )
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    (route) => {
      if (route.request().method() === 'GET') return fulfillJson(route, 200, [])
      return route.fallback()
    }
  )
  const catalogItem = catalogItemFixture('fixture-item-0', 'AK-47 | Redline')
  await page.route((url) => url.pathname.endsWith('/v1/catalog'), (route) =>
    fulfillJson(route, 200, { items: [catalogItem] })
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

  await page.goto('/inventory/catalog')
  const add = page.getByRole('button', { name: 'Add favorite', exact: true })
  await expect(add).toBeVisible({ timeout: 10_000 })
  await add.click()
  await expect.poll(() => putSeen).toBe(true)

  // Same SPA session (no full-page reload): user A signs out while their PUT
  // is still in flight, then user B's session is verified on this device.
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()

  who = 'B'
  await page.evaluate(async () => {
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: {
          globalProperties: {
            $pinia: {
              _s: Map<string, { ensureSession(force?: boolean): Promise<string> }>
            }
            $router: { push(path: string): Promise<unknown> }
          }
        }
      }
    }
    const { $pinia, $router } = root.__vue_app__.config.globalProperties
    await $pinia._s.get('companion')!.ensureSession(true)
    await $router.push('/inventory/catalog')
  })
  await expect(page.getByRole('heading', { name: 'Skin catalog' })).toBeVisible()
  await expect(add).toBeVisible({ timeout: 10_000 })

  // Account A's old request completes late, in account B's context. Its local
  // effect must be discarded: B's favorites are unchanged and nothing is
  // written to persistent storage.
  putGate.resolve()
  await expect(add).toBeVisible()
  expect(await page.getByRole('button', { name: 'Remove favorite' }).count()).toBe(0)
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
  expect(await page.evaluate(() => localStorage.getItem('cs2-demo'))).toBeNull()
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

  await page.goto('/inventory/catalog')
  // While hydration is pending the toggle cannot guess membership yet.
  const toggle = page.getByRole('button', { name: 'Toggle favorite' })
  await expect(toggle).toBeVisible({ timeout: 10_000 })
  await expect.poll(() => favSeen).toBe(true)
  // Queue the toggle before the server favorites response arrives.
  await toggle.click()

  // Hydration completes first (authoritative membership), then the queued
  // toggle applies on top of it: the server item B is preserved and the
  // local toggle A is not lost.
  favGate.resolve()
  await expect(page.getByRole('button', { name: 'Remove favorite', exact: true })).toBeVisible({
    timeout: 10_000,
  })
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

test('sessionUncertain survives a pre-uncertain refresh; only fresh validation reconciles it', async ({
  page,
}) => {
  test.setTimeout(30_000)
  const firstRefreshGate = deferred()
  let meCalls = 0
  let firstRefreshSeen = false
  let meMode: 'success' | '401' = 'success'
  await page.route('**/v1/me', async (route) => {
    meCalls += 1
    if (meCalls === 1) return fulfillJson(route, 200, profileFixture)
    if (meCalls === 2) {
      // Refresh initiated BEFORE any logout attempt; held by the test and
      // released only after the uncertain logout outcome has been recorded.
      firstRefreshSeen = true
      await firstRefreshGate.promise
      return fulfillJson(route, 200, profileFixture)
    }
    return meMode === '401' ? route.fulfill(unauthorized()) : fulfillJson(route, 200, profileFixture)
  })
  await page.route('**/v1/accounts/faceit', (route) => route.fulfill({ status: 204 }))
  // Every logout attempt in this test fails at the network layer.
  await page.route('**/v1/auth/logout', (route) => route.abort())

  const notice = page.getByText(/Sign-out status unconfirmed/)
  const connect = page.getByRole('button', { name: 'Connect', exact: true })
  const signOut = page.getByRole('button', { name: 'Sign out' })

  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Session Fixture' })).toBeVisible()

  // Start a profile refresh (Connect -> POST -> GET /v1/me) and hold it.
  await connect.click()
  await expect.poll(() => firstRefreshSeen).toBe(true)

  // Logout with an uncertain network outcome while the refresh is in flight.
  await signOut.click()
  await expect(page.getByText(/session status is unknown/)).toBeVisible()
  await expect(notice).toBeVisible()

  // The pre-uncertain refresh now succeeds late. It predates the uncertain
  // outcome, so it must NOT reconcile it. The Connect button re-enabling
  // (busy flag cleared in connect()'s finally) is the deterministic signal
  // that the refresh action has fully settled — no sleeps involved.
  firstRefreshGate.resolve()
  await expect(connect).toBeEnabled()
  await expect(notice).toBeVisible()

  // A fresh validation initiated AFTER the uncertain outcome succeeds and
  // reconciles the state: the persistent notice disappears.
  await connect.click()
  await expect.poll(() => meCalls).toBeGreaterThanOrEqual(3)
  await expect(connect).toBeEnabled()
  await expect(notice).toHaveCount(0)

  // Enter an uncertain state again, then validate freshly with a 401: the
  // session must be invalidated and the user sent to Welcome.
  await signOut.click()
  await expect(notice).toBeVisible()
  meMode = '401'
  await connect.click()
  await expect.poll(() => meCalls).toBeGreaterThanOrEqual(4)
  await expect(page).toHaveURL(/\/welcome$/, { timeout: 10_000 })
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Session Fixture' })).toHaveCount(0)
})
