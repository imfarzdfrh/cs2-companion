import { expect, test, type Page } from '@playwright/test'
import type { Inventory } from '../../packages/types'
import { inventoryBody, inventoryItem, mixedItems } from './support/inventory'
import {
  aliceProfile,
  bobProfile,
  deferred,
  fulfillJson,
  mockAppData,
  mockSessionUser,
} from './support/mocks'

type Answer = Inventory | { status: number; code: string; retryAfter?: number }
type Step = Answer | (() => Promise<Answer>)

/** Serves the steps in order and repeats the last one. */
async function serve(page: Page, ...steps: Step[]) {
  const calls: { method: string; csrf: string | undefined }[] = []
  await page.route('**/v1/me/inventory**', async (route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fallback()
    calls.push({ method: request.method(), csrf: request.headers()['x-csrf-token'] })
    const step = steps[Math.min(calls.length, steps.length) - 1]!
    const answer = typeof step === 'function' ? await step() : step
    if ('items' in answer) return fulfillJson(route, 200, answer)
    const { status, code, retryAfter = null } = answer
    return fulfillJson(route, status, { detail: code, code, retryAfter })
  })
  return calls
}

const cards = (page: Page) => page.locator('.inventory-card:not(.inventory-skeleton)')
const chip = (page: Page, name: string) =>
  page.getByRole('group', { name: 'Item category' }).getByRole('button', { name })
const refreshButton = (page: Page) => page.getByRole('button', { name: 'Refresh inventory' })

test.beforeEach(async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
})

test('skeletons turn into the real items with counts, badges and fallbacks', async ({ page }) => {
  const gate = deferred<Answer>()
  await serve(page, () => gate.promise)
  await page.goto('/inventory')
  await expect(page.getByRole('status', { name: 'Loading your Steam inventory' })).toBeVisible()
  await page.screenshot({ path: 'artifacts/inventory-loading.png', animations: 'disabled' })
  gate.resolve(inventoryBody(mixedItems))

  await expect(cards(page)).toHaveCount(6)
  await expect(page.locator('.inventory-header')).toContainText('8 items · Synced just now')
  await expect(page.locator('.inventory-status')).toHaveText('Up to date')
  await expect(chip(page, 'All')).toContainText('8')
  await expect(chip(page, 'Weapons')).toContainText('3')
  await expect(chip(page, 'Knives')).toBeDisabled()
  await expect(
    cards(page).filter({ hasText: 'Fracture Case' }).locator('.inventory-quantity')
  ).toContainText('3')
  await expect(cards(page).filter({ hasText: 'Printstream' })).toContainText('StatTrak™')
  await expect(cards(page).filter({ hasText: 'Asiimov' }).locator('.souvenir')).toBeVisible()
  await expect(cards(page).filter({ hasText: 'Unknown item' })).toBeVisible()
  // One image is absent and one answers 404: both show the fallback.
  await expect(cards(page).filter({ hasText: 'Fracture Case' })).toContainText('No image')
  await expect(cards(page).filter({ hasText: 'Service Medal' })).toContainText('No image')
  await page.screenshot({ path: 'artifacts/inventory-items.png', animations: 'disabled' })
})

