import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'
import type {
  MarketCapabilities,
  MarketPricePoint,
} from '../packages/types/index.ts'
import { createApi } from '../packages/api-client/index.ts'
import {
  applyFilters,
  defaultMarketFilters,
  errorCopy,
  formatMinorUnits,
  marketStateCopy,
  marketStateKind,
  parseMinorInput,
  phaseLabel,
  safeAuthorizedImageUrl,
  safeMarketUrl,
  skinKeyParts,
  sortItems,
  type MarketSort,
} from '../apps/mobile/app/utils/market.ts'

const originalFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = originalFetch
})

function capabilities(overrides: Partial<MarketCapabilities> = {}): MarketCapabilities {
  return {
    provider: 'fixture-provider',
    state: 'active',
    enabled: true,
    defaultCurrency: 'EUR',
    supportedCurrencies: ['EUR'],
    catalogRefreshSeconds: 330,
    salesRefreshSeconds: 330,
    maxStaleSeconds: 3600,
    lastSyncAt: '2026-12-29T12:00:00Z',
    itemCount: 3,
    lastSalesSyncAt: '2026-12-29T12:00:00Z',
    salesItemCount: 3,
    storageMode: 'memory',
    limiterMode: 'persistent',
    decoderAvailable: true,
    note: null,
    ...overrides,
  }
}

function point(overrides: Partial<MarketPricePoint> = {}): MarketPricePoint {
  const name = 'AK-47 | Redline (Field-Tested)'
  return {
    skinKey: name,
    marketHashName: name,
    variant: null,
    variantAmbiguous: false,
    provider: 'fixture-provider',
    currency: 'EUR',
    status: 'fresh',
    listingMinMinor: 1234,
    listingMaxMinor: 2000,
    listingMeanMinor: 1500,
    listingMedianMinor: 1450,
    suggestedPriceMinor: 1400,
    quantity: 4,
    isStatTrak: false,
    isSouvenir: false,
    exterior: 'Field-Tested',
    weapon: 'AK-47',
    itemPage: 'https://skinport.com/item/123',
    marketPage: 'https://skinport.com/market/123',
    sourceUpdatedAt: '2026-12-29T11:00:00Z',
    fetchedAt: '2026-12-29T12:00:00Z',
    ...overrides,
  }
}

const redline = point()
const printstream = point({
  skinKey: 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
  marketHashName: 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
  listingMinMinor: null,
  listingMedianMinor: null,
  suggestedPriceMinor: null,
  quantity: null,
  status: 'unavailable',
  isStatTrak: true,
  exterior: 'Minimal Wear',
  weapon: 'M4A1-S',
})
const souvenir = point({
  skinKey: 'Souvenir AWP | Asiimov (Field-Tested)',
  marketHashName: 'Souvenir AWP | Asiimov (Field-Tested)',
  listingMinMinor: 5000,
  quantity: 1,
  isSouvenir: true,
  exterior: 'Field-Tested',
  weapon: 'AWP',
})
const items = [redline, printstream, souvenir]

test('minor units preserve zero, format integers and never turn null into zero', () => {
  assert.equal(formatMinorUnits(null, 'EUR'), '—')
  assert.equal(formatMinorUnits(0, 'EUR'), '€0.00')
  assert.equal(formatMinorUnits(1234, 'EUR'), '€12.34')
  assert.equal(formatMinorUnits(123456789, 'EUR', 'en'), '€1,234,567.89')
  assert.equal(formatMinorUnits(1.5, 'EUR'), '—')
  assert.equal(formatMinorUnits(Number.MAX_SAFE_INTEGER, 'EUR') === '—', false)
})

test('capability copy fails closed for every non-ready state', () => {
  assert.equal(marketStateKind(capabilities()), 'ready')
  assert.equal(marketStateKind(capabilities({ state: 'disabled', enabled: false })), 'disabled')
  assert.equal(marketStateKind(capabilities({ state: 'unauthorized', enabled: false })), 'unauthorized')
  assert.equal(marketStateKind(capabilities({ supportedCurrencies: ['EUR', 'USD'] })), 'misconfigured')
  assert.equal(marketStateKind(capabilities({ decoderAvailable: false })), 'decoder_missing')
  assert.equal(marketStateKind(capabilities({ limiterMode: 'memory' })), 'limiter_unavailable')
  for (const state of ['disabled', 'unauthorized', 'misconfigured'] as const) {
    const copy = marketStateCopy(capabilities({ state, enabled: state === 'active' }))
    assert.ok(copy.title.length > 0)
    assert.match(copy.action, /owner|Check back|contact/i)
  }
  assert.equal(marketStateCopy(capabilities({ decoderAvailable: false })).kind, 'decoder_missing')
})

test('all disclosed market errors have safe copy and prototype keys are harmless', () => {
  for (const code of [
    'provider_rate_limited', 'provider_pacing', 'api_rate_limited', 'limiter_unavailable',
    'provider_timeout', 'provider_unavailable', 'unsupported_currency', 'invalid_skin_key',
    'payload_too_large', 'invalid_request',
  ]) {
    const copy = errorCopy(code, 12)
    assert.equal(copy.code, code)
    assert.equal(copy.retryAfter, 12)
    assert.ok(copy.title.length > 0)
  }
  assert.equal(errorCopy('__proto__').code, 'unknown')
  assert.equal(errorCopy('network', null).retryAfter, null)
})

