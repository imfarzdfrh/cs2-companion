import { expect, test, type Page } from '@playwright/test'
import type { MarketCapabilities, MarketCatalog, MarketPricePoint, Profile } from '../../packages/types'
import { aliceProfile, bobProfile, deferred, mockAppData, mockSessionUser } from './support/mocks'
import { marketCapabilities, marketItems, marketPoint, mockMarket, type MarketMockOptions } from './support/market'

test.beforeEach(async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
})

async function openMarket(page: Page, options: MarketMockOptions = {}) {
  const mock = await mockMarket(page, options)
  await page.goto('/market', { waitUntil: 'domcontentloaded' })
  await expect(page.locator('.market-page')).toBeVisible({ timeout: 15_000 })
  return mock
}

const cards = (page: Page) => page.locator('.market-card:not(.market-skeleton)')
const marketCalls = (calls: { path: string }[]) => calls.filter((call) => call.path.startsWith('/v1/market/'))

interface MarketProbe {
  companion: { profile: Profile | null; authStatus: string }
  market: { open: () => Promise<void>; cancelRequests: () => void; setSearch: (value: string) => void }
}
declare global {
  interface Window { __marketProbe?: MarketProbe }
}

async function installMarketProbe(page: Page) {
  await page.evaluate(() => {
    const root = document.querySelector('#__nuxt') as HTMLElement & {
      __vue_app__: { config: { globalProperties: { $pinia: { _s: Map<string, unknown> } } } }
    }
    const stores = root.__vue_app__.config.globalProperties.$pinia._s
    window.__marketProbe = {
      companion: stores.get('companion') as MarketProbe['companion'],
      market: stores.get('market') as MarketProbe['market'],
    }
  })
}

function catalogResponse(items: MarketPricePoint[], url: URL): MarketCatalog {
  const pageNumber = Number(url.searchParams.get('page') || 1)
  const pageSize = Number(url.searchParams.get('page_size') || 20)
  return {
    provider: 'non-production-fixture',
    currency: 'EUR',
    status: 'fresh',
    page: pageNumber,
    pageSize,
    total: items.length,
    lastSyncAt: '2026-12-29T12:00:00Z',
    items,
  }
}

test('active catalog renders premium cards, verified badges and honest unavailable prices', async ({ page }) => {
  const mock = await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  await expect(page.locator('.market-results-bar')).toContainText('3 loaded')
  await expect(cards(page).filter({ hasText: 'Redline' })).toContainText('€12.34')
  await expect(cards(page).filter({ hasText: 'Printstream' })).toContainText('StatTrak™')
  await expect(cards(page).filter({ hasText: 'Printstream' })).toContainText('Price unavailable')
  await expect(cards(page).filter({ hasText: 'Printstream' })).not.toContainText('€0.00')
  await expect(cards(page).filter({ hasText: 'Asiimov' })).toContainText('Souvenir')
  await expect(page.locator('img[src*="skinport"], img[src*="steamstatic"]')).toHaveCount(0)
  await expect(page.locator('.market-image-fallback')).toHaveCount(3)
  expect(marketCalls(mock.calls).map((call) => call.path)).toEqual(['/v1/market/capabilities', '/v1/market/catalog'])
  await page.screenshot({ path: 'artifacts/market-active-390.png', fullPage: true, animations: 'disabled' })
})

test('stale and unavailable values stay explicit and never become zero', async ({ page }) => {
  const stale = marketPoint({
    status: 'stale',
    fetchedAt: '2026-12-28T12:00:00Z',
    sourceUpdatedAt: '2026-12-28T11:00:00Z',
  })
  const unavailable = marketPoint({
    skinKey: 'Unavailable skin',
    marketHashName: 'Unavailable skin',
    status: 'unavailable',
    listingMinMinor: null,
    listingMaxMinor: null,
    listingMeanMinor: null,
    listingMedianMinor: null,
    suggestedPriceMinor: null,
    quantity: null,
  })
  await openMarket(page, { items: [stale, unavailable] })
  await expect(cards(page)).toHaveCount(2)
  await expect(cards(page).filter({ hasText: 'Redline' })).toContainText('Stale')
  await expect(cards(page).filter({ hasText: 'Unavailable skin' })).toContainText('Price unavailable')
  await expect(page.locator('.market-card').filter({ hasText: '€0.00' })).toHaveCount(0)
})

