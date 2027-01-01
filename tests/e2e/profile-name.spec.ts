import { test, expect, type Page, type Route } from '@playwright/test'
import type { Profile } from '../../packages/types'

/**
 * Real Steam persona-name display across the app.
 *
 * All backend responses are intercepted at the network layer, exactly like
 * the session-hardening suite, so these tests verify client behaviour
 * hermetically: the shared identity source, skeleton/error/retry states,
 * Steam name changes, weak-network recovery, Unicode/long names and account
 * switching without leaking the previous account's identity.
 */

function profile(overrides: Partial<Profile> = {}): Profile {
  return {
    id: 1,
    nickname: 'm0NESY',
    avatar: '',
    steamId: '76561198000000000',
    faceitId: null,
    csrf: 'fixture-csrf',
    settings: { theme: 'dark' },
    profileAvailable: true,
    profileSyncedAt: new Date().toISOString(),
    ...overrides,
  }
}

const json = (status: number, body: unknown) => ({
  status,
  contentType: 'application/json',
  body: JSON.stringify(body),
})

function fulfillJson(route: Route, status: number, body: unknown) {
  return route.fulfill(json(status, body))
}

/** Register an authenticated session whose /v1/me returns `profile`. */
async function routeSession(
  page: Page,
  options: {
    me?: () => Profile | { status: number; detail: string }
    refresh?: () => { status: number; body?: Profile; detail?: string }
  } = {}
) {
  await page.route('**/v1/me', (route) => {
    const result = options.me ? options.me() : profile()
    if ('status' in result) return fulfillJson(route, result.status, { detail: result.detail })
    return fulfillJson(route, 200, result)
  })
  await page.route('**/v1/me/profile/refresh', (route) => {
    const result = options.refresh
      ? options.refresh()
      : { status: 200, body: profile() }
    if (result.status !== 200) {
      return fulfillJson(route, result.status, { detail: result.detail || 'Steam profile unavailable' })
    }
    return fulfillJson(route, 200, result.body)
  })
  await page.route('**/v1/favorites', (route) => fulfillJson(route, 200, []))
  await page.route('**/v1/stats', (route) =>
    fulfillJson(route, 200, {
      source: 'faceit',
      kd: '1.20',
      winRate: '58',
      hs: '47',
      elo: 1500,
      level: 6,
    })
  )
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => fulfillJson(route, 200, { items: [] })
  )
}

test('Dashboard and Profile show the real Steam persona name without duplicating it in the header', async ({ page }) => {
  await routeSession(page)
  await page.goto('/')
  await expect(page.locator('.app-header')).not.toContainText('m0NESY')
  await expect(page.locator('.header-identity, .header-name, .header-avatar')).toHaveCount(0)
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  // The old fabricated placeholder never appears.
  await expect(page.getByText('Steam Player')).toHaveCount(0)
  await expect(page.getByText('Steam player')).toHaveCount(0)

  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText('m0NESY')
  await expect(page.locator('.profile-card')).toContainText('76561198000000000')
  await expect(page.getByText('No account connected')).toHaveCount(0)
  await expect(page.getByText('Demo Player')).toHaveCount(0)
})

test('real Steam avatar renders and falls back to the persona initial', async ({ page }) => {
  await routeSession(page, {
    me: () => profile({ avatar: 'https://avatars.test/real.jpg' }),
  })
  // Avatar host is unreachable in tests; the component must fall back to "M".
  await page.route('https://avatars.test/**', (route) => route.abort())
  await page.goto('/')
  await expect(page.locator('.player-intro .avatar')).toHaveText('M')
  await expect(page.locator('.player-intro .avatar img')).toHaveCount(0)
})

test('long, Unicode and special-character Steam names render intact and fit the phone viewport', async ({
  page,
}) => {
  const name = '★ xX_Dr4g0n-Sl4y3r [VIP] 玩家名字 🎯 Ω≈ç√∫ — Very Long Steam Persona Name 2026 ★'
  await routeSession(page, { me: () => profile({ nickname: name }) })
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText(name)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true
  )
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText(name)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true
  )
})