test('search, category, filters and sorting work without another request', async ({ page }) => {
  const calls = await serve(page, inventoryBody(mixedItems))
  await page.goto('/inventory')
  await expect(cards(page)).toHaveCount(6)

  await page.getByRole('searchbox', { name: 'Search inventory' }).fill('redline ak')
  await expect(cards(page)).toHaveCount(1)
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await chip(page, 'Cases').click()
  await expect(chip(page, 'Cases')).toHaveAttribute('aria-pressed', 'true')
  await expect(cards(page)).toHaveCount(1)
  await chip(page, 'All').click()

  const toggle = page.getByRole('button', { name: /^Filters/ })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  const sheet = page.getByRole('dialog', { name: 'Filters' })
  await expect(sheet).toBeVisible()
  await page.getByLabel('Rarity').selectOption('Covert')
  await expect(cards(page)).toHaveCount(2)
  await page.getByLabel('StatTrak™ only').check()
  await expect(cards(page)).toHaveCount(1)
  await expect(toggle).toContainText('2')
  await page.screenshot({ path: 'artifacts/inventory-filters.png', animations: 'disabled' })

  await page.getByLabel('Exterior').selectOption('Field-Tested')
  await sheet.getByRole('button', { name: 'Done' }).click()
  await expect(sheet).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'No matching items' })).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(cards(page)).toHaveCount(6)
  await toggle.click()
  await expect(page.getByRole('dialog', { name: 'Filters' })).toBeVisible()
  await page.getByLabel('Marketable').selectOption('no')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Filters' })).toHaveCount(0)
  await expect(toggle).toBeFocused()
  await expect(cards(page)).toHaveCount(1)
  await page.getByRole('button', { name: 'Clear filters' }).click()

  await page.getByLabel('Sort items').selectOption('quantity')
  await expect(cards(page).first()).toContainText('Fracture Case')
  await page.getByLabel('Sort items').selectOption('name-asc')
  await expect(cards(page).first()).toContainText('2020 Service Medal')
  expect(calls).toHaveLength(1)
})

test('details are a keyboard-friendly dialog with safe links and text', async ({ page }) => {
  await serve(page, inventoryBody(mixedItems))
  await page.goto('/inventory')
  const card = cards(page).filter({ hasText: 'Redline' })
  await card.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: 'AK-47 | Redline' })
  await expect(dialog).toContainText('0.2305')
  await expect(dialog).toContainText('Pattern template')
  expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0)
  const image = await dialog.locator('.inventory-image').boundingBox()
  expect(image!.width / image!.height).toBeCloseTo(16 / 10, 1)
  await expect(dialog.locator('.inventory-wear')).toBeVisible()
  await expect(dialog.getByRole('link', { name: 'Steam Market' })).toHaveAttribute(
    'href',
    /^https:\/\/steamcommunity\.com\/market\/listings\/730\//
  )
  await expect(dialog.getByRole('link', { name: 'Inspect in game' })).toHaveAttribute(
    'href',
    'steam://run/730//+csgo_econ_action_preview%207B6BE8F3'
  )
  await expect(dialog).toContainText('A phone browser can’t open it')
  await page.screenshot({ path: 'artifacts/inventory-details.png', animations: 'disabled' })
  // Focus stays inside, Escape closes, and focus returns to the card.
  for (let i = 0; i < 6; i++) await page.keyboard.press('Tab')
  expect(
    await page.evaluate(() => {
      const active = document.activeElement
      return active === document.body || !!active?.closest('dialog')
    })
  ).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(card).toBeFocused()

  await cards(page).filter({ hasText: 'Service Medal' }).click()
  const medal = page.getByRole('dialog', { name: '2020 Service Medal' })
  await expect(medal).toContainText('<img src=x onerror=alert(1)>')
  await expect(medal.getByRole('link')).toHaveCount(0)
  await expect(medal).not.toContainText('Wear rating')
  await medal.getByRole('button', { name: 'Close details' }).click()
  await expect(medal).toHaveCount(0)
})

test('an unexpected link scheme or image host is never rendered', async ({ page }) => {
  await serve(
    page,
    inventoryBody([
      inventoryItem(1, {
        inspectLink: 'javascript:alert(1)',
        marketUrl: 'https://evil.test/',
        imageUrl: 'https://evil.test/a.png',
        imageUrlLarge: null,
      }),
    ])
  )
  await page.goto('/inventory')
  await cards(page).click()
  await expect(page.getByRole('dialog').getByRole('link')).toHaveCount(0)
  await expect(page.locator('img[src*="evil"]')).toHaveCount(0)
})

