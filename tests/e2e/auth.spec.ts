import { test, expect, type Page } from '@playwright/test'
import {
  aliceProfile,
  bobProfile,
  sampleMatches,
  sampleStats,
  deferred,
  expectNoDemoText,
  fulfillJson,
  mockAppData,
  mockSessionUser,
  catalogItems,
} from './support/mocks'

/**
 * Deterministic session / Steam-auth regression suite.
 * Tests 1–23 cover the 23 required areas; two additional tests verify
 * duplicate-login prevention and slow-request skeletons.
 * Concurrency uses deferred promises resolved by route handlers — no sleeps.
 */

const json401 = (detail = 'Sign in with Steam') => ({ detail })

async function piniaSnapshot(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('#__nuxt') as (HTMLElement & {
      __vue_app__?: {
        config: { globalProperties: { $pinia: { _s: Map<string, Record<string, unknown>> } } }
      }
    }) | null
    const store = root?.__vue_app__?.config.globalProperties.$pinia._s.get('companion')
    if (!store) return null
    return {
      demoProp: store.demo,
      startDemoFn: store.startDemo,
      demoMatches: store.demoMatches,
      profile: store.profile,
      authStatus: store.authStatus,
      favorites: store.favorites,
    }
  })
}

test('1. startup without a session shows Steam login only and never app shell', async ({ page }) => {
  await page.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))
  const privateDataCalls: string[] = []
  page.on('request', (req) => {
    const p = new URL(req.url()).pathname
    if (p === '/v1/stats' || p.startsWith('/v1/matches')) privateDataCalls.push(p)
  })

  await page.goto('/')
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByRole('heading', { name: /Your game\./ })).toBeVisible()
  const steam = page.getByRole('link', { name: 'Continue with Steam' })
  await expect(steam).toBeVisible()
  await expect(steam).toHaveAttribute('href', /\/v1\/auth\/steam$/)
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  await expect(page.locator('.rank-display, .match-row, .player-identity')).toHaveCount(0)
  await expect(page.locator('button')).toHaveCount(0)
  await expectNoDemoText(page)
  expect(privateDataCalls).toEqual([])
  expect(await page.evaluate(() => localStorage.getItem('cs2-demo'))).toBeNull()
  expect((await page.context().cookies()).filter((c) => c.name === 'cs2_session')).toEqual([])
})

test('2. startup with a valid session lands on Dashboard directly without login flash', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, { stats: { ...sampleStats, elo: 2045, level: 9 } })

  await page.goto('/')
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  await expect(page.locator('.rank-value strong')).toHaveText('2,045')
  expect(page.url().endsWith('/')).toBe(true)

  await page.goto('/welcome')
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
})

test('3. startup with an expired server cookie redirects to /welcome on real 401', async ({ page }) => {
  await page.context().addCookies([
    { name: 'cs2_session', value: 'expired-revoked-token', url: 'http://localhost:8000', httpOnly: true },
  ])
  let sawCookie = false
  await page.route('**/v1/me', async (route) => {
    const cookies = await page.context().cookies('http://localhost:8000')
    sawCookie = cookies.some((c) => c.value === 'expired-revoked-token')
    await fulfillJson(route, 401, json401('Session expired'))
  })
  await page.goto('/profile')
  await expect(page).toHaveURL(/\/welcome$/)
  expect(sawCookie).toBe(true)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
})

test('4. Steam login button handoff establishes session cookie and lands on Dashboard', async ({ page }) => {
  let sessionIssued = false
  await page.route('**/v1/auth/steam', async (route) => {
    sessionIssued = true
    await page.context().addCookies([
      {
        name: 'cs2_session',
        value: 'mocked-opaque-session-token-4',
        url: 'http://localhost:8000',
        httpOnly: true,
        sameSite: 'Lax',
      },
    ])
    await route.fulfill({ status: 302, headers: { location: 'http://localhost:3000/' }, body: '' })
  })
  await page.route('**/v1/me', async (route) => {
    const cookies = await page.context().cookies('http://localhost:8000')
    const validCookie = cookies.some((c) => c.value === 'mocked-opaque-session-token-4')
    return validCookie && sessionIssued
      ? fulfillJson(route, 200, aliceProfile)
      : fulfillJson(route, 401, json401())
  })
  await mockAppData(page, { stats: { ...sampleStats, elo: 1588 } })

  await page.goto('/welcome')
  await page.getByRole('link', { name: 'Continue with Steam' }).click()

  await expect(page).toHaveURL('http://localhost:3000/')
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  await expect(page.locator('.rank-value strong')).toHaveText('1,588')

  const cookies = await page.context().cookies('http://localhost:8000')
  expect(cookies.find((c) => c.name === 'cs2_session')?.httpOnly).toBe(true)
  expect(page.url()).not.toContain('token')
  const storageKeys = await page.evaluate(() => Object.keys(localStorage))
  expect(storageKeys).not.toContain('cs2-demo')
  expect(storageKeys).not.toContain('cs2-favorites')
})

