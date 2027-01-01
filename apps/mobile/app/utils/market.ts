import type {
  MarketCapabilities,
  MarketPricePoint,
  MarketPriceStatus,
} from '../../../../packages/types'

export const MARKET_SEARCH_DEBOUNCE_MS = 250
export const MARKET_PAGE_SIZE = 20
export const MARKET_MAX_CLIENT_PAGE = 5
export const MARKET_MAX_SEARCH_LENGTH = 120

export type MarketSort =
  | 'default'
  | 'price-asc'
  | 'price-desc'
  | 'name-asc'
  | 'name-desc'
  | 'quantity-asc'
  | 'quantity-desc'

export interface MarketFilters {
  /** A local safety net for the loaded page; the server also receives search. */
  search: string
  /** Only values explicitly supplied as MarketPricePoint.weapon are offered. */
  weapon: string
  exterior: string
  statTrak: boolean
  souvenir: boolean
  /** Integer minor units. Null means that the bound is not set. */
  minPriceMinor: number | null
  maxPriceMinor: number | null
}

export interface MarketQuery {
  search: string
  page: number
  pageSize: number
  filters: MarketFilters
  sort: MarketSort
}

export function defaultMarketFilters(): MarketFilters {
  return {
    search: '',
    weapon: '',
    exterior: '',
    statTrak: false,
    souvenir: false,
    minPriceMinor: null,
    maxPriceMinor: null,
  }
}

export function defaultMarketQuery(): MarketQuery {
  return {
    search: '',
    page: 1,
    pageSize: MARKET_PAGE_SIZE,
    filters: defaultMarketFilters(),
    sort: 'default',
  }
}