test('manual refresh sends CSRF, keeps items visible and respects the cooldown', async ({ page }) => {
  const gate = deferred<Answer>()
  const calls = await serve(page, inventoryBody([inventoryItem(1)]), () => gate.promise)
  await page.goto('/inventory')
  await expect(cards(page)).toHaveCount(1)
  await refreshButton(page).click()
  await expect(page.locator('.inventory-status')).toHaveText('Updating')
  await expect(refreshButton(page)).toBeDisabled()
  await expect(cards(page)).toHaveCount(1)
  gate.resolve(inventoryBody(mixedItems, { refreshAvailableIn: 60 }))
  await expect(cards(page)).toHaveCount(6)
  await expect(refreshButton(page)).toBeDisabled()
  await expect(refreshButton(page)).toHaveAttribute('title', /Refresh available in/)
  expect(calls).toEqual([
    { method: 'GET', csrf: 'csrf-alice' },
    { method: 'POST', csrf: 'csrf-alice' },
  ])
})

test('stale data shows at once and is refreshed in the background', async ({ page }) => {
  const old = new Date(Date.now() - 3 * 3_600_000).toISOString()
  const gate = deferred<Answer>()
  const calls = await serve(
    page,
    inventoryBody([inventoryItem(1)], { stale: true, syncedAt: old }),
    () => gate.promise
  )
  await page.goto('/inventory')
  await expect(cards(page)).toHaveCount(1)
  await expect(page.locator('.inventory-header')).toContainText('Synced 3 h ago')
  gate.resolve(
    inventoryBody([inventoryItem(1)], {
      stale: true,
      syncedAt: old,
      refreshAvailableIn: 120,
      lastError: { code: 'steam_rate_limited', message: '', retryAfter: 120 },
    })
  )
  await expect(page.locator('.inventory-note.warn')).toContainText('Steam is limiting requests')
  await expect(page.locator('.inventory-note.warn')).toContainText('from 3 h ago')
  await expect(page.locator('.inventory-status')).toHaveText('Not updated')
  await expect(cards(page)).toHaveCount(1)
  expect(calls.map((call) => call.method)).toEqual(['GET', 'POST'])
  await page.screenshot({ path: 'artifacts/inventory-stale.png', animations: 'disabled' })
})

test('incomplete and unlisted items are disclosed', async ({ page }) => {
  await serve(
    page,
    inventoryBody([inventoryItem(1)], { status: 'partial', partialReason: 'steam_timeout', reportedCount: 40 })
  )
  await page.goto('/inventory')
  await expect(page.locator('.inventory-status')).toHaveText('Incomplete')
  await expect(page.locator('.inventory-caveat.partial')).toContainText('1 of 40 items arrived')
  await expect(page.locator('.inventory-caveat.partial')).toContainText('This list is incomplete')

  // A server-side cap is told apart from a stoppage Steam caused.
  await serve(
    page,
    inventoryBody([inventoryItem(1)], {
      status: 'partial',
      partialReason: 'item_limit',
      truncated: true,
      reportedCount: 40,
    })
  )
  await page.reload()
  await expect(page.locator('.inventory-caveat.truncated')).toContainText(
    'Capped at this server’s limit'
  )
  await expect(page.locator('.inventory-caveat.truncated')).toContainText('1 of 40 items arrived')

  await serve(page, inventoryBody([inventoryItem(1)], { reportedCount: 4, hiddenCount: 3 }))
  await page.reload()
  await expect(page.locator('.inventory-caveat.hidden')).toContainText('3 items are not listed')
})