test('5. Steam login failure redirects back to /welcome with honest error and no session', async ({ page }) => {
  await page.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))
  const reasons = [
    { code: 'failed', text: 'Steam could not verify your sign-in. Please try again.' },
    { code: 'cancelled', text: /cancelled/ },
    { code: 'expired', text: /expired/ },
    { code: 'unavailable', text: /temporarily unavailable/ },
    { code: 'invalid', text: /could not verify that Steam sign-in/i },
  ]
  await page.route('**/v1/auth/steam**', (route) => {
    const mode = new URL(route.request().url()).searchParams.get('test_reason') ?? 'failed'
    return route.fulfill({
      status: 302,
      headers: { location: `http://localhost:3000/welcome?auth_error=${mode}` },
      body: '',
    })
  })

  for (const item of reasons) {
    await page.goto(`/welcome?auth_error=${item.code}`)
    await expect(page).toHaveURL(/\/welcome\?auth_error=/)
    await expect(page.locator('.login-error[role="alert"]')).toBeVisible()
    const alertText = await page.locator('.login-error').textContent()
    if (typeof item.text === 'string') expect(alertText).toBe(item.text)
    else expect(alertText).toMatch(item.text)
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
    await expect(page.locator('.steam-spinner')).toHaveCount(0)
    expect((await page.context().cookies()).filter((c) => c.name === 'cs2_session')).toEqual([])
  }

  await page.goto('/welcome')
  await page.getByRole('link', { name: 'Continue with Steam' }).evaluate((el) => {
    ;(el as HTMLAnchorElement).href = 'http://localhost:8000/v1/auth/steam?test_reason=cancelled'
  })
  await page.getByRole('link', { name: 'Continue with Steam' }).click()
  await expect(page).toHaveURL(/\/welcome\?auth_error=cancelled$/)
  await expect(page.locator('.login-error[role="alert"]')).toBeVisible()
})

test('6. Steam callback result handling: forged callback rejected, valid callback succeeds', async ({ page }) => {
  const cookieToken = 'callback-session-token-xyz'
  await page.route('**/v1/auth/steam/callback*', async (route) => {
    const url = new URL(route.request().url())
    if (url.searchParams.get('state') !== 'valid-callback-state') {
      return route.fulfill({
        status: 302,
        headers: { location: 'http://localhost:3000/welcome?auth_error=invalid' },
        body: '',
      })
    }
    await page.context().addCookies([
      { name: 'cs2_session', value: cookieToken, url: 'http://localhost:8000', httpOnly: true },
    ])
    return route.fulfill({ status: 302, headers: { location: 'http://localhost:3000/' }, body: '' })
  })
  await page.route('**/v1/me', async (route) => {
    const cookies = await page.context().cookies('http://localhost:8000')
    const present = cookies.some((c) => c.name === 'cs2_session' && c.value === cookieToken)
    return present ? fulfillJson(route, 200, aliceProfile) : fulfillJson(route, 401, json401())
  })
  await mockAppData(page)

  await page.goto('http://localhost:8000/v1/auth/steam/callback?state=forged-state')
  await expect(page).toHaveURL(/\/welcome\?auth_error=invalid$/)
  await expect(page.locator('.login-error[role="alert"]')).toBeVisible()
  await expect(page.locator('.steam-button')).toBeVisible()
  await expect(page.locator('.player-identity')).toHaveCount(0)

  await page.goto('http://localhost:8000/v1/auth/steam/callback?state=valid-callback-state')
  await expect(page).toHaveURL('http://localhost:3000/')
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  expect(page.url()).not.toContain('csrf')

  await page.context().clearCookies()
  await page.goto('/welcome?auth_error=%3Cimg%20src%3Dx%20onerror%3Dwindow.__xss%3D1%3E')
  await expect(page.locator('.steam-button')).toBeVisible()
  await expect(page.locator('.login-error')).toHaveCount(0)
  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss ?? 0)).toBe(0)
})