export function normalizeMarketSearch(value: string): string {
  return value
    .toLowerCase()
    .replace(/[★™|()]/g, ' ')
    .replace(/::/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Split only the contract's explicit variant separator; never infer a phase. */
export function skinKeyParts(key: string): { name: string; variant: string | null } {
  const [name = '', variant] = key.split('::', 2)
  return { name: name.trim(), variant: variant?.trim() || null }
}

/** Presentation of a verified variant slug. Missing variants stay missing. */
export function phaseLabel(variant: string | null): string {
  if (!variant) return 'Variant not supplied'
  const phase = /^phase-(\d+)$/.exec(variant)
  if (phase) return `Phase ${Number(phase[1])}`
  return variant
    .split('-')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

export function wearLabel(exterior: string | null): string {
  return exterior || 'Exterior not supplied'
}

export function displaySkinName(point: MarketPricePoint): string {
  let name = point.marketHashName || point.skinKey
  // These prefixes are removed only when the server supplied the corresponding
  // boolean. The remaining name is never reconstructed or supplemented.
  if (point.isStatTrak) name = name.replace(/^StatTrak™\s*/, '')
  if (point.isSouvenir) name = name.replace(/^Souvenir\s+/, '')
  return name
}

export function variantFlags(point: MarketPricePoint): {
  statTrak: boolean
  souvenir: boolean
} {
  return { statTrak: point.isStatTrak === true, souvenir: point.isSouvenir === true }
}

/** The card's price is the actual listing minimum, never a synthesized value. */
export function marketPriceMinor(point: MarketPricePoint): number | null {
  return point.listingMinMinor
}

export function formatMinorUnits(
  minor: number | null,
  currency: string,
  locale = 'en'
): string {
  if (minor === null || !Number.isSafeInteger(minor) || !/^[A-Za-z]{3}$/.test(currency)) {
    return '—'
  }
  try {
    return new Intl.NumberFormat(locale, {
      style: 'currency',
      currency: currency.toUpperCase(),
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(minor / 100)
  } catch {
    // An invalid locale/currency must not turn missing or malformed money into
    // a plausible-looking zero or a provider string.
    return '—'
  }
}

export function formatQuantity(quantity: number | null, locale = 'en'): string {
  return quantity === null || !Number.isSafeInteger(quantity)
    ? '—'
    : new Intl.NumberFormat(locale).format(quantity)
}

export function formatMarketTimestamp(value: string | null, locale = 'en'): string {
  if (!value) return 'Not supplied'
  const time = Date.parse(value)
  if (!Number.isFinite(time)) return 'Not supplied'
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(time)
  } catch {
    return 'Not supplied'
  }
}

export function formatMarketAge(value: string | null, now = Date.now()): string {
  if (!value) return 'time not supplied'
  const from = Date.parse(value)
  if (!Number.isFinite(from)) return 'time not supplied'
  const minutes = Math.floor(Math.max(0, now - from) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  return `${Math.floor(hours / 24)} d ago`
}

export function formatMarketWait(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return ''
  return seconds < 100 ? `${Math.ceil(seconds)} s` : `${Math.round(seconds / 60)} min`
}

export type MarketStateKind =
  | 'loading'
  | 'ready'
  | 'disabled'
  | 'unauthorized'
  | 'misconfigured'
  | 'decoder_missing'
  | 'limiter_unavailable'

export interface MarketStateCopy {
  kind: MarketStateKind
  tone: 'neutral' | 'warning' | 'error' | 'success'
  title: string
  body: string
  action: string
}

/**
 * Fail closed before any price/sales request. In particular, an active state
 * with a process-local limiter or missing decoder is not a usable market.
 */
export function marketStateKind(capabilities: MarketCapabilities | null): MarketStateKind {
  if (!capabilities) return 'loading'
  if (capabilities.state === 'disabled') return 'disabled'
  if (capabilities.state === 'unauthorized') return 'unauthorized'
  if (capabilities.state !== 'active') return 'misconfigured'
  if (capabilities.enabled !== true) return 'misconfigured'
  const currencies = Array.isArray(capabilities.supportedCurrencies)
    ? capabilities.supportedCurrencies
    : []
  if (
    currencies.length !== 1 ||
    typeof currencies[0] !== 'string' ||
    currencies[0] !== capabilities.defaultCurrency
  ) {
    return 'misconfigured'
  }
  if (capabilities.decoderAvailable !== true) return 'decoder_missing'
  if (capabilities.limiterMode !== 'persistent' || capabilities.storageMode !== 'memory') {
    return 'limiter_unavailable'
  }
  return 'ready'
}

export function marketStateCopy(capabilities: MarketCapabilities | null): MarketStateCopy {
  const kind = marketStateKind(capabilities)
  const note = capabilities?.note?.trim()
  const withNote = (body: string) => (note ? `${body} ${note}` : body)
  const copies: Record<MarketStateKind, Omit<MarketStateCopy, 'kind'>> = {
    loading: {
      tone: 'neutral',
      title: 'Checking market availability',
      body: 'We are checking whether this server can provide verified market data.',
      action: 'No price or sales request is sent while this check is running.',
    },
    ready: {
      tone: 'success',
      title: 'Market is ready',
      body: 'Verified listing data is available for the authenticated session.',
      action: 'Filters and sorting apply to loaded results only.',
    },
    disabled: {
      tone: 'neutral',
      title: 'Market prices are turned off',
      body: withNote(
        'The server owner has not authorized market data here. No catalog, price or sales request is sent.'
      ),
      action: 'Check back when the server owner enables an authorized provider.',
    },
    unauthorized: {
      tone: 'warning',
      title: 'Market access is not authorized',
      body: withNote(
        'This deployment has not granted permission to use its market provider. Your session and other app data are unaffected.'
      ),
      action: 'Contact the server owner about market authorization.',
    },
    misconfigured: {
      tone: 'warning',
      title: 'Market provider is not configured correctly',
      body: withNote(
        'The provider needs one enabled currency and a valid configuration. No market data request is sent.'
      ),
      action: 'The server owner needs to review the market configuration.',
    },
    decoder_missing: {
      tone: 'error',
      title: 'Market decoder is unavailable',
      body: withNote(
        'The server cannot decode provider responses safely. Prices and sales will not be requested or shown.'
      ),
      action: 'The server owner needs to install the required decoder.',
    },
    limiter_unavailable: {
      tone: 'error',
      title: 'Market rate limiting needs configuration',
      body: withNote(
        'An active provider must use the shared persistent limiter. The current configuration is fail-closed.'
      ),
      action: 'The server owner needs to restore the shared limiter.',
    },
  }
  return { kind, ...copies[kind] }
}

export interface MarketErrorCopy {
  code: string
  title: string
  body: string
  retryAfter: number | null
}

const ERROR_COPY: Readonly<Record<string, [string, string]>> = {
  provider_rate_limited: ['Provider is rate limited', 'Too many provider requests were made. Wait for the countdown before trying again.'],
  provider_pacing: ['Provider refresh is paced', 'The provider allows another refresh after a short wait. No automatic retry is made.'],
  api_rate_limited: ['Market requests are rate limited', 'This account has reached the server request limit. Wait for the countdown before trying again.'],
  limiter_unavailable: ['Rate limiting is unavailable', 'The server cannot verify its shared request budget, so the request was not sent.'],
  provider_timeout: ['Provider is taking too long', 'The market provider did not answer in time. Try again later.'],
  provider_unavailable: ['Market provider is unavailable', 'The provider could not supply a response. Your last loaded results remain visible when available.'],
  provider_disabled: ['Market prices are turned off', 'The server has not authorized this provider. No market data can be loaded.'],
  provider_unauthorized: ['Market access is not authorized', 'The server revoked or withheld market authorization. No market data can be loaded.'],
  provider_misconfigured: ['Market provider is misconfigured', 'The server owner needs to correct the provider configuration.'],
  provider_decoder_unavailable: ['Market decoder is unavailable', 'The server cannot safely decode provider data.'],
  unsupported_currency: ['Currency is not supported', 'Choose a deployment with one supported market currency.'],
  invalid_skin_key: ['Skin identifier is invalid', 'This item identifier is not supported by the market contract.'],
  payload_too_large: ['Market response is too large', 'The server refused an oversized market payload. Try a narrower search.'],
  invalid_request: ['Market request was rejected', 'Check the search, page or filter values and try again.'],
  network: ['Can’t reach the server', 'Check your connection and try again. No fallback market data is invented.'],
  unknown: ['Couldn’t load market data', 'The server returned an unexpected response. Try again.'],
}

export function errorCopy(code: string, retryAfter: number | null = null): MarketErrorCopy {
  const known = Object.hasOwn(ERROR_COPY, code) ? code : 'unknown'
  const [title, body] = ERROR_COPY[known]!
  return {
    code: known,
    title,
    body,
    retryAfter: typeof retryAfter === 'number' && Number.isFinite(retryAfter) && retryAfter > 0
      ? retryAfter
      : null,
  }
}

export function marketActiveFilterCount(filters: MarketFilters): number {
  return [
    filters.weapon,
    filters.exterior,
    filters.statTrak,
    filters.souvenir,
    filters.minPriceMinor,
    filters.maxPriceMinor,
  ].filter((value) => value !== '' && value !== false && value !== null).length
}

/** Pure, non-mutating filtering over the pages currently held in memory. */
export function applyFilters(
  items: readonly MarketPricePoint[],
  filters: MarketFilters
): MarketPricePoint[] {
  const words = normalizeMarketSearch(filters.search).split(' ').filter(Boolean)
  return items.filter((item) => {
    const searchable = normalizeMarketSearch(
      [item.skinKey, item.marketHashName, item.weapon, item.exterior, item.variant].filter(Boolean).join(' ')
    )
    if (!words.every((word) => searchable.includes(word))) return false
    if (filters.weapon && item.weapon !== filters.weapon) return false
    if (filters.exterior && item.exterior !== filters.exterior) return false
    if (filters.statTrak && item.isStatTrak !== true) return false
    if (filters.souvenir && item.isSouvenir !== true) return false
    const price = marketPriceMinor(item)
    if (filters.minPriceMinor !== null || filters.maxPriceMinor !== null) {
      // Missing prices never become zero and never satisfy a numeric range.
      if (price === null) return false
      if (filters.minPriceMinor !== null && price < filters.minPriceMinor) return false
      if (filters.maxPriceMinor !== null && price > filters.maxPriceMinor) return false
    }
    return true
  })
}

const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })

function compareNames(a: MarketPricePoint, b: MarketPricePoint): number {
  return collator.compare(displaySkinName(a), displaySkinName(b)) || collator.compare(a.skinKey, b.skinKey)
}

/** Stable local sorting. Null prices/quantities always sort after known values. */
export function sortItems(items: readonly MarketPricePoint[], sort: MarketSort): MarketPricePoint[] {
  if (sort === 'default') return [...items]
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => {
      let result = 0
      if (sort === 'name-asc' || sort === 'name-desc') {
        result = compareNames(a.item, b.item)
        if (sort === 'name-desc') result = -result
      } else if (sort === 'price-asc' || sort === 'price-desc') {
        const left = marketPriceMinor(a.item)
        const right = marketPriceMinor(b.item)
        if (left === null && right !== null) return 1
        if (left !== null && right === null) return -1
        if (left !== null && right !== null && left !== right) {
          result = sort === 'price-asc' ? left - right : right - left
        } else result = compareNames(a.item, b.item)
      } else {
        const left = a.item.quantity
        const right = b.item.quantity
        if (left === null && right !== null) return 1
        if (left !== null && right === null) return -1
        if (left !== null && right !== null && left !== right) {
          result = sort === 'quantity-asc' ? left - right : right - left
        } else result = compareNames(a.item, b.item)
      }
      return result || a.index - b.index
    })
    .map(({ item }) => item)
}

export function marketFilterOptions(items: readonly MarketPricePoint[]): {
  weapons: string[]
  exteriors: string[]
} {
  const weapons = new Set<string>()
  const exteriors = new Set<string>()
  for (const item of items) {
    // Deliberately no rarity/category inference: only contract fields count.
    if (item.weapon) weapons.add(item.weapon)
    if (item.exterior) exteriors.add(item.exterior)
  }
  return {
    weapons: [...weapons].sort(collator.compare),
    exteriors: [...exteriors].sort(collator.compare),
  }
}

/** Parse a whole minor-unit input without accepting decimals or floats. */
export function parseMinorInput(value: string): number | null {
  if (!value.trim()) return null
  if (!/^\d+$/.test(value.trim())) return Number.NaN
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) ? parsed : Number.NaN
}

/**
 * Defense-in-depth for links returned by a provider. The backend has already
 * validated these; the client checks the same explicit HTTPS host allowlist.
 */
export function safeMarketUrl(
  value: string | null,
  kind?: 'item' | 'market'
): string | null {
  if (!value || value.length > 512) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password) return null
    if (url.hostname.toLowerCase() === 'steamcommunity.com') {
      return kind !== 'item' && !url.port && !url.search && !url.hash &&
        /^\/market\/listings\/730\/[^/]+$/.test(url.pathname) ? url.href : null
    }
    if (!['skinport.com', 'www.skinport.com'].includes(url.hostname.toLowerCase())) return null
    if (kind === 'item' && !url.pathname.startsWith('/item/')) return null
    if (kind === 'market' && !url.pathname.startsWith('/market/')) return null
    return url.href
  } catch {
    return null
  }
}

/**
 * Future authorized artwork hook. No host is allowed by default. The current
 * MarketPricePoint contract supplies no imageUrl, so production callers pass
 * neither src nor authorized=true. Relative, explicitly self-hosted assets and
 * an owner-configured HTTPS allowlist are the only possible future sources.
 */
export function safeAuthorizedImageUrl(
  value: string | null,
  allowedHosts: readonly string[] = []
): string | null {
  if (!value) return null
  if (value.startsWith('/') && !value.startsWith('//')) return value
  if (value.length > 2048) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password) return null
    if (!allowedHosts.includes(url.hostname.toLowerCase())) return null
    if (url.hostname === 'cdn.cs2c.app' && (url.port || url.search || url.hash || !url.pathname.startsWith('/images/'))) return null
    return url.href
  } catch {
    return null
  }
}

export function isMarketPriceStatus(value: unknown): value is MarketPriceStatus {
  return value === 'fresh' || value === 'stale' || value === 'unavailable'
}