test('an empty inventory is a success, not an error', async ({ page }) => {
  await serve(page, inventoryBody([]))
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'No CS2 items' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('a private inventory explains why and how, then recovers', async ({ page }) => {
  await serve(page, { status: 409, code: 'inventory_private' }, inventoryBody(mixedItems))
  await page.goto('/inventory')
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('without your Steam login')
  await expect(alert).toContainText('Anyone can then view your items')
  await expect(alert.getByRole('link', { name: 'Steam privacy settings' })).toHaveAttribute(
    'href',
    'https://steamcommunity.com/my/edit/settings'
  )
  await page.screenshot({ path: 'artifacts/inventory-private.png', animations: 'disabled' })
  await alert.getByRole('button', { name: 'Try again' }).click()
  await expect(cards(page)).toHaveCount(6)
})

test('a disabled provider is a configuration state, not a retryable error', async ({ page }) => {
  await serve(page, { status: 503, code: 'provider_disabled' })
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'Inventory is turned off on this server' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
  await expect(refreshButton(page)).toHaveCount(0)
  await page.screenshot({ path: 'artifacts/inventory-provider-disabled.png', animations: 'disabled' })
})

test('overflow categories stay reachable behind the disclosure and list view works', async ({ page }) => {
  const categories = [
    'weapon', 'knife', 'glove', 'agent', 'sticker', 'case', 'capsule', 'key', 'music_kit',
  ] as const
  const items = categories.map((category, index) =>
    inventoryItem(index + 1, {
      category,
      name: `Category Item ${index + 1}`,
      marketHashName: `Category Item ${index + 1}`,
    })
  )
  await serve(page, inventoryBody(items))
  await page.goto('/inventory')
  const group = page.getByRole('group', { name: 'Item category' })
  // Collapsed: the first chips plus the disclosure; nothing is clipped away.
  await expect(group.getByRole('button', { name: /more$/ })).toHaveCount(1)
  await group.getByRole('button', { name: /more$/ }).click()
  await expect(group.getByRole('button', { name: /Music Kits/ })).toBeVisible()
  await group.getByRole('button', { name: /Music Kits/ }).click()
  await expect(cards(page)).toHaveCount(1)
  await expect(cards(page)).toContainText('Category Item 9')

  await chip(page, 'All').click()
  await expect(cards(page)).toHaveCount(9)
  await page.getByRole('button', { name: 'List layout' }).click()
  await expect(page.locator('.inventory-grid.is-list')).toBeVisible()
  await expect(cards(page)).toHaveCount(9)
  await expect(cards(page).first()).toHaveClass(/is-list/)
  await page.screenshot({ path: 'artifacts/inventory-list.png', animations: 'disabled' })
  await page.getByRole('button', { name: 'Grid layout' }).click()
  await expect(page.locator('.inventory-grid.is-grid')).toBeVisible()
})


for (const [code, status, title] of [
  ['steam_unavailable', 503, 'Steam is not available'],
  ['steam_timeout', 503, 'Steam is too slow'],
  ['steam_invalid_response', 502, 'Steam sent an unreadable answer'],
  ['inventory_refused_unknown', 503, 'Steam refused the request'],
  ['steam_payload_too_large', 502, 'Steam sent an oversized answer'],
  ['daily_budget_exhausted', 503, 'The daily request budget is used up'],
] as const) {
  test(`${code} has its own message and a retry`, async ({ page }) => {
    await serve(page, { status, code }, inventoryBody([inventoryItem(1)]))
    await page.goto('/inventory')
    await expect(page.getByRole('heading', { name: title })).toBeVisible()
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(cards(page)).toHaveCount(1)
  })
}

test('a rate limit blocks retries until it is over', async ({ page }) => {
  await serve(page, { status: 503, code: 'steam_rate_limited', retryAfter: 3 }, inventoryBody(mixedItems))
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'Steam is limiting requests' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Try again in/ })).toBeDisabled()
  await page.getByRole('button', { name: 'Try again', exact: true }).click()
  await expect(cards(page)).toHaveCount(6)
})

test('a network failure is told apart from a Steam failure', async ({ page }) => {
  await page.route('**/v1/me/inventory', (route) => route.abort())
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'Can’t reach the server' })).toBeVisible()
})