test('7. client-side navigation to protected routes while anonymous is blocked by middleware', async ({ page }) => {
  await page.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))
  await mockAppData(page)
  await page.goto('/welcome')
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()

  for (const target of ['/stats', '/matches', '/inventory', '/profile', '/notifications', '/companion']) {
    await page.evaluate((path) => {
      const root = document.querySelector('#__nuxt') as HTMLElement & {
        __vue_app__: { config: { globalProperties: { $router: { push(p: string): Promise<unknown> } } } }
      }
      return root.__vue_app__.config.globalProperties.$router.push(path)
    }, target)
    await expect(page).toHaveURL(/\/welcome$/)
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  }
})

test('8. direct URLs to all protected routes cannot be bypassed with localStorage flags', async ({ page }) => {
  test.setTimeout(60_000)
  await page.addInitScript((profile) => {
    localStorage.setItem('cs2-demo', 'true')
    localStorage.setItem('cs2-user', JSON.stringify(profile))
    localStorage.setItem('cs2-auth', 'true')
  }, aliceProfile)
  await page.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))

  const protectedUrls = [
    '/',
    '/stats',
    '/matches',
    '/matches/some-match-id',
    '/inventory',
    '/profile',
    '/notifications',
    '/companion',
  ]
  for (const url of protectedUrls) {
    await page.goto(url)
    await expect(page).toHaveURL(/\/welcome$/)
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
    await expect(page.locator('.player-identity, .profile-card, .rank-display')).toHaveCount(0)
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  }
})

test('9. refreshing a protected page with a valid session keeps account and real stats', async ({ page }) => {
  let meCalls = 0
  await page.route('**/v1/me', (route) => {
    meCalls += 1
    return fulfillJson(route, 200, aliceProfile)
  })
  await mockAppData(page, { stats: { ...sampleStats, elo: 1964, level: 8 } })

  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await expect(page.getByText('76561198000000001')).toBeVisible()
  await page.reload()
  await expect(page).toHaveURL(/\/profile$/)
  await expect(page.getByText('76561198000000001')).toBeVisible()
  expect(meCalls).toBe(2)

  await page.goto('/')
  await expect(page.locator('.rank-value strong')).toHaveText('1,964')
  await page.reload()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  await expect(page.locator('.rank-value strong')).toHaveText('1,964')
})

test('10. closing and reopening the app (localStorage cleared) restores session from server cookie', async ({ context }) => {
  await context.addCookies([
    { name: 'cs2_session', value: 'persistent-session-cookie-10', url: 'http://localhost:8000', httpOnly: true },
  ])
  await context.route('**/v1/me', async (route) => {
    const cookies = await context.cookies('http://localhost:8000')
    const present = cookies.some((c) => c.value === 'persistent-session-cookie-10')
    return present ? fulfillJson(route, 200, aliceProfile) : fulfillJson(route, 401, json401())
  })

  const page1 = await context.newPage()
  await mockAppData(page1)
  await page1.goto('/')
  await expect(page1.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  await page1.evaluate(() => localStorage.clear())
  await page1.close()

  const page2 = await context.newPage()
  await mockAppData(page2)
  await page2.goto('/stats')
  await expect(page2).toHaveURL(/\/stats$/)
  await expect(page2.getByRole('heading', { name: 'Your progress' })).toBeVisible()
  await expect(page2.locator('.rank-value strong').first()).toHaveText('1,733')

  const fresh = await context.browser()!.newContext()
  await fresh.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))
  const page3 = await fresh.newPage()
  await page3.goto('/stats')
  await expect(page3).toHaveURL(/\/welcome$/)
  await fresh.close()
})

test('11. logout revokes server session, clears state, and lands directly on Steam login', async ({ page }) => {
  let serverValid = true
  let csrfSeen = ''
  await page.route('**/v1/me', (route) =>
    serverValid ? fulfillJson(route, 200, aliceProfile) : fulfillJson(route, 401, json401())
  )
  await page.route('**/v1/auth/logout', async (route) => {
    csrfSeen = route.request().headers()['x-csrf-token'] ?? ''
    serverValid = false
    await route.fulfill({ status: 204 })
  })
  await mockAppData(page, { favorites: ['ak47-redline'] })

  await page.goto('/profile')
  await expect(page.getByText('STEAM VERIFIED')).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()

  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  expect(csrfSeen).toBe('csrf-alice')
  expect(serverValid).toBe(false)

  const snap = await piniaSnapshot(page)
  expect(snap?.profile).toBeNull()
  expect(snap?.authStatus).toBe('anonymous')
  expect(snap?.favorites).toEqual([])
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()

  await page.goto('/profile')
  await expect(page).toHaveURL(/\/welcome$/)
  await expectNoDemoText(page)
})