test('filters use only verified metadata and missing prices never become zero', () => {
  const filters = { ...defaultMarketFilters(), search: 'redline' }
  assert.deepEqual(applyFilters(items, filters).map((item) => item.skinKey), [redline.skinKey])
  assert.deepEqual(
    applyFilters(items, { ...defaultMarketFilters(), statTrak: true }).map((item) => item.skinKey),
    [printstream.skinKey]
  )
  assert.deepEqual(
    applyFilters(items, { ...defaultMarketFilters(), souvenir: true }).map((item) => item.skinKey),
    [souvenir.skinKey]
  )
  assert.deepEqual(
    applyFilters(items, { ...defaultMarketFilters(), exterior: 'Minimal Wear' }).map((item) => item.skinKey),
    [printstream.skinKey]
  )
  assert.deepEqual(
    applyFilters(items, { ...defaultMarketFilters(), minPriceMinor: 1000, maxPriceMinor: 2000 }),
    [redline]
  )
  assert.deepEqual(applyFilters(items, { ...defaultMarketFilters(), minPriceMinor: 0 }), [redline, souvenir])
})

test('sorting is stable, non-mutating and keeps missing values last', () => {
  const before = items.map((item) => item.skinKey)
  const priceOrder = (sort: MarketSort) => sortItems(items, sort).map((item) => item.skinKey)
  assert.deepEqual(priceOrder('price-asc'), [redline.skinKey, souvenir.skinKey, printstream.skinKey])
  assert.deepEqual(priceOrder('price-desc'), [souvenir.skinKey, redline.skinKey, printstream.skinKey])
  assert.equal(sortItems(items, 'quantity-desc')[0]!.skinKey, redline.skinKey)
  assert.equal(sortItems(items, 'quantity-asc').at(-1)!.skinKey, printstream.skinKey)
  assert.deepEqual(items.map((item) => item.skinKey), before)
  assert.deepEqual(sortItems(items, 'default').map((item) => item.skinKey), before)
})

test('key and variant presentation never invents a missing phase', () => {
  assert.deepEqual(skinKeyParts('AK-47 | Doppler ::phase-2'), {
    name: 'AK-47 | Doppler',
    variant: 'phase-2',
  })
  assert.equal(phaseLabel('phase-2'), 'Phase 2')
  assert.equal(phaseLabel(null), 'Variant not supplied')
  assert.deepEqual(skinKeyParts('Plain Skin'), { name: 'Plain Skin', variant: null })
})

test('market links and future artwork sources use explicit allowlists', () => {
  assert.equal(safeMarketUrl('https://skinport.com/item/123', 'item'), 'https://skinport.com/item/123')
  assert.equal(safeMarketUrl('https://www.skinport.com/market/123', 'market'), 'https://www.skinport.com/market/123')
  for (const bad of [
    'javascript:alert(1)', 'https://evil.test/item/123', 'https://skinport.com.evil.test/item/123',
    'http://skinport.com/item/123', 'https://skinport.com/login',
  ]) assert.equal(safeMarketUrl(bad, bad.includes('/market/') ? 'market' : 'item'), null)
  assert.equal(safeAuthorizedImageUrl('https://images.evil.test/skin.png'), null)
  assert.equal(safeAuthorizedImageUrl('https://images.authorized.test/skin.png', ['images.authorized.test']), 'https://images.authorized.test/skin.png')
  assert.equal(safeAuthorizedImageUrl('/authorized/skin.png'), '/authorized/skin.png')
  assert.equal(safeMarketUrl('https://steamcommunity.com/market/listings/730/AK-47', 'market'), 'https://steamcommunity.com/market/listings/730/AK-47')
  assert.equal(safeMarketUrl('https://steamcommunity.com/market/listings/440/AK-47', 'market'), null)
  assert.equal(safeMarketUrl('https://steamcommunity.com/market/listings/730/test?x=1', 'market'), null)
  assert.equal(safeAuthorizedImageUrl('https://cdn.cs2c.app/images/example.png', ['cdn.cs2c.app']), 'https://cdn.cs2c.app/images/example.png')
  assert.equal(safeAuthorizedImageUrl('https://cdn.cs2c.app/other/example.png', ['cdn.cs2c.app']), null)
})

test('minor-unit inputs reject decimals and unsafe values', () => {
  assert.equal(parseMinorInput(''), null)
  assert.equal(parseMinorInput('1250'), 1250)
  assert.ok(Number.isNaN(parseMinorInput('12.50')))
  assert.ok(Number.isNaN(parseMinorInput('-1')))
})

test('caller abort remains an AbortError rather than a timeout', async () => {
  const controller = new AbortController()
  globalThis.fetch = (_input, init) =>
    new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(init.signal?.reason), { once: true })
    })
  const request = createApi('https://api.test')('/v1/market/catalog', 'GET', undefined, controller.signal)
  controller.abort()
  await assert.rejects(request, (error: unknown) => (error as Error).name === 'AbortError')
})