for (const [name, capabilities, title] of [
  ['disabled', marketCapabilities({ state: 'disabled', enabled: false }), 'Market prices are turned off'],
  ['unauthorized', marketCapabilities({ state: 'unauthorized', enabled: false }), 'Market access is not authorized'],
  ['misconfigured', marketCapabilities({ supportedCurrencies: ['EUR', 'USD'] }), 'Market provider is not configured correctly'],
  ['decoder missing', marketCapabilities({ decoderAvailable: false }), 'Market decoder is unavailable'],
  ['limiter unavailable', marketCapabilities({ limiterMode: 'memory' }), 'Market rate limiting needs configuration'],
] as const) {
  test(`${name} state is complete and sends no price requests`, async ({ page }) => {
    const mock = await openMarket(page, { capabilities })
    await expect(page.getByRole('heading', { name: title })).toBeVisible()
    await expect(page.locator('.market-state-panel')).toBeVisible()
    expect(marketCalls(mock.calls).map((call) => call.path)).toEqual(['/v1/market/capabilities'])
    await page.screenshot({ path: `artifacts/market-${name.replace(' ', '-')}.png`, fullPage: true, animations: 'disabled' })
  })
}

test('rate limiting shows a countdown and never silently retries', async ({ page }) => {
  const mock = await openMarket(page, {
    catalog: () => ({
      status: 429,
      body: { detail: 'Provider limited', code: 'provider_rate_limited', retryAfter: 3 },
    }),
  })
  await expect(page.getByRole('alert')).toContainText('Provider is rate limited')
  await expect(page.getByRole('button', { name: /Try again in/ })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Refresh market' })).toBeDisabled()
  await installMarketProbe(page)
  await page.evaluate(() => window.__marketProbe!.market.setSearch('redline'))
  await page.waitForTimeout(350)
  expect(marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')).toHaveLength(1)
  await expect(page.getByRole('alert')).toContainText('Provider is rate limited')
  expect(marketCalls(mock.calls).map((call) => call.path)).toEqual(['/v1/market/capabilities', '/v1/market/catalog'])
  await page.screenshot({ path: 'artifacts/market-rate-limited.png', fullPage: true, animations: 'disabled' })
})

test('search is debounced for 250 ms and uses the server catalog', async ({ page }) => {
  const mock = await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  const search = page.getByRole('searchbox', { name: 'Search market catalog' })
  await search.fill('redline')
  await page.waitForTimeout(100)
  expect(marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')).toHaveLength(1)
  await expect(cards(page)).toHaveCount(1, { timeout: 3_000 })
  const catalogCalls = marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')
  expect(catalogCalls).toHaveLength(2)
  expect(catalogCalls[1]!.search).toContain('search=redline')
  await expect(page.locator('.market-results-bar')).toContainText('1 of 1 loaded results match')
})

test('a late catalog response cannot overwrite a newer search', async ({ page }) => {
  const gate = deferred<void>()
  let first = true
  const mock = await mockMarket(page, {
    catalog: async (url) => {
      if (first) {
        first = false
        await gate.promise
        return catalogResponse([
          marketPoint({ skinKey: 'Stale old skin', marketHashName: 'Stale old skin' }),
        ], url)
      }
      return catalogResponse(marketItems.filter((point) => point.skinKey.includes('Redline')), url)
    },
  })
  await page.goto('/market', { waitUntil: 'domcontentloaded' })
  const search = page.getByRole('searchbox', { name: 'Search market catalog' })
  await expect(search).toBeVisible({ timeout: 15_000 })
  await expect.poll(() => marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog').length).toBe(1)
  await search.fill('redline')
  await expect(cards(page)).toHaveCount(1, { timeout: 4_000 })
  await expect(cards(page)).toContainText('Redline')
  gate.resolve()
  await page.waitForTimeout(400)
  await expect(cards(page)).toHaveCount(1)
  await expect(page.locator('.market-card').filter({ hasText: 'Stale old skin' })).toHaveCount(0)
  expect(marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')).toHaveLength(2)
})

test('empty search has an intentional state and clearing restores results', async ({ page }) => {
  await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  await page.getByRole('searchbox', { name: 'Search market catalog' }).fill('no-such-skin')
  await expect(page.getByRole('heading', { name: /No skins match/ })).toBeVisible({ timeout: 4_000 })
  await page.getByRole('button', { name: 'Clear search', exact: true }).click()
  await expect(cards(page)).toHaveCount(3)
})

test('filters and sorting are local to loaded results and list view works', async ({ page }) => {
  const mock = await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  await page.getByRole('button', { name: /^Filters/ }).click()
  await page.getByLabel('Exterior').selectOption('Minimal Wear')
  await page.getByLabel('StatTrak™ only').check()
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(cards(page)).toHaveCount(1)
  await expect(cards(page)).toContainText('Printstream')
  await page.locator('.market-sort-button').click()
  await page.locator('input[value="price-desc"]').check()
  await page.getByRole('button', { name: 'Apply sorting' }).click()
  await page.getByRole('button', { name: 'List layout' }).click()
  await expect(page.locator('.market-grid.is-list')).toBeVisible()
  expect(marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')).toHaveLength(1)
  await page.screenshot({ path: 'artifacts/market-list.png', fullPage: true, animations: 'disabled' })
})

test('filter and sort dialogs trap focus and return it to their triggers', async ({ page }) => {
  await openMarket(page)
  for (const [triggerName, dialogName] of [
    [/^Filters/, 'Filter market'],
    [/Catalog order/, 'Sort market'],
  ] as const) {
    const trigger = page.getByRole('button', { name: triggerName })
    await trigger.click()
    const dialog = page.getByRole('dialog', { name: dialogName })
    await expect(dialog).toBeVisible()
    for (let index = 0; index < 6; index += 1) await page.keyboard.press('Tab')
    expect(await page.evaluate(() => {
      const active = document.activeElement
      return active === document.body || !!active?.closest('dialog')
    })).toBe(true)
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(trigger).toBeFocused()
  }
})

test('Load More is bounded and preserves the server total', async ({ page }) => {
  const many = Array.from({ length: 45 }, (_, index) =>
    marketPoint({
      skinKey: `Fixture Skin ${String(index + 1).padStart(2, '0')}`,
      marketHashName: `Fixture Skin ${String(index + 1).padStart(2, '0')}`,
      listingMinMinor: 1000 + index,
      quantity: index + 1,
    })
  )
  const mock = await openMarket(page, { items: many })
  await expect(cards(page)).toHaveCount(20)
  await expect(page.locator('.market-results-bar')).toContainText('45 in catalog')
  await page.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect(cards(page)).toHaveCount(40)
  await page.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect(cards(page)).toHaveCount(45)
  await expect(page.getByRole('button', { name: 'Load more', exact: true })).toHaveCount(0)
  expect(marketCalls(mock.calls).filter((call) => call.path === '/v1/market/catalog')).toHaveLength(3)
})

test('details include prices, aggregate sales, safe links and focus return', async ({ page }) => {
  await openMarket(page)
  const card = cards(page).filter({ hasText: 'Redline' })
  await card.click()
  const dialog = page.getByRole('dialog', { name: /AK-47 \| Redline/ })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('€12.34')
  await expect(dialog).toContainText('€14.50')
  await expect(dialog).toContainText('€14.00')
  await expect(dialog).toContainText('24 hours')
  await expect(dialog).toContainText('90 days')
  await expect(dialog).toContainText('Aggregates only')
  await expect(dialog.getByRole('link', { name: 'Skinport item' })).toHaveAttribute('href', /^https:\/\/skinport\.com\/item\//)
  await page.screenshot({ path: 'artifacts/market-details.png', animations: 'disabled' })
  expect(await dialog.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true)
  await dialog.evaluate((element) => element.scrollTo({ top: element.scrollHeight }))
  await expect(dialog.getByRole('heading', { name: 'Rolling sales aggregates' })).toBeVisible()
  await expect(dialog.locator('.market-sales-table')).toBeVisible()
  await page.screenshot({ path: 'artifacts/market-sales.png', animations: 'disabled' })
  for (let index = 0; index < 8; index += 1) await page.keyboard.press('Tab')
  expect(await page.evaluate(() => {
    const active = document.activeElement
    return active === document.body || !!active?.closest('dialog')
  })).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(card).toBeFocused()
})

test('ambiguous families never substitute a generic price for a verified variant', async ({ page }) => {
  const family = 'AK-47 | Doppler (Field-Tested)'
  const bare = marketPoint({
    skinKey: family,
    marketHashName: family,
    variantAmbiguous: true,
    status: 'unavailable',
    listingMinMinor: null,
    listingMaxMinor: null,
    listingMeanMinor: null,
    listingMedianMinor: null,
    suggestedPriceMinor: null,
    quantity: null,
  })
  const phase = (number: number): MarketPricePoint => marketPoint({
    skinKey: `${family}::phase-${number}`,
    marketHashName: family,
    variant: `Phase ${number}`,
    listingMinMinor: number === 2 ? 2200 : 1800,
    listingMedianMinor: 2000,
    suggestedPriceMinor: 1900,
    quantity: 2,
  })
  await openMarket(page, { items: [bare, phase(1), phase(2)] })
  await cards(page).filter({ hasText: 'Doppler' }).first().click()
  const dialog = page.getByRole('dialog', { name: /Doppler/ })
  await expect(dialog).toContainText('No generic price is assigned')
  await expect(dialog).not.toContainText('€22.00')
  await dialog.getByRole('button', { name: 'Phase 2', exact: true }).click()
  await expect(dialog).toContainText('€22.00')
  await expect(dialog.getByRole('button', { name: 'Phase 2', exact: true })).toHaveAttribute('aria-pressed', 'true')
})

test('deep links fetch the exact item and sales without inventing a point', async ({ page }) => {
  const mock = await mockMarket(page)
  const key = marketItems[0]!.skinKey
  await page.goto(`/market?skin=${encodeURIComponent(key)}`, { waitUntil: 'domcontentloaded' })
  const dialog = page.getByRole('dialog', { name: /Redline/ })
  await expect(dialog).toBeVisible({ timeout: 15_000 })
  expect(marketCalls(mock.calls).some((call) => call.path.includes('/sales'))).toBe(true)
  expect(marketCalls(mock.calls).some((call) => call.path.includes('/items/'))).toBe(true)
})

test('manual refresh reconciles one bounded batch and keeps prices read-only', async ({ page }) => {
  const mock = await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  await page.getByRole('button', { name: 'Refresh market' }).click()
  await expect.poll(() => marketCalls(mock.calls).some((call) => call.path === '/v1/market/prices/batch' && call.method === 'POST')).toBe(true)
  const batch = marketCalls(mock.calls).find((call) => call.path === '/v1/market/prices/batch')!
  expect((batch.body as { keys: string[] }).keys).toHaveLength(3)
  await expect(page.getByRole('button', { name: /purchase|sell/i })).toHaveCount(0)
})

test('320–tablet layouts have no page overflow and light theme is captured', async ({ page }) => {
  await openMarket(page)
  await expect(cards(page)).toHaveCount(3)
  for (const width of [320, 360, 390, 430, 768]) {
    await page.setViewportSize({ width, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const smallTargets = await page.locator('.market-page button:visible, .market-page a:visible').evaluateAll((elements) =>
      elements.filter((element) => {
        const box = element.getBoundingClientRect()
        return box.width > 0 && (box.width < 44 || box.height < 44)
      }).length
    )
    expect(smallTargets).toBe(0)
    await page.screenshot({ path: `artifacts/market-${width}.png`, fullPage: true, animations: 'disabled' })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => { document.documentElement.dataset.theme = 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.screenshot({ path: 'artifacts/market-light-390.png', fullPage: true, animations: 'disabled' })
})

test('reduced motion disables sheet and skeleton animation', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openMarket(page)
  await page.getByRole('button', { name: /^Filters/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Filter market' })
  await expect(dialog).toBeVisible()
  expect(await dialog.evaluate((element) => getComputedStyle(element).animationName)).toBe('none')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
})

test('account switching fences a late Alice response and keeps Bob isolated', async ({ page }) => {
  const gate = deferred<void>()
  let aliceRequested = false
  let bobRequested = false
  const alicePoint = marketPoint({ skinKey: 'Alice private skin', marketHashName: 'Alice private skin' })
  const bobPoint = marketPoint({ skinKey: 'Bob private skin', marketHashName: 'Bob private skin' })
  await mockMarket(page, {
    catalog: async (url, request) => {
      if (request.headers()['x-csrf-token'] === 'csrf-bob') {
        bobRequested = true
        return catalogResponse([bobPoint], url)
      }
      aliceRequested = true
      await gate.promise
      return catalogResponse([alicePoint], url)
    },
  })
  await page.goto('/market', { waitUntil: 'domcontentloaded' })
  await expect.poll(() => aliceRequested).toBe(true)
  await installMarketProbe(page)
  try {
    await page.evaluate((bob) => {
      window.__marketProbe!.companion.profile = bob
    }, bobProfile)
    await expect.poll(() => bobRequested).toBe(true)
    await expect(cards(page)).toHaveCount(1)
    await expect(cards(page)).toContainText('Bob private skin')
    gate.resolve()
    await page.waitForTimeout(400)
    await expect(cards(page)).toHaveCount(1)
    await expect(cards(page)).toContainText('Bob private skin')
    await expect(page.locator('.market-card').filter({ hasText: 'Alice private skin' })).toHaveCount(0)
    const storageKeys = await page.evaluate(() => Object.keys(localStorage))
    expect(storageKeys.some((key) => /market|price/i.test(key))).toBe(false)
  } finally {
    gate.resolve()
  }
})

test('logout cancels pending market work and leaves no provider values behind', async ({ page }) => {
  const gate = deferred<void>()
  let requested = false
  await mockMarket(page, {
    catalog: async (url) => {
      requested = true
      await gate.promise
      return catalogResponse([
        marketPoint({ skinKey: 'Logged out skin', marketHashName: 'Logged out skin' }),
      ], url)
    },
  })
  await page.route('**/v1/auth/logout', (route) => route.fulfill({ status: 204 }))
  await page.goto('/market', { waitUntil: 'domcontentloaded' })
  await expect.poll(() => requested).toBe(true)
  try {
    await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page).toHaveURL(/\/welcome$/)
    gate.resolve()
    await page.waitForTimeout(400)
    await expect(page.locator('.market-card')).toHaveCount(0)
    const storageKeys = await page.evaluate(() => Object.keys(localStorage))
    expect(storageKeys.some((key) => /market|price/i.test(key))).toBe(false)
  } finally {
    gate.resolve()
  }
})

test('an expired market session returns to Welcome without fallback prices', async ({ page }) => {
  await mockMarket(page, {
    catalog: () => ({ status: 401, body: { detail: 'Expired', code: 'unauthorized', retryAfter: null } }),
  })
  await page.goto('/market', { waitUntil: 'domcontentloaded' })
  await expect(page).toHaveURL(/\/welcome$/, { timeout: 15_000 })
  await expect(page.locator('.market-card')).toHaveCount(0)
})