test('12. multiple concurrent 401 responses expire the session once and redirect once to /welcome', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()

  await page.evaluate(() => {
    const w = window as unknown as { __welcomeNavCount?: number }
    w.__welcomeNavCount = 0
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: { globalProperties: { $router: { afterEach(cb: (to: { path: string }) => void): void } } }
      }
    }
    root.__vue_app__.config.globalProperties.$router.afterEach((to) => {
      if (to.path === '/welcome') (window as unknown as { __welcomeNavCount: number }).__welcomeNavCount += 1
    })
  })

  const held = deferred()
  const requested: string[] = []
  const paths = ['/v1/stats', '/v1/notifications', '/v1/favorites'] as const
  for (const target of paths) {
    await page.route(
      (url) => url.pathname === target,
      async (route) => {
        requested.push(target)
        await held.promise
        await fulfillJson(route, 401, json401('expired'))
      }
    )
  }

  const settled = page.evaluate(() => {
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: { globalProperties: { $pinia: { _s: Map<string, { api(p: string): Promise<unknown> }> } } }
      }
    }
    const store = root.__vue_app__.config.globalProperties.$pinia._s.get('companion')!
    return Promise.allSettled([
      store.api('/v1/stats'),
      store.api('/v1/notifications'),
      store.api('/v1/favorites'),
    ]).then((results) => results.map((r) => r.status))
  })

  await expect.poll(() => requested.length).toBe(3)
  held.resolve()
  expect(await settled).toEqual(['rejected', 'rejected', 'rejected'])
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByText('Your session expired. Please sign in again.')).toBeVisible()
  expect(await page.evaluate(() => (window as unknown as { __welcomeNavCount?: number }).__welcomeNavCount)).toBe(1)
  await expect(page.locator('.player-identity, .profile-card')).toHaveCount(0)
})

test('13. delayed profile response after logout cannot restore the old identity', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))

  const gate = deferred()
  let lateRequested = false
  await page.route('**/v1/me', async (route) => {
    lateRequested = true
    await gate.promise
    await fulfillJson(route, 200, { ...aliceProfile, nickname: 'Late Nickname' })
  })

  const refresh = page.evaluate(() => {
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: { globalProperties: { $pinia: { _s: Map<string, { refreshProfile(): Promise<unknown> }> } } }
      }
    }
    return root.__vue_app__.config.globalProperties.$pinia._s.get('companion')!.refreshProfile()
  })
  try {
    await expect.poll(() => lateRequested).toBe(true)
    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page).toHaveURL(/\/welcome$/)
    gate.resolve()
    expect(await refresh).toBeNull()
    await expect(page.getByText('Late Nickname')).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
    const snap = await piniaSnapshot(page)
    expect(snap?.profile).toBeNull()
    expect(snap?.authStatus).toBe('anonymous')
  } finally {
    gate.resolve()
  }
})

test('14. pending favorites mutations and queued toggles are cancelled on logout', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, { favorites: [] })
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))

  const putGate = deferred()
  const puts: string[] = []
  await page.route('**/v1/favorites/*', async (route) => {
    puts.push(route.request().url().split('/').pop() ?? '')
    await putGate.promise
    await route.fulfill({ status: 204 })
  })

  await page.goto('/inventory/catalog')
  const add = page.getByRole('button', { name: 'Add favorite' })
  await expect(add).toBeVisible()
  await add.click()
  await expect.poll(() => puts.length).toBe(1)
  // Queue a second toggle while the first PUT is still pending on the server.
  await add.click()

  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)
  putGate.resolve()

  const snap = await piniaSnapshot(page)
  expect(snap?.profile).toBeNull()
  expect(snap?.favorites).toEqual([])
  expect(puts).toEqual(['ak47-redline']) // The queued second toggle never hit the API.
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
})