test('a skeleton is shown while the real name is still being fetched', async ({ page }) => {
  // /v1/me returns a session with no stored name; the Steam refresh stays
  // pending so the skeleton state is observable.
  let release!: () => void
  const pending = new Promise<void>((resolve) => (release = resolve))
  await routeSession(page, {
    me: () => profile({ nickname: '', profileAvailable: false, profileSyncedAt: null }),
  })
  await page.route('**/v1/me/profile/refresh', async (route) => {
    await pending
    await fulfillJson(route, 200, profile({ nickname: 'm0NESY' }))
  })
  await page.goto('/')
  await expect(page.locator('.app-header .player-name-skeleton')).toHaveCount(0)
  await expect(page.locator('.player-identity h1 .player-name-skeleton')).toBeVisible()
  // No fabricated name is ever rendered while loading.
  await expect(page.getByText('Steam Player')).toHaveCount(0)
  release()
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await expect(page.locator('.app-header')).not.toContainText('m0NESY')
})

test('saved profile name is kept while a Steam refresh is in flight', async ({ page }) => {
  let release!: () => void
  const pending = new Promise<void>((resolve) => (release = resolve))
  let refreshRequests = 0
  await page.route('**/v1/me', (route) =>
    fulfillJson(
      route,
      200,
      profile({ profileSyncedAt: '2020-01-01T00:00:00Z' })
    )
  )
  await page.route('**/v1/me/profile/refresh', async (route) => {
    refreshRequests += 1
    await pending
    await fulfillJson(route, 200, profile({ nickname: 'Updated Name' }))
  })
  await page.route('**/v1/favorites', (route) => fulfillJson(route, 200, []))
  await page.goto('/')
  // The stored name renders immediately; the stale profile triggers a refresh.
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await expect.poll(() => refreshRequests).toBe(1)
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  release()
  // The Steam name change is reflected in the dashboard after the sync completes.
  await expect(page.locator('.player-identity h1')).toHaveText('Updated Name')
  await expect(page.locator('.app-header')).not.toContainText('Updated Name')
})

test('a Steam name change reaches the dashboard and profile after sync', async ({ page }) => {
  let currentName = 'Old Steam Name'
  await routeSession(page, {
    me: () => profile({ nickname: 'Old Steam Name', profileSyncedAt: '2020-01-01T00:00:00Z' }),
    refresh: () => ({ status: 200, body: profile({ nickname: currentName }) }),
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('Old Steam Name')

  currentName = 'New Steam Name'
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'Update from Steam' }).click()
  await expect(page.getByText('Steam profile updated')).toBeVisible()
  await expect(page.locator('.profile-card h2')).toHaveText('New Steam Name')
  await expect(page.locator('.app-header')).not.toContainText('New Steam Name')
  await page.getByRole('navigation').getByRole('link', { name: 'Home' }).click()
  await expect(page.locator('.player-identity h1')).toHaveText('New Steam Name')
})