test('a slow answer is announced', async ({ page }) => {
  test.setTimeout(40_000)
  const gate = deferred<Answer>()
  await serve(page, () => gate.promise)
  await page.goto('/inventory')
  await expect(page.getByText('Steam is answering slowly')).toBeVisible({ timeout: 12_000 })
  gate.resolve(inventoryBody([inventoryItem(1)]))
  await expect(cards(page)).toHaveCount(1)
  await expect(page.getByText('Steam is answering slowly')).toHaveCount(0)
})

test('an expired session returns to the welcome page', async ({ page }) => {
  await serve(page, { status: 401, code: '' })
  await page.goto('/inventory')
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByText('Your session expired')).toBeVisible()
})

test('sign-out and an account switch drop the inventory and late answers', async ({ page }) => {
  let who = aliceProfile
  await page.route('**/v1/me', (route) => fulfillJson(route, 200, who))
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  const late = deferred<Answer>()
  await serve(
    page,
    inventoryBody([inventoryItem(1)]),
    () => late.promise,
    inventoryBody([inventoryItem(2, { name: 'Bob Item' })], { steamId: bobProfile.steamId })
  )
  await page.goto('/inventory')
  await expect(cards(page)).toHaveCount(1)
  await refreshButton(page).click()
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome$/)

  interface Store {
    data: unknown
    ensureSession(force: boolean): Promise<string>
  }
  const app = `document.querySelector('#__nuxt').__vue_app__.config.globalProperties`
  const read = () => page.evaluate(`JSON.stringify(${app}.$pinia._s.get('inventory').data)`)
  expect(await read()).toBe('null')

  // Same page, no reload: Bob signs in, then Alice's old answer arrives.
  who = bobProfile
  await page.evaluate((source) => {
    const { $pinia, $router } = new Function('return ' + source)() as {
      $pinia: { _s: Map<string, Store> }
      $router: { push(path: string): Promise<unknown> }
    }
    return $pinia._s.get('companion')!.ensureSession(true).then(() => $router.push('/inventory'))
  }, app)
  await expect(cards(page)).toContainText('Bob Item')
  late.resolve(inventoryBody(mixedItems))
  await page.waitForTimeout(300)
  await expect(cards(page)).toHaveCount(1)
  await expect(cards(page)).toContainText('Bob Item')
  // Only non-sensitive keys may persist: the theme preference and the
  // cross-tab session-change signal (a timestamp/random invalidation value,
  // never identity data). Any other key — favorites, profile, tokens — fails.
  const persisted = await page.evaluate(() => ({
    keys: Object.keys(localStorage).sort(),
    signal: localStorage.getItem('cs2:session-change'),
  }))
  expect(persisted.keys.filter((k) => k !== 'cs2-theme')).toEqual(['cs2:session-change'])
  expect(persisted.signal).not.toContain(aliceProfile.steamId)
  expect(persisted.signal).not.toContain(aliceProfile.csrf)
  expect(persisted.signal).not.toContain(bobProfile.steamId)
  expect(persisted.signal).not.toContain(bobProfile.csrf)
})

test('an answer for another account is refused', async ({ page }) => {
  await serve(page, inventoryBody(mixedItems, { steamId: bobProfile.steamId }))
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'Couldn’t load your inventory' })).toBeVisible()
  await expect(cards(page)).toHaveCount(0)
})

test('thousands of items load in steps and stay searchable', async ({ page }) => {
  const many = Array.from({ length: 3000 }, (_, n) =>
    inventoryItem(n + 1, { name: `Item ${n + 1}`, marketHashName: `Item ${n + 1}`, itemType: 'Rifle' })
  )
  await serve(page, inventoryBody(many))
  await page.goto('/inventory')
  await expect(page.locator('.inventory-results')).toContainText('3,000 items')
  const first = await cards(page).count()
  expect(first).toBeLessThanOrEqual(180)
  await cards(page).last().scrollIntoViewIfNeeded()
  await expect.poll(() => cards(page).count()).toBeGreaterThan(first)
  await page.getByRole('searchbox').fill('item 2999')
  await expect(cards(page)).toHaveCount(1)
})