test('15. switching Steam accounts never leaks the previous account profile, favorites or stats', async ({ page }) => {
  let who: 'alice' | 'bob' = 'alice'
  await page.route('**/v1/me', (route) =>
    fulfillJson(route, 200, who === 'alice' ? aliceProfile : bobProfile)
  )
  await mockAppData(page, { stats: { ...sampleStats, elo: 2222, level: 10 } })
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    (route) => fulfillJson(route, 200, who === 'alice' ? ['ak47-redline'] : ['awp-asiimov'])
  )
  await page.route(
    (url) => url.pathname === '/v1/stats',
    (route) =>
      who === 'alice'
        ? fulfillJson(route, 200, { ...sampleStats, elo: 2222, level: 10 })
        : fulfillJson(route, 409, { detail: 'Connect FACEIT in Profile' })
  )
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) =>
      who === 'alice'
        ? fulfillJson(route, 200, { items: sampleMatches })
        : fulfillJson(route, 409, { detail: 'Connect FACEIT in Profile' })
  )

  await page.context().addCookies([
    { name: 'cs2_session', value: 'alice-cookie', url: 'http://localhost:8000', httpOnly: true },
  ])
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Alice Steam' })).toBeVisible()
  await expect(page.locator('.rank-value strong')).toHaveText('2,222')
  await page.goto('/inventory/catalog')
  await page.getByRole('button', { name: 'Favorites', exact: true }).click()
  await expect(page.locator('.catalog-row')).toHaveCount(1)
  await expect(page.locator('.catalog-row')).toContainText('AK-47 | Redline')

  // Switch to Bob through a fresh full-page Steam session (Bob has no FACEIT linked).
  who = 'bob'
  await page.context().addCookies([
    { name: 'cs2_session', value: 'bob-cookie', url: 'http://localhost:8000', httpOnly: true },
  ])
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Bob Steam' })).toBeVisible()
  await expect(page.getByText('Alice Steam')).toHaveCount(0)
  await expect(page.getByText('Connect your FACEIT account')).toBeVisible()
  await expect(page.locator('.rank-display')).toHaveCount(0)
  await expect(page.getByText('2,222')).toHaveCount(0)

  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Inventory' }).click()
  await page.getByRole('link', { name: 'Skin catalog and favorites' }).click()
  await page.getByRole('button', { name: 'Favorites', exact: true }).click()
  await expect(page.locator('.catalog-row')).toHaveCount(1)
  await expect(page.locator('.catalog-row')).toContainText('AWP | Asiimov')
  await expect(page.locator('.catalog-row').filter({ hasText: 'Redline' })).toHaveCount(0)

  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Profile' }).click()
  await expect(page.getByText('76561198000000002')).toBeVisible()
  await expect(page.getByText('Connect using your SteamID')).toBeVisible()
  await expect(page.getByText('Public account associated')).toHaveCount(0)
  await expect(page.locator('.profile-card h2')).toHaveText('Bob Steam')
})