test('session restore keeps the real name and refreshes it when stale', async ({ page }) => {
  let refreshes = 0
  await routeSession(page, {
    me: () => profile({ profileSyncedAt: '2020-01-01T00:00:00Z' }),
    refresh: () => {
      refreshes += 1
      return { status: 200, body: profile() }
    },
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await expect.poll(() => refreshes).toBe(1)
  // A page reload restores the session through /v1/me again.
  await page.reload()
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await expect.poll(() => refreshes).toBe(2)
})

test('a fresh stored profile does not trigger an unnecessary refresh', async ({ page }) => {
  let refreshes = 0
  await routeSession(page, {
    refresh: () => {
      refreshes += 1
      return { status: 200, body: profile() }
    },
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await page.waitForTimeout(400)
  expect(refreshes).toBe(0)
})

test('Steam API failure keeps the last valid name and shows it everywhere', async ({ page }) => {
  await routeSession(page, {
    me: () => profile({ nickname: 'Last Valid Name', profileSyncedAt: '2020-01-01T00:00:00Z' }),
    refresh: () => ({ status: 502, detail: 'Steam profile unavailable; try again' }),
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('Last Valid Name')
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText('Last Valid Name')
})

test('a failed Steam lookup with no previous name shows an error with working retry', async ({
  page,
}) => {
  let fail = true
  await routeSession(page, {
    me: () =>
      profile({
        nickname: '',
        profileAvailable: false,
        profileSyncedAt: null,
      }),
    refresh: () =>
      fail
        ? { status: 502, detail: 'Steam profile unavailable; try again' }
        : { status: 200, body: profile({ nickname: 'Recovered Steam Name' }) },
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('Steam profile unavailable')
  await expect(page.getByText('Steam Player')).toHaveCount(0)
  const retry = page.getByRole('button', { name: 'Try again' })
  await expect(retry).toBeVisible()

  fail = false
  await retry.click()
  await expect(page.locator('.player-identity h1')).toHaveText('Recovered Steam Name')
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
})

test('a timed-out Steam refresh shows an error state and recovers on retry', async ({ page }) => {
  let calls = 0
  let release!: () => void
  const gate = new Promise<void>((resolve) => (release = resolve))
  await routeSession(page, {
    me: () => profile({ nickname: '', profileAvailable: false, profileSyncedAt: null }),
  })
  await page.route('**/v1/me/profile/refresh', async (route) => {
    calls += 1
    if (calls === 1) {
      // Simulate a dropped mobile connection mid-refresh.
      await gate
      return route.abort('timedout')
    }
    await fulfillJson(route, 200, profile({ nickname: 'Recovered After Timeout' }))
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1 .player-name-skeleton')).toBeVisible()
  release()
  await expect(page.locator('.player-identity h1')).toHaveText('Steam profile unavailable')
  await expect(page.locator('.profile-retry')).toBeVisible()
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.locator('.player-identity h1')).toHaveText('Recovered After Timeout')
})

test('logging out and signing in as another account shows no previous identity', async ({ page }) => {
  let account = 'First Account'
  await routeSession(page, {
    me: () => profile({ nickname: account }),
    refresh: () => ({ status: 200, body: profile({ nickname: account }) }),
  })
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('First Account')

  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText('First Account')
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByText('First Account')).toHaveCount(0)
  await expect(page.locator('.app-header')).toHaveCount(0)

  account = 'Second Account'
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('Second Account')
  await expect(page.getByText('First Account')).toHaveCount(0)
})

test('an expired session clears the previous account identity before welcome', async ({ page }) => {
  let expired = false
  let expiredStatsRequests = 0
  await routeSession(page, {
    me: () => (expired ? { status: 401, detail: 'Token expired' } : profile()),
    refresh: () => (expired ? { status: 401, detail: 'Token expired' } : { status: 200, body: profile() }),
  })
  // Registered after routeSession so this rule wins for /v1/stats.
  await page.route('**/v1/stats', (route) => {
    if (expired) {
      expiredStatsRequests += 1
      return fulfillJson(route, 401, { detail: 'Token expired' })
    }
    return fulfillJson(route, 200, {
      source: 'faceit',
      kd: '1.20',
      winRate: '58',
      hs: '47',
      elo: 1500,
      level: 6,
    })
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  // Let the dashboard request finish before expiring: an in-flight home request
  // could legitimately clear the shell before Playwright clicks the Stats link.
  await expect(page.locator('.rank-level strong')).toHaveText('6')
  expired = true
  await page.getByRole('navigation').getByRole('link', { name: 'Stats' }).click()
  await expect.poll(() => expiredStatsRequests).toBeGreaterThan(0)
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByText('m0NESY')).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
})

test('a Steam refresh finishing after logout cannot restore the previous identity', async ({
  page,
}) => {
  let release!: () => void
  const pending = new Promise<void>((resolve) => (release = resolve))
  await routeSession(page, {
    me: () => profile({ profileSyncedAt: '2020-01-01T00:00:00Z' }),
  })
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  let refreshRequested = false
  await page.route('**/v1/me/profile/refresh', async (route) => {
    refreshRequested = true
    await pending
    await fulfillJson(route, 200, profile({ nickname: 'Late Steam Refresh' }))
  })
  await page.goto('/')
  await expect.poll(() => refreshRequested).toBe(true)
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')

  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)
  release()
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByText('Late Steam Refresh')).toHaveCount(0)
  await expect(page.getByText('m0NESY')).toHaveCount(0)
})

test('repeated focus events do not re-request Steam while the profile is fresh', async ({
  page,
}) => {
  let refreshes = 0
  await routeSession(page, {
    me: () => profile({ profileSyncedAt: new Date().toISOString() }),
    refresh: () => {
      refreshes += 1
      return { status: 200, body: profile() }
    },
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  for (let i = 0; i < 4; i += 1) {
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  }
  await page.waitForTimeout(300)
  // Fresh profile: no Steam call at all.
  expect(refreshes).toBe(0)
})

test('a failed Steam refresh backs off instead of hammering Steam on every focus', async ({
  page,
}) => {
  let refreshes = 0
  await routeSession(page, {
    me: () => profile({ profileSyncedAt: '2020-01-01T00:00:00Z' }),
    refresh: () => {
      refreshes += 1
      return { status: 502, detail: 'Steam profile unavailable; try again' }
    },
  })
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('m0NESY')
  await expect.poll(() => refreshes).toBe(1)
  for (let i = 0; i < 3; i += 1) {
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  }
  await page.waitForTimeout(300)
  // Automatic syncs respect the failure backoff: still only one Steam call.
  expect(refreshes).toBe(1)
})

test('a refresh response for a different Steam account never replaces the identity', async ({
  page,
}) => {
  await routeSession(page, {
    me: () => profile({ nickname: 'Account One', steamId: '76561198000000001' }),
  })
  await page.route('**/v1/me/profile/refresh', (route) =>
    fulfillJson(
      route,
      200,
      profile({ nickname: 'Wrong Account', steamId: '76561198000000009' })
    )
  )
  await page.goto('/')
  await expect(page.locator('.player-identity h1')).toHaveText('Account One')
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'Update from Steam' }).click()
  await page.waitForTimeout(300)
  await expect(page.locator('.profile-card h2')).toHaveText('Account One')
  await expect(page.getByText('Wrong Account')).toHaveCount(0)
})

test('Profile switches verified accounts and starts an additional Steam login', async ({ page }) => {
  const other = profile({ id: 2, steamId: '76561198000000022', nickname: 'Second', csrf: 'second' })
  let current = profile()
  await routeSession(page, { me: () => current, refresh: () => ({ status: 200, body: current }) })
  await page.route('**/v1/accounts/steam', route => fulfillJson(route, 200, { accounts: [profile(), other], maxAccounts: 5 }))
  await page.route('**/v1/accounts/steam/*/switch', route => {
    expect(route.request().method()).toBe('POST')
    expect(route.request().headers()['x-csrf-token']).toBe(current.csrf)
    current = other
    return fulfillJson(route, 200, { ok: true })
  })
  await page.route('**/v1/accounts/steam/add', route => {
    expect(route.request().headers()['x-csrf-token']).toBe(other.csrf)
    return fulfillJson(route, 200, { url: 'https://steamcommunity.com/openid/login' })
  })
  await page.route('https://steamcommunity.com/**', route => route.fulfill({ body: 'Steam' }))
  await page.goto('/profile')
  const toggle = page.getByRole('button', { name: 'Switch account' })
  await toggle.click()
  await expect(page.getByRole('button', { name: /m0NESY.*Active/ })).toBeDisabled()
  await page.getByRole('button', { name: /Second.*Switch/ }).click()
  await expect(page.locator('.identity h2')).toHaveText('Second')
  await expect(page.locator('.identity')).not.toContainText('m0NESY')
  await toggle.click()
  await page.getByRole('button', { name: 'Add Steam account' }).click()
  await expect(page).toHaveURL('https://steamcommunity.com/openid/login')
})
