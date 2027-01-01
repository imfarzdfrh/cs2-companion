import type { Page, Request, Route } from '@playwright/test'
import type {
  MarketCapabilities,
  MarketCatalog,
  MarketPricePoint,
  MarketSalesHistory,
} from '../../../packages/types'
import { fulfillJson } from './mocks'

/** Static, explicitly non-production fixtures used only by isolated tests. */
export function marketCapabilities(overrides: Partial<MarketCapabilities> = {}): MarketCapabilities {
  return {
    provider: 'non-production-fixture',
    state: 'active',
    enabled: true,
    defaultCurrency: 'EUR',
    supportedCurrencies: ['EUR'],
    catalogRefreshSeconds: 330,
    salesRefreshSeconds: 330,
    maxStaleSeconds: 3600,
    lastSyncAt: '2026-12-29T12:00:00Z',
    itemCount: 6,
    lastSalesSyncAt: '2026-12-29T12:00:00Z',
    salesItemCount: 6,
    storageMode: 'memory',
    limiterMode: 'persistent',
    decoderAvailable: true,
    note: null,
    ...overrides,
  }
}

export function marketPoint(overrides: Partial<MarketPricePoint> = {}): MarketPricePoint {
  const name = 'AK-47 | Redline (Field-Tested)'
  return {
    skinKey: name,
    marketHashName: name,
    variant: null,
    variantAmbiguous: false,
    provider: 'non-production-fixture',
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

export const marketItems: MarketPricePoint[] = [
  marketPoint(),
  marketPoint({
    skinKey: 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
    marketHashName: 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
    listingMinMinor: null,
    listingMaxMinor: null,
    listingMeanMinor: null,
    listingMedianMinor: null,
    suggestedPriceMinor: null,
    quantity: null,
    status: 'unavailable',
    isStatTrak: true,
    exterior: 'Minimal Wear',
    weapon: 'M4A1-S',
    itemPage: null,
    marketPage: null,
  }),
  marketPoint({
    skinKey: 'Souvenir AWP | Asiimov (Field-Tested)',
    marketHashName: 'Souvenir AWP | Asiimov (Field-Tested)',
    listingMinMinor: 5000,
    listingMedianMinor: 4800,
    suggestedPriceMinor: 4700,
    quantity: 1,
    isSouvenir: true,
    weapon: 'AWP',
  }),
]

export type MarketReply = { status: number; body: unknown }
export type MarketCall = { method: string; path: string; search: string; body?: unknown }

function isReply(value: unknown): value is MarketReply {
  return (
    !!value &&
    typeof value === 'object' &&
    typeof (value as { status?: unknown }).status === 'number' &&
    'body' in value
  )
}

function error(status: number, code: string, retryAfter: number | null = null): MarketReply {
  return { status, body: { detail: code, code, retryAfter } }
}

function salesFor(point: MarketPricePoint): MarketSalesHistory {
  const period = point.listingMinMinor === null ? null : {
    minMinor: point.listingMinMinor,
    maxMinor: point.listingMaxMinor,
    avgMinor: point.listingMeanMinor,
    medianMinor: point.listingMedianMinor,
    volume: point.quantity,
  }
  return {
    skinKey: point.skinKey,
    marketHashName: point.marketHashName,
    variant: point.variant,
    variantAmbiguous: point.variantAmbiguous,
    provider: point.provider,
    currency: point.currency,
    status: point.status,
    isAggregatedOnly: true,
    last24Hours: period,
    last7Days: period,
    last30Days: period,
    last90Days: period,
    fetchedAt: point.fetchedAt,
  }
}

type MaybePromise<T> = T | Promise<T>

export interface MarketMockOptions {
  capabilities?: MarketCapabilities
  items?: MarketPricePoint[]
  catalog?: (url: URL, request: Request) => MaybePromise<MarketCatalog | MarketReply>
  item?: (key: string) => MaybePromise<MarketPricePoint | MarketReply>
  sales?: (key: string) => MaybePromise<MarketSalesHistory | MarketReply>
  batch?: (keys: string[]) => MaybePromise<Record<string, MarketPricePoint> | MarketReply>
}

/**
 * Installs only /v1/market routes. No test performs a live provider request.
 * Handlers can return a typed reply to exercise rate limits and failures.
 */
export async function mockMarket(page: Page, options: MarketMockOptions = {}) {
  const items = options.items ?? marketItems
  const capabilities = options.capabilities ?? marketCapabilities({ itemCount: items.length, salesItemCount: items.length })
  const calls: MarketCall[] = []

  async function send(route: Route, value: unknown) {
    if (isReply(value)) return fulfillJson(route, value.status, value.body)
    return fulfillJson(route, 200, value)
  }

  await page.route('**/v1/market/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    let body: unknown
    if (request.method() === 'POST' && request.postData()) {
      try { body = JSON.parse(request.postData()!) } catch { body = null }
    }
    calls.push({ method: request.method(), path, search: url.search, body })

    if (path === '/v1/market/capabilities') return send(route, capabilities)
    if (path === '/v1/market/catalog') {
      if (options.catalog) return send(route, await options.catalog(url, request))
      const search = (url.searchParams.get('search') || '').toLowerCase()
      const pageNumber = Number(url.searchParams.get('page') || 1)
      const pageSize = Number(url.searchParams.get('page_size') || 20)
      const matching = items.filter((item) => item.skinKey.toLowerCase().includes(search))
      const catalog: MarketCatalog = {
        provider: capabilities.provider,
        currency: capabilities.defaultCurrency,
        status: 'fresh',
        page: pageNumber,
        pageSize,
        total: matching.length,
        lastSyncAt: capabilities.lastSyncAt,
        items: matching.slice((pageNumber - 1) * pageSize, pageNumber * pageSize),
      }
      return send(route, catalog)
    }
    if (path === '/v1/market/prices/batch') {
      const keys = (body as { keys?: string[] } | null)?.keys ?? []
      if (options.batch) return send(route, await options.batch(keys))
      return send(route, {
        provider: capabilities.provider,
        currency: capabilities.defaultCurrency,
        status: 'fresh',
        lastSyncAt: capabilities.lastSyncAt,
        items: Object.fromEntries(keys.flatMap((key) => {
          const point = items.find((item) => item.skinKey === key)
          return point ? [[key, point]] : []
        })),
      })
    }
    const prefix = '/v1/market/items/'
    if (path.startsWith(prefix)) {
      const isSales = path.endsWith('/sales')
      const encoded = path.slice(prefix.length, isSales ? -'/sales'.length : undefined)
      const key = decodeURIComponent(encoded)
      const point = items.find((item) => item.skinKey === key)
      if (isSales) {
        if (options.sales) return send(route, await options.sales(key))
        return point ? send(route, salesFor(point)) : send(route, error(404, 'invalid_skin_key'))
      }
      if (options.item) return send(route, await options.item(key))
      return point ? send(route, point) : send(route, error(404, 'invalid_skin_key'))
    }
    return route.fallback()
  })
  return { calls, capabilities, items }
}