test('16. failed session hydration on malformed 200 responses never establishes a session', async ({ page }) => {
  const payloads: unknown[] = [{}, { ...aliceProfile, csrf: '' }, { ...aliceProfile, steamId: '' }]
  let currentPayload: unknown = {}
  await page.route('**/v1/me', (route) => fulfillJson(route, 200, currentPayload))
  await mockAppData(page)

  for (const payload of payloads) {
    currentPayload = payload
    await page.goto('/profile')
    await expect(page.locator('.session-error[role="alert"]')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Continue with Steam' })).toHaveCount(0)
    await expect(page.locator('.profile-card')).toHaveCount(0)
    await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  }
})

test('17. network failure during session validation shows error + Retry, never fake login success', async ({ page }) => {
  const gate = deferred()
  await page.route('**/v1/me', async (route) => {
    await gate.promise
    await route.abort('internetdisconnected')
  })

  await page.goto('/')
  await expect(page.getByRole('status', { name: 'Loading CS2 Companion' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  gate.resolve()

  await expect(page.locator('.session-error[role="alert"]')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Couldn’t verify your session' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  await expect(page).toHaveURL('http://localhost:3000/')
  await expect(page.locator('.steam-button')).toHaveCount(0)
  await expect(page.locator('.rank-display, .player-identity')).toHaveCount(0)
})

test('18. network recovery + Retry revalidates with server and loads requested page', async ({ page }) => {
  let online = false
  let attempts = 0
  const secondMeGate = deferred()
  await page.route('**/v1/me', async (route) => {
    attempts += 1
    if (attempts >= 2) await secondMeGate.promise
    return online
      ? fulfillJson(route, 200, aliceProfile)
      : fulfillJson(route, 503, { detail: 'Backend temporarily unreachable' })
  })
  const statsRequests: string[] = []
  page.on('request', (req) => {
    if (new URL(req.url()).pathname === '/v1/stats') statsRequests.push(req.url())
  })
  await mockAppData(page, { stats: { ...sampleStats, elo: 1870 } })

  await page.goto('/stats')
  await expect(page.locator('.session-error[role="alert"]')).toBeVisible()
  expect(statsRequests.length).toBe(0) // Protected page never loaded private data while session unverified.

  online = true
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('status', { name: 'Loading CS2 Companion' })).toBeVisible()
  secondMeGate.resolve()
  await expect(page).toHaveURL(/\/stats$/)
  await expect(page.getByRole('heading', { name: 'Your progress' })).toBeVisible()
  await expect(page.locator('.rank-value strong')).toHaveText('1,870')
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  expect(attempts).toBe(2)
  expect(statsRequests.length).toBe(1)
})

test('19. missing linked FACEIT account shows Connect FACEIT empty state, never demo numbers', async ({ page }) => {
  const noFaceitProfile = { ...aliceProfile, faceitId: null }
  await mockSessionUser(page, noFaceitProfile)
  await mockAppData(page)
  await page.route('**/v1/stats', (route) => fulfillJson(route, 409, { detail: 'Connect FACEIT in Profile' }))
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => fulfillJson(route, 409, { detail: 'Connect FACEIT in Profile' })
  )
  await page.route('**/v1/snapshots**', (route) => fulfillJson(route, 200, []))

  await page.goto('/')
  await expect(page.getByText('Connect your FACEIT account')).toBeVisible()
  const connectLink = page.getByRole('link', { name: 'Connect FACEIT', exact: true })
  await expect(connectLink).toBeVisible()
  await expect(connectLink).toHaveAttribute('href', /\/profile$/)
  await expect(page.locator('.rank-display')).toHaveCount(0)
  await expect(page.locator('.stat-card')).toHaveCount(0)
  await expect(page.getByText('1,842')).toHaveCount(0)

  await page.goto('/stats')
  await expect(page.getByText('Connect your FACEIT account')).toBeVisible()
  await expect(page.locator('.faceit-empty')).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
  await expect(page.locator('.rank-display')).toHaveCount(0)

  await page.goto('/matches')
  await expect(page.locator('.faceit-empty')).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)

  // Following the link reaches Profile where real FACEIT linking is offered.
  await page.locator('.faceit-empty').getByRole('link', { name: 'Connect FACEIT' }).click()
  await expect(page).toHaveURL(/\/profile$/)
  await expect(page.getByText('Connect using your SteamID')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Connect', exact: true })).toBeVisible()

  // Partial FACEIT record (no lifetime metrics yet): real ELO with honest '—' for missing values.
  await page.route('**/v1/stats', (route) =>
    fulfillJson(route, 200, {
      source: 'faceit',
      kd: null,
      winRate: null,
      hs: null,
      elo: 1520,
      level: 5,
      matches: null,
      streak: null,
    })
  )
  await page.goto('/')
  await expect(page.locator('.rank-value strong')).toHaveText('1,520')
  await expect(page.locator('.dashboard-metrics .stat-card strong').first()).toHaveText('—')
})

test('20. empty FACEIT match history renders honest empty state without fabricating matches', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {
    matches: [],
    snapshots: [],
    stats: { ...sampleStats, elo: 1540, level: 6 },
  })

  await page.goto('/matches')
  await expect(page.getByRole('heading', { name: 'Match history' })).toBeVisible()
  await expect(page.getByText('0 of 0 loaded')).toBeVisible()
  await expect(page.getByText('No matches found. Try another search.')).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Load more' })).toHaveCount(0)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.getByText(/SAMPLE/)).toHaveCount(0)

  await page.goto('/')
  await expect(page.locator('.rank-value strong')).toHaveText('1,540')
  await expect(page.getByText('No matches recorded yet.')).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(0)

  await page.goto('/stats')
  await expect(page.locator('.rank-value strong')).toHaveText('1,540')
  await expect(page.getByText('No snapshots in this period yet.')).toBeVisible()
  await expect(page.locator('svg[aria-label="ELO snapshot history"]')).toHaveCount(0)
})

test('21. API 5xx errors show per-section error + Retry and slow requests show skeleton, no fallback data', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  let statsHealthy = false
  await mockAppData(page)
  await page.route('**/v1/stats', (route) =>
    statsHealthy
      ? fulfillJson(route, 200, { ...sampleStats, elo: 1600 })
      : fulfillJson(route, 503, { detail: 'FACEIT service unavailable' })
  )
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => fulfillJson(route, 503, { detail: 'Match provider offline' })
  )

  await page.goto('/')
  await expect(page.getByText('FACEIT service unavailable')).toBeVisible()
  await expect(page.getByText('Match provider offline')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(2)
  await expect(page.locator('.match-row')).toHaveCount(0)
  await expect(page.locator('.rank-display')).toHaveCount(0)
  await expect(page.getByText('1,842')).toHaveCount(0)

  // Recovering only stats updates stats only; matches stays in its honest error state.
  statsHealthy = true
  await page.getByRole('button', { name: 'Try again' }).first().click()
  await expect(page.locator('.rank-value strong')).toHaveText('1,600')
  await expect(page.getByText('Match provider offline')).toBeVisible()

  // Slow request -> loading skeleton (role=status) instead of empty or fake content.
  const slowGate = deferred()
  let slowStarted = false
  await page.route(
    (url) => url.pathname === '/v1/matches',
    async (route) => {
      slowStarted = true
      await slowGate.promise
      await fulfillJson(route, 200, { items: [sampleMatches[0]] })
    }
  )
  await page.goto('/matches')
  await expect.poll(() => slowStarted).toBe(true)
  await expect(page.locator('.skeleton[role="status"]')).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(0)
  slowGate.resolve()
  await expect(page.locator('.skeleton')).toHaveCount(0)
  await expect(page.locator('.match-row')).toHaveCount(1)
})

