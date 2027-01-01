import { expect, test, type Page, type Route } from '@playwright/test'
import type { Match } from '../../packages/types'
import { inventoryBody, inventoryItem } from './support/inventory'
import {
  aliceProfile,
  deferred,
  fulfillJson,
  mockAppData,
  mockSessionUser,
  sampleMatches,
  sampleStats,
} from './support/mocks'
import {
  ptrAccessibleRefresh,
  ptrIcon,
  ptrIndicator,
  ptrRingSvg,
  pullDown,
  trackRequests,
} from './support/pull-to-refresh'

let appState: Awaited<ReturnType<typeof mockAppData>>

test.beforeEach(async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  appState = await mockAppData(page)
})

/**
 * A session whose stored profile is fresh, so no automatic Steam sync runs
 * on load and every recorded refresh call comes from the pull itself.
 */
async function routeFreshProfile(
  page: Page,
  name: string,
  onRefresh: (route: Route) => Promise<void>
) {
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) =>
      fulfillJson(route, 200, {
        ...aliceProfile,
        nickname: name,
        profileSyncedAt: new Date().toISOString(),
      })
  )
  await page.route((url) => url.pathname === '/v1/me/profile/refresh', onRefresh)
}

test('profile pull runs the real Steam sync exactly once and updates in place', async ({
  page,
}) => {
  const gate = deferred<void>()
  let calls = 0
  await routeFreshProfile(page, 'Old Steam Name', async (route) => {
    calls += 1
    await gate.promise
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'New Steam Name',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Old Steam Name')
  await expect(page.getByRole('button', { name: 'Update from Steam' })).toHaveCount(0)
  expect(calls).toBe(0)

  await pullDown(page)
  await expect(ptrIndicator(page)).toContainText('Refreshing…')
  await expect.poll(() => calls).toBe(1)
  // A second pull while the refresh is running must not fire again.
  await pullDown(page)
  await page.waitForTimeout(200)
  expect(calls).toBe(1)
  // The old identity stays visible; nothing blanks during the refresh.
  await expect(page.locator('.profile-card h2')).toHaveText('Old Steam Name')

  gate.resolve()
  await expect(page.getByText('Steam profile updated')).toBeVisible()
  await expect(page.locator('.profile-card h2')).toHaveText('New Steam Name')
})

test('a failed profile pull keeps the last valid name and reports failure', async ({ page }) => {
  let calls = 0
  await routeFreshProfile(page, 'Last Valid Name', async (route) => {
    calls += 1
    await fulfillJson(route, 502, { detail: 'Steam profile unavailable' })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Last Valid Name')

  await pullDown(page)
  await expect(page.getByText('Steam refresh failed')).toBeVisible()
  await expect(page.locator('.profile-card h2')).toHaveText('Last Valid Name')
  expect(calls).toBe(1)
})

test('short, horizontal, scrolled and mouse drags never trigger a refresh', async ({ page }) => {
  let calls = 0
  await routeFreshProfile(page, 'Steady Name', async (route) => {
    calls += 1
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Steady Name',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Steady Name')

  // Released before the 84px threshold.
  await pullDown(page, { distance: 48 })
  await page.waitForTimeout(300)
  expect(calls).toBe(0)

  // Sideways drag (carousel-style) cancels the gesture.
  await pullDown(page, { distance: 180, horizontal: true })
  await page.waitForTimeout(300)
  expect(calls).toBe(0)

  // A downward drag begun mid-page is ordinary scrolling, not a pull.
  await page.evaluate(() => window.scrollTo(0, 700))
  await pullDown(page, { keepScroll: true })
  await page.waitForTimeout(300)
  expect(calls).toBe(0)

  // Desktop mouse drags are untouched by the touch gesture layer.
  await page.evaluate(() => window.scrollTo(0, 0))
  const box = await page.locator('.ptr-root').boundingBox()
  if (!box) throw new Error('missing ptr root')
  await page.mouse.move(box.x + box.width / 2, box.y + 40)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width / 2, box.y + 200, { steps: 8 })
  await page.mouse.up()
  await page.waitForTimeout(300)
  expect(calls).toBe(0)

  // ...and a real pull from the top still works afterwards.
  await pullDown(page)
  await expect.poll(() => calls).toBe(1)
})

test('signing out during a profile pull fences off the late response', async ({ page }) => {
  const gate = deferred<void>()
  let calls = 0
  await routeFreshProfile(page, 'Leaving Name', async (route) => {
    calls += 1
    await gate.promise
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Late Refresh Name',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.route(
    (url) => url.pathname === '/v1/auth/logout',
    (route) => route.fulfill({ status: 204 })
  )
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Leaving Name')

  await pullDown(page)
  await expect.poll(() => calls).toBe(1)
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)

  gate.resolve()
  await page.waitForTimeout(400)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expect(page.getByText('Late Refresh Name')).toHaveCount(0)
  await expect(page.getByText('Leaving Name')).toHaveCount(0)
})

test('reduced motion still refreshes without animation or content travel', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const gate = deferred<void>()
  let calls = 0
  await routeFreshProfile(page, 'Calm Name', async (route) => {
    calls += 1
    await gate.promise
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Calm Updated',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Calm Name')

  await pullDown(page)
  await expect(ptrIndicator(page)).toContainText('Refreshing…')
  await expect.poll(() => calls).toBe(1)
  // Explicit ring locator: a bare `svg` descendant would match both the
  // progress ring and the Lucide state icon inside it (strict-mode error).
  const animationName = await ptrRingSvg(page).evaluate(
    (el) => getComputedStyle(el).animationName
  )
  expect(animationName).toBe('none')
  await expect(ptrIcon(page)).toHaveCSS('animation-name', 'none')
  const transform = await page
    .locator('.ptr-content')
    .evaluate((el) => (el as HTMLElement).style.transform)
  expect(transform).toBe('')

  gate.resolve()
  await expect(page.locator('.profile-card h2')).toHaveText('Calm Updated')
})

test('home pull reloads stats and recent matches without blanking the screen', async ({
  page,
}) => {
  const gate = deferred<void>()
  let statsCalls = 0
  await page.route(
    (url) => url.pathname === '/v1/stats',
    async (route) => {
      statsCalls += 1
      if (statsCalls > 1) await gate.promise
      return fulfillJson(
        route,
        200,
        statsCalls > 1 ? { ...sampleStats, elo: 1900 } : sampleStats
      )
    }
  )
  const matchHits = trackRequests(page, '/v1/matches')
  await page.goto('/')
  await expect(page.locator('.rank-value strong')).toHaveText('1,733')

  await pullDown(page)
  await expect(ptrIndicator(page)).toContainText('Refreshing…')
  await expect.poll(() => statsCalls).toBe(2)
  // Old data stays on screen while the refresh is in flight.
  await expect(page.locator('.rank-value strong')).toHaveText('1,733')

  gate.resolve()
  await expect(page.locator('.rank-value strong')).toHaveText('1,900')
  await expect.poll(() => matchHits.length).toBeGreaterThanOrEqual(2)
})

test('stats pull reloads stats and the selected snapshot period', async ({ page }) => {
  const snapshotHits = trackRequests(page, '/v1/snapshots')
  const statsHits = trackRequests(page, '/v1/stats')
  await page.goto('/stats')
  await expect(page.locator('.rank-value strong')).toHaveText('1,733')
  await page.getByRole('button', { name: '7 days' }).click()
  await expect.poll(() => snapshotHits.filter((hit) => hit.includes('days=7')).length).toBe(1)

  appState.stats = { ...sampleStats, elo: 1815 }
  appState.snapshots = [
    { elo: 1800, date: '2026-12-20T00:00:00Z' },
    { elo: 1815, date: '2026-12-27T00:00:00Z' },
  ]
  await pullDown(page)
  await expect(page.locator('.rank-value strong')).toHaveText('1,815')
  await expect.poll(() => statsHits.length).toBeGreaterThanOrEqual(3)
  await expect.poll(() => snapshotHits.filter((hit) => hit.includes('days=7')).length).toBe(2)
})

test('match history pull resets pagination but preserves search and filter', async ({ page }) => {
  const all: Match[] = Array.from({ length: 25 }, (_, index) => ({
    id: `pull-m-${index + 1}`,
    map: 'de_mirage',
    result: index < 20 && index % 4 === 3 ? 'Defeat' : 'Victory',
    score: '13 : 7',
    date: 1735689600 + index * 3600,
  }))
  const hits: string[] = []
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => {
      const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? 0)
      hits.push(`offset=${offset}`)
      return fulfillJson(route, 200, { items: all.slice(offset, offset + 20) })
    }
  )
  await page.goto('/matches')
  const cards = page.locator('.pro-match-list .match-card')
  await expect(cards).toHaveCount(20)

  await page.getByRole('button', { name: 'Load more' }).scrollIntoViewIfNeeded()
  await page.getByRole('button', { name: 'Load more' }).click()
  await expect(cards).toHaveCount(25)

  await page.evaluate(() => window.scrollTo(0, 0))
  await page.getByRole('button', { name: 'Defeat' }).click()
  await expect(page.locator('.match-history .section-title small')).toHaveText('5 of 25 loaded')

  await pullDown(page)
  await expect.poll(() => hits.filter((hit) => hit === 'offset=0').length).toBe(2)
  await expect(page.locator('.match-history .section-title small')).toHaveText('5 of 20 loaded')
  await expect(page.getByRole('button', { name: 'Defeat' })).toHaveAttribute('aria-pressed', 'true')
  await expect(cards).toHaveCount(5)
})

test('match detail pull reloads the same match record', async ({ page }) => {
  let updated = false
  let calls = 0
  await page.route(
    (url) => /^\/v1\/matches\/[^/]+$/.test(url.pathname),
    (route) => {
      calls += 1
      return fulfillJson(route, 200, {
        ...sampleMatches[0],
        score: updated ? '13 : 7' : '9 : 13',
        result: updated ? 'Victory' : 'Defeat',
        players: [],
        eloChange: null,
        timeline: null,
      })
    }
  )
  await page.goto('/matches/pull-m-1')
  await expect(page.locator('.scoreboard')).toHaveText('9 : 13')

  updated = true
  await pullDown(page)
  await expect(page.locator('.scoreboard')).toHaveText('13 : 7')
  await expect(page.locator('.report-meta strong')).toHaveAttribute('data-result', 'Victory')
  expect(calls).toBeGreaterThanOrEqual(2)
})

test('inventory pull refreshes items, preserves filters and ignores dialog pulls', async ({
  page,
}) => {
  const calls: string[] = []
  await page.route(
    (url) => url.pathname.startsWith('/v1/me/inventory'),
    (route) => {
      calls.push(route.request().method())
      if (route.request().method() === 'POST') {
        return fulfillJson(
          route,
          200,
          inventoryBody([inventoryItem(3, { name: 'Updated Rifle' })])
        )
      }
      return fulfillJson(
        route,
        200,
        inventoryBody([
          inventoryItem(1),
          inventoryItem(2, { name: 'Test Knife', category: 'knife' }),
        ])
      )
    }
  )
  await page.goto('/inventory')
  const cards = page.locator('.inventory-card:not(.inventory-skeleton)')
  await expect(cards).toHaveCount(2)
  await page.getByRole('button', { name: /Weapons/ }).click()
  await expect(cards).toHaveCount(1)

  await pullDown(page)
  await expect(cards.first()).toContainText('Updated Rifle')
  await expect(calls.filter((method) => method === 'POST')).toHaveLength(1)
  await expect(page.getByRole('button', { name: /Weapons/ })).toHaveAttribute(
    'aria-pressed',
    'true'
  )

  // Pulling inside an open details dialog scrolls the dialog; it must not
  // refresh the page behind it.
  await cards.first().click()
  const dialog = page.getByRole('dialog', { name: 'Updated Rifle' })
  await expect(dialog).toBeVisible()
  const box = await dialog.boundingBox()
  if (!box) throw new Error('missing dialog box')
  await pullDown(page, { start: { x: box.x + box.width / 2, y: box.y + 80 } })
  await page.waitForTimeout(300)
  expect(calls.filter((method) => method === 'POST')).toHaveLength(1)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
})

test('catalog pull keeps the selected skin, tab and search', async ({ page }) => {
  const hits = trackRequests(page, '/v1/catalog')
  await page.goto('/inventory/catalog')
  await page.getByRole('button', { name: 'AWP | Asiimov' }).first().click()
  await expect(page.locator('.skin-showcase h2')).toHaveText('AWP | Asiimov')
  await page.getByLabel('Search catalog').fill('asiimov')

  await pullDown(page)
  await expect.poll(() => hits.length).toBeGreaterThanOrEqual(2)
  await expect(page.locator('.skin-showcase h2')).toHaveText('AWP | Asiimov')
  await expect(page.getByLabel('Search catalog')).toHaveValue('asiimov')
})

test('notifications pull reloads the inbox', async ({ page }) => {
  appState.notifications = [
    { id: 'n-1', title: 'First notice', read: false, date: '2026-12-27T00:00:00Z' },
  ]
  const hits = trackRequests(page, '/v1/notifications')
  await page.goto('/notifications')
  await expect(page.getByText('First notice')).toBeVisible()

  appState.notifications = [
    { id: 'n-1', title: 'First notice', read: false, date: '2026-12-27T00:00:00Z' },
    { id: 'n-2', title: 'Second notice', read: false, date: '2026-12-28T00:00:00Z' },
  ]
  await pullDown(page)
  await expect(page.getByText('Second notice')).toBeVisible()
  await expect.poll(() => hits.length).toBeGreaterThanOrEqual(2)
})

test('keyboard refresh control reveals on focus and refreshes exactly once', async ({ page }) => {
  const gate = deferred<void>()
  let calls = 0
  await routeFreshProfile(page, 'Keyboard Name', async (route) => {
    calls += 1
    await gate.promise
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Keyboard Updated',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Keyboard Name')

  const refresh = ptrAccessibleRefresh(page)
  await refresh.focus()
  const box = await refresh.boundingBox()
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(44)
  await page.keyboard.press('Enter')
  await expect(ptrIndicator(page)).toContainText('Refreshing…')
  await expect.poll(() => calls).toBe(1)

  // Repeating the activation while the refresh runs is a harmless no-op.
  await page.keyboard.press('Enter')
  await page.waitForTimeout(200)
  expect(calls).toBe(1)

  gate.resolve()
  await expect(page.locator('.profile-card h2')).toHaveText('Keyboard Updated')
  expect(calls).toBe(1)
})

test('refreshing indicator spins a visibly segmented arc', async ({ page }) => {
  const gate = deferred<void>()
  await routeFreshProfile(page, 'Arc Name', async (route) => {
    await gate.promise
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Arc Updated',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Arc Name')

  await pullDown(page)
  await expect(ptrIndicator(page)).toContainText('Refreshing…')
  await expect(ptrRingSvg(page)).toHaveCSS('animation-name', 'ptr-spin')
  await expect(ptrRingSvg(page)).toHaveCSS('animation-duration', '0.9s')
  await expect(ptrIcon(page)).toHaveCSS('animation-name', 'none')
  const dash = await ptrRingSvg(page)
    .locator('.ptr-progress')
    .getAttribute('stroke-dasharray')
  const [on, off] = (dash ?? '').split(/\s+/).map(Number)
  expect(on).toBeGreaterThan(0)
  expect(off).toBeGreaterThan(0)
  expect(on + off).toBeCloseTo(2 * Math.PI * 11, 1)

  gate.resolve()
  await expect(page.locator('.profile-card h2')).toHaveText('Arc Updated')
})

test('a nested horizontal scroller scrolls sideways without refreshing', async ({ page }) => {
  let calls = 0
  await routeFreshProfile(page, 'Carousel Name', async (route) => {
    calls += 1
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Carousel Name',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Carousel Name')

  const start = await page.evaluate(() => {
    const host = document.querySelector('.ptr-content')
    if (!host) throw new Error('missing pull-to-refresh content')
    const scroller = document.createElement('div')
    scroller.id = 'ptr-horizontal-test'
    scroller.style.cssText =
      'width:100%;height:72px;overflow-x:auto;overflow-y:hidden;touch-action:pan-x pan-y;'
    const inner = document.createElement('div')
    inner.style.cssText = 'width:720px;height:100%;display:flex;align-items:center;'
    inner.textContent = 'Nested horizontal scroller content'
    scroller.append(inner)
    host.prepend(scroller)
    // Start mid-scroll: the helper drags rightwards, which decreases
    // scrollLeft, so starting at 0 could never show movement.
    scroller.scrollLeft = 240
    const rect = scroller.getBoundingClientRect()
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
  })

  await pullDown(page, { start, distance: 180, horizontal: true, keepScroll: true })
  await expect
    .poll(() =>
      page.evaluate(() => document.querySelector('#ptr-horizontal-test')?.scrollLeft ?? -1)
    )
    .toBeLessThan(200)
  await page.waitForTimeout(200)
  expect(calls).toBe(0)
})

test('a nested vertical scroller owns a downward drag while scrolled', async ({ page }) => {
  let calls = 0
  await routeFreshProfile(page, 'Nested Name', async (route) => {
    calls += 1
    await fulfillJson(route, 200, {
      ...aliceProfile,
      nickname: 'Nested Name',
      profileSyncedAt: new Date().toISOString(),
    })
  })
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Nested Name')

  const start = await page.evaluate(() => {
    const host = document.querySelector('.ptr-content')
    if (!host) throw new Error('missing pull-to-refresh content')
    const scroller = document.createElement('div')
    scroller.id = 'ptr-vertical-test'
    scroller.style.cssText =
      'width:100%;height:144px;overflow-y:auto;overflow-x:hidden;touch-action:pan-y;'
    const inner = document.createElement('div')
    inner.style.cssText = 'height:720px;'
    inner.textContent = 'Nested vertical scroller content'
    scroller.append(inner)
    host.prepend(scroller)
    scroller.scrollTop = 240
    const rect = scroller.getBoundingClientRect()
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
  })

  await pullDown(page, { start, keepScroll: true })
  await expect
    .poll(() =>
      page.evaluate(() => document.querySelector('#ptr-vertical-test')?.scrollTop ?? -1)
    )
    .toBeLessThan(240)
  await page.waitForTimeout(200)
  expect(calls).toBe(0)
})