test('the grid fits every width in both themes and keeps two columns on phones', async ({ page }) => {
  test.setTimeout(60_000)
  await serve(page, inventoryBody(mixedItems))
  await page.goto('/inventory')
  await page.getByRole('button', { name: /^Filters/ }).click()
  for (const [width, columns] of [[320, 2], [360, 2], [390, 2], [430, 2], [1280, 3]] as const) {
    await page.setViewportSize({ width, height: 844 })
    // The global pressed-state transform temporarily scales a 44px control to
    // 43.12px. Wait for both the pressed state and its transform transition to
    // finish; a persistent scale or undersized target still fails the test.
    await page.waitForFunction(() => {
      const controls = [...document.querySelectorAll('.inventory button, .inventory a, .inventory select')]
      return controls.every((element) => {
        if (element.matches(':active')) return false
        const transform = getComputedStyle(element).transform
        if (transform === 'none') return true
        const matrix = transform.match(/^matrix\(([^)]+)\)$/)?.[1].split(',').map(Number)
        if (!matrix || matrix.length !== 6) return true
        const [a, b, c, d] = matrix
        // Translation does not change a target's dimensions; scale does.
        return Math.hypot(a, b) === 1 && Math.hypot(c, d) === 1
      })
    })
    const layout = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - window.innerWidth,
      columns: getComputedStyle(document.querySelector('.inventory-grid')!).gridTemplateColumns.split(' ').length,
      // content-visibility culls off-screen cards by design (height 0);
      // uniformity is asserted over rendered cards, allowing 1px of
      // sub-pixel rounding between columns.
      heights: (() => {
        const values = [...document.querySelectorAll('.inventory-card .inventory-image')]
          .map((element) => element.getBoundingClientRect().height)
          .filter((height) => height > 0)
        return values.length ? Math.max(...values) - Math.min(...values) : 0
      })(),
      smallTargets: [...document.querySelectorAll('.inventory button, .inventory a, .inventory select')]
        .map((element) => {
          const box = element.getBoundingClientRect()
          return {
            tag: element.tagName.toLowerCase(),
            className: element.className,
            text: (element.textContent || '').trim().slice(0, 80),
            width: box.width,
            height: box.height,
            active: element.matches(':active'),
          }
        })
        // Keep raw dimensions for diagnostics, but ignore only 0.01px of
        // browser rounding when enforcing the 44px minimum in both directions.
        .filter(
          (target) =>
            target.width > 0 &&
            (Math.round(target.height * 100) / 100 < 44 ||
              Math.round(target.width * 100) / 100 < 44)
        ),
    }))
    expect(layout).toMatchObject({ overflow: 0, columns })
    expect(layout.smallTargets, JSON.stringify(layout.smallTargets)).toEqual([])
    expect(layout.heights).toBeLessThanOrEqual(1)
    await page.screenshot({ path: `artifacts/inventory-${width}.png`, animations: 'disabled' })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
    document.documentElement.style.colorScheme = 'light'
  })
  await page.screenshot({ path: 'artifacts/inventory-light.png', animations: 'disabled' })
})

test('reduced motion stops the animations', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const gate = deferred<Answer>()
  await serve(page, () => gate.promise)
  await page.goto('/inventory')
  const names = () =>
    page.evaluate(() =>
      ['.inventory-skeleton i', '.inventory-spin', '.inventory-sheet', '.inventory-grid li']
        .map((selector) => document.querySelector(selector))
        .filter((element) => element !== null)
        .map((element) => getComputedStyle(element).animationName)
    )
  await expect(page.locator('.inventory-skeleton').first()).toBeVisible()
  expect(await names()).toEqual(['none', 'none'])
  gate.resolve(inventoryBody(mixedItems))
  await cards(page).first().click()
  expect(await names()).toEqual(['none', 'none'])
})