test('22. initial static shell, first client render and SSR hydration show consistent identity', async ({ page }) => {
  // Mobile static shell contains zero pre-rendered user/demo markup (identical for every visitor).
  for (const path of ['/', '/profile', '/stats', '/welcome']) {
    const response = await page.request.get('http://localhost:3000' + path)
    expect(response.status()).toBe(200)
    const html = await response.text()
    expect(html).not.toContain('Demo Player')
    expect(html).not.toContain('STEAM VERIFIED')
    expect(html).not.toContain('DEMO MODE')
    expect(html).not.toContain('Alice Steam')
    expect(html).not.toContain('demo-strip')
    expect(html).not.toContain('demo-button')
  }

  // Timeline of rendered states from the first document parse onward.
  await page.addInitScript(() => {
    const w = window as unknown as { __renderTimeline?: string[] }
    w.__renderTimeline = []
    const record = () => {
      const states = w.__renderTimeline!
      const push = (s: string) => {
        if (states[states.length - 1] !== s) states.push(s)
      }
      if (document.querySelector('.steam-button')) push('steam-login')
      else if (document.querySelector('.player-identity, .profile-card')) push('account-content')
      else if (document.querySelector('[aria-label="Loading CS2 Companion"]')) push('splash')
    }
    const start = () => {
      new MutationObserver(record).observe(document.documentElement, { childList: true, subtree: true })
      record()
    }
    if (document.documentElement) start()
    else document.addEventListener('readystatechange', start, { once: true })
  })

  // A. Anonymous delayed session check: never renders account content at any point.
  const gateA = deferred()
  await page.route('**/v1/me', async (route) => {
    await gateA.promise
    await fulfillJson(route, 401, json401())
  })
  await page.goto('/profile')
  await expect(page.getByRole('status', { name: 'Loading CS2 Companion' })).toBeVisible()
  gateA.resolve()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.locator('.steam-button')).toBeVisible()
  const timelineA = await page.evaluate(() => (window as unknown as { __renderTimeline: string[] }).__renderTimeline)
  expect(timelineA).not.toContain('account-content')
  expect(timelineA[0]).toBe('splash')
  expect(timelineA[timelineA.length - 1]).toBe('steam-login')

  // B. Authenticated delayed session check: never flashes login while checking.
  const gateB = deferred()
  await page.route('**/v1/me', async (route) => {
    await gateB.promise
    await fulfillJson(route, 200, aliceProfile)
  })
  await mockAppData(page)
  await page.goto('/profile')
  await expect(page.getByRole('status', { name: 'Loading CS2 Companion' })).toBeVisible()
  gateB.resolve()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  const timelineB = await page.evaluate(() => (window as unknown as { __renderTimeline: string[] }).__renderTimeline)
  expect(timelineB).not.toContain('steam-login')
  expect(timelineB[timelineB.length - 1]).toBe('account-content')

  // C. Website SSR serves identical, real HTML and hydrates cleanly without mismatch errors.
  const webHtml = await (await page.request.get('http://localhost:3001/')).text()
  expect(webHtml).toContain('YOUR ULTIMATE')
  expect(webHtml).not.toContain('demo-tag')
  expect(webHtml).not.toContain('SAMPLE DATA')
  const hydrationErrors: string[] = []
  page.on('pageerror', (err) => hydrationErrors.push(err.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && /hydration|Hydration|mismatch/i.test(m.text())) hydrationErrors.push(m.text())
  })
  await page.goto('http://localhost:3001/')
  await expect(page.getByRole('heading', { name: 'YOUR ULTIMATE CS2 COMPANION.' })).toBeVisible()
  expect(hydrationErrors).toEqual([])
})

test('23. no demo routes, store fields or runtime demo functionality exist even with legacy flags', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-demo', 'true'))
  await mockSessionUser(page, null)
  await page.goto('/')
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.locator('.steam-button')).toBeVisible()
  await expect(page.getByText('DEMO MODE · SAMPLE DATA')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /demo/i })).toHaveCount(0)

  // /demo is not an app route (ssr:false SPA serves the shell with 200 and renders Nuxt's 404).
  const routeCheck = await page.evaluate(() => {
    const app = (document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: { config: { globalProperties: { $router: { getRoutes(): { path: string }[]; resolve(p: string): { matched: unknown[] } } } } }
    }).__vue_app__
    const router = app.config.globalProperties.$router
    return {
      demoRoutes: router.getRoutes().filter((r) => r.path === '/demo' || r.path.startsWith('/demo/')).length,
      matched: router.resolve('/demo').matched.length,
    }
  })
  expect(routeCheck).toEqual({ demoRoutes: 0, matched: 0 })
  await page.goto('/demo')
  await expect(page.locator('body')).toContainText('Page not found: /demo')
  await expect(page.locator('.rank-display, .player-identity')).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  await expect(page.getByText('DEMO MODE', { exact: false })).toHaveCount(0)

  // Even after an authenticated session starts, the store exposes zero demo API.
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/inventory/catalog')
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeVisible()
  const snap = await piniaSnapshot(page)
  expect(snap?.demoProp).toBeUndefined()
  expect(snap?.startDemoFn).toBeUndefined()
  expect(snap?.demoMatches).toBeUndefined()
  expect(await page.evaluate(() => localStorage.getItem('cs2-favorites'))).toBeNull()
})

test('extra: Steam button shows loading state and blocks duplicate clicks while allowing first navigation', async ({ page }) => {
  await mockSessionUser(page, null)
  await page.goto('/welcome')
  const button = page.getByRole('link', { name: 'Continue with Steam' })
  await expect(button).toBeVisible()
  await expect(button).toHaveAttribute('href', /\/v1\/auth\/steam$/)

  // Prevent default full-page navigation on document bubble phase so welcome.vue's
  // own click handler runs (setting loginPending + beginSteamLogin) without the
  // test browser leaving the page between clicks.
  await page.evaluate(() => {
    const w = window as unknown as {
      __steamBeginCount: number
      __steamsAttemptedClicks: number
    }
    w.__steamBeginCount = 0
    w.__steamsAttemptedClicks = 0
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: {
        config: {
          globalProperties: {
            $pinia: {
              _s: Map<string, { $onAction(cb: (ctx: { name: string }) => void): void }>
            }
          }
        }
      }
    }
    root.__vue_app__.config.globalProperties.$pinia._s.get('companion')!.$onAction(({ name }) => {
      if (name === 'beginSteamLogin') w.__steamBeginCount += 1
    })
    document.addEventListener('click', (event) => {
      if ((event.target as HTMLElement | null)?.closest('.steam-button')) {
        w.__steamsAttemptedClicks += 1
        event.preventDefault()
      }
    })
  })

  await page.locator('.steam-button').evaluate((el) => {
    for (let i = 0; i < 3; i += 1) (el as HTMLAnchorElement).click()
  })
  await expect(button).toHaveAttribute('aria-busy', 'true')
  await expect(page.getByText('Connecting to Steam…')).toBeVisible()
  const spinner = page.locator('.steam-spinner')
  await expect(spinner).toBeVisible()
  await expect(spinner).toHaveCSS('width', '20px')
  await expect(spinner).toHaveCSS('height', '20px')
  await expect(spinner).toHaveCSS('animation-name', /^steam-spin/)
  expect(await page.evaluate(() => (window as unknown as { __steamsAttemptedClicks: number }).__steamsAttemptedClicks)).toBe(3)
  expect(await page.evaluate(() => (window as unknown as { __steamBeginCount: number }).__steamBeginCount)).toBe(1)
  await expect(page).toHaveURL(/\/welcome$/)
})

test('extra: logging out from a protected deep link keeps back/forward protected', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/notifications')
  await expect(page.getByRole('heading', { name: 'Notifications' })).toBeVisible()
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Profile' }).click()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()

  await page.route('**/v1/me', (route) => fulfillJson(route, 401, json401()))
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)

  await page.goBack()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.locator('.profile-card, .rank-display')).toHaveCount(0)
})
