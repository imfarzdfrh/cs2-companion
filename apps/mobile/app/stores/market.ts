import { defineStore } from 'pinia'
import { ApiError } from '../../../../packages/api-client'
import type {
  MarketBatchResponse,
  MarketCapabilities,
  MarketCatalog,
  MarketPricePoint,
  MarketPriceStatus,
  MarketSalesHistory,
} from '../../../../packages/types'
import {
  MARKET_MAX_CLIENT_PAGE,
  MARKET_MAX_SEARCH_LENGTH,
  applyFilters,
  defaultMarketFilters,
  defaultMarketQuery,
  errorCopy,
  isMarketPriceStatus,
  marketStateCopy,
  marketStateKind,
  skinKeyParts,
  sortItems,
  type MarketErrorCopy,
  type MarketFilters,
  type MarketQuery,
  type MarketSort,
} from '../utils/market'

const MAX_BATCH_KEYS = 100

function isAbort(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (typeof error === 'object' && error !== null && (error as { name?: unknown }).name === 'AbortError')
  )
}

function asMarketError(error: unknown): MarketErrorCopy {
  if (error instanceof ApiError) {
    return errorCopy(error.code || (error.status === 0 ? 'network' : 'unknown'), error.retryAfter)
  }
  return errorCopy('network')
}

function validCapabilities(value: unknown): value is MarketCapabilities {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<MarketCapabilities>
  return (
    (candidate.state === 'disabled' ||
      candidate.state === 'unauthorized' ||
      candidate.state === 'misconfigured' ||
      candidate.state === 'active') &&
    typeof candidate.enabled === 'boolean'
  )
}

function validPoint(value: unknown): value is MarketPricePoint {
  if (!value || typeof value !== 'object') return false
  const point = value as Partial<MarketPricePoint>
  return (
    typeof point.skinKey === 'string' &&
    point.skinKey.length > 0 &&
    typeof point.marketHashName === 'string' &&
    typeof point.currency === 'string' &&
    isMarketPriceStatus(point.status)
  )
}

function validCatalog(value: unknown, page: number, pageSize: number, currency: string): value is MarketCatalog {
  if (!value || typeof value !== 'object') return false
  const catalog = value as Partial<MarketCatalog>
  return (
    catalog.page === page &&
    catalog.pageSize === pageSize &&
    catalog.currency === currency &&
    Number.isSafeInteger(catalog.total) &&
    (catalog.total ?? -1) >= 0 &&
    Array.isArray(catalog.items) &&
    catalog.items.every(validPoint) &&
    isMarketPriceStatus(catalog.status)
  )
}

function capabilitySignature(value: MarketCapabilities | null): string {
  if (!value) return ''
  return JSON.stringify([
    value.state,
    value.enabled,
    value.defaultCurrency,
    value.supportedCurrencies,
    value.decoderAvailable,
    value.limiterMode,
    value.storageMode,
  ])
}

/**
 * In-memory Market session state. Provider data is never written to browser
 * storage. Every request carries both an AbortController and a generation;
 * the generation check is the final guard against a late response after a
 * search, capability change, logout or account switch.
 */
export const useMarket = defineStore('market', () => {
  const session = useCompanion()

  const capabilities = shallowRef<MarketCapabilities | null>(null)
  const capabilitiesLoading = ref(false)
  const capabilitiesError = shallowRef<MarketErrorCopy | null>(null)
  const query = reactive<MarketQuery>(defaultMarketQuery())
  const pages = ref(new Map<number, MarketPricePoint[]>())
  const total = ref(0)
  const catalogStatus = shallowRef<MarketPriceStatus>('fresh')
  const lastSyncAt = shallowRef<string | null>(null)
  const loading = ref(false)
  const loadingMore = ref(false)
  const batchLoading = ref(false)
  const failure = shallowRef<MarketErrorCopy | null>(null)
  const retryAt = ref(0)
  const requestEnabled = ref(true)

  const selectedKey = ref('')
  const selectedPoint = shallowRef<MarketPricePoint | null>(null)
  const detail = shallowRef<MarketPricePoint | null>(null)
  const sales = shallowRef<MarketSalesHistory | null>(null)
  const detailsLoading = ref(false)
  const salesLoading = ref(false)
  const detailsError = shallowRef<MarketErrorCopy | null>(null)
  const salesError = shallowRef<MarketErrorCopy | null>(null)

  let generation = 0
  let capabilitiesGeneration = 0
  let detailsGeneration = 0
  let batchGeneration = 0
  let capabilitiesTask: Promise<void> | null = null
  let catalogController: AbortController | null = null
  let capabilitiesController: AbortController | null = null
  let detailsController: AbortController | null = null
  let batchController: AbortController | null = null
  let retryTimer: ReturnType<typeof setTimeout> | undefined
  let observedSteamId: string | null = null

  const currency = computed(() => {
    const values = capabilities.value?.supportedCurrencies
    return Array.isArray(values) && values.length === 1 ? values[0]! : null
  })

  const canRequestPrices = computed(() => {
    if (!requestEnabled.value) return false
    if (session.authStatus !== 'authenticated' || !session.profile) return false
    if (Date.now() < retryAt.value) return false
    return marketStateKind(capabilities.value) === 'ready' && !!currency.value
  })

  const capabilityCopy = computed(() => marketStateCopy(capabilities.value))
  const loadedItems = computed(() => {
    const unique = new Map<string, MarketPricePoint>()
    for (const [, items] of [...pages.value.entries()].sort(([left], [right]) => left - right)) {
      for (const point of items) if (!unique.has(point.skinKey)) unique.set(point.skinKey, point)
    }
    return [...unique.values()]
  })
  const filteredItems = computed(() => {
    const filters: MarketFilters = { ...query.filters, search: query.search }
    return sortItems(applyFilters(loadedItems.value, filters), query.sort)
  })
  const hasMore = computed(
    () =>
      canRequestPrices.value &&
      query.page < MARKET_MAX_CLIENT_PAGE &&
      loadedItems.value.length < total.value
  )
  const availableVariants = computed(() => {
    const key = detail.value?.skinKey || selectedKey.value
    if (!key) return []
    const base = skinKeyParts(key).name
    const variants = loadedItems.value.filter((point) => {
      const parts = skinKeyParts(point.skinKey)
      return parts.name === base && !!parts.variant
    })
    // Include a deep-linked/detail variant even if it was not in the catalog
    // page, but never invent a sibling phase that was not returned.
    if (detail.value?.variant && !variants.some((point) => point.skinKey === detail.value?.skinKey)) {
      variants.push(detail.value)
    }
    return variants
  })

  function clearRetry() {
    clearTimeout(retryTimer)
    retryTimer = undefined
    retryAt.value = 0
  }

  function setRetryAfter(seconds: number | null) {
    clearTimeout(retryTimer)
    if (!seconds || seconds <= 0) {
      retryAt.value = 0
      return
    }
    retryAt.value = Date.now() + seconds * 1000
    retryTimer = setTimeout(() => {
      retryAt.value = 0
      retryTimer = undefined
    }, seconds * 1000)
  }

  function abortRequest(controller: AbortController | null) {
    controller?.abort()
  }

  /** Abort in-flight work without discarding the last good in-memory view. */
  function cancelRequests() {
    requestEnabled.value = false
    generation += 1
    capabilitiesGeneration += 1
    detailsGeneration += 1
    batchGeneration += 1
    abortRequest(catalogController)
    abortRequest(capabilitiesController)
    abortRequest(detailsController)
    abortRequest(batchController)
    catalogController = null
    capabilitiesController = null
    capabilitiesTask = null
    capabilitiesLoading.value = false
    detailsController = null
    batchController = null
    loading.value = false
    loadingMore.value = false
    batchLoading.value = false
    detailsLoading.value = false
    salesLoading.value = false
  }

  function clearDetails() {
    detailsGeneration += 1
    abortRequest(detailsController)
    detailsController = null
    selectedKey.value = ''
    selectedPoint.value = null
    detail.value = null
    sales.value = null
    detailsLoading.value = false
    salesLoading.value = false
    detailsError.value = null
    salesError.value = null
  }

  function clearMarketData(clearError = true) {
    generation += 1
    batchGeneration += 1
    abortRequest(catalogController)
    abortRequest(batchController)
    catalogController = null
    batchController = null
    pages.value = new Map()
    total.value = 0
    catalogStatus.value = 'fresh'
    lastSyncAt.value = null
    loading.value = false
    loadingMore.value = false
    batchLoading.value = false
    if (clearError) failure.value = null
    clearDetails()
  }

  /** Drop every provider value and every pending response on identity change. */
  function reset() {
    capabilitiesGeneration += 1
    abortRequest(capabilitiesController)
    capabilitiesController = null
    capabilitiesTask = null
    capabilities.value = null
    capabilitiesLoading.value = false
    capabilitiesError.value = null
    clearRetry()
    clearMarketData()
    clearDetails()
    Object.assign(query, defaultMarketQuery())
  }

  watch(
    () => session.profile?.steamId ?? null,
    (steamId) => {
      if (steamId === observedSteamId) return
      observedSteamId = steamId
      reset()
    },
    { flush: 'sync' }
  )
  watch(
    () => session.authStatus,
    (status) => {
      if (status !== 'authenticated') reset()
    },
    { flush: 'sync' }
  )

  function currentSession(steamId: string): boolean {
    return session.authStatus === 'authenticated' && session.profile?.steamId === steamId
  }

  function currentCatalogRequest(
    own: number,
    steamId: string,
    signature: string
  ): boolean {
    return (
      own === generation &&
      currentSession(steamId) &&
      signature === catalogSignature() &&
      canRequestPrices.value
    )
  }

  function catalogSignature(): string {
    return JSON.stringify([query.search, query.pageSize, currency.value])
  }

  async function loadCapabilities(force = false): Promise<void> {
    if (!requestEnabled.value) return
    if (!force && capabilities.value && !capabilitiesLoading.value) return
    if (capabilitiesTask && !force) return capabilitiesTask
    const own = ++capabilitiesGeneration
    abortRequest(capabilitiesController)
    const controller = new AbortController()
    capabilitiesController = controller
    capabilitiesLoading.value = true
    capabilitiesError.value = null

    const task = (async () => {
      try {
        const result = await session.marketApi<MarketCapabilities>(
          '/v1/market/capabilities',
          'GET',
          undefined,
          controller.signal
        )
        if (own !== capabilitiesGeneration) return
        if (!validCapabilities(result)) {
          throw new ApiError(502, 'Invalid market capabilities response', 'invalid_request')
        }
        const previousSignature = capabilitySignature(capabilities.value)
        capabilities.value = result
        capabilitiesError.value = null
        if (previousSignature !== capabilitySignature(result)) {
          clearRetry()
          clearMarketData()
        }
      } catch (error) {
        if (own !== capabilitiesGeneration || isAbort(error)) return
        // Capabilities are the gate. If they cannot be refreshed, discard the
        // old gate and all provider values rather than requesting with stale
        // authorization information.
        capabilities.value = null
        capabilitiesError.value = asMarketError(error)
        clearRetry()
        clearMarketData()
      } finally {
        if (own === capabilitiesGeneration) {
          capabilitiesLoading.value = false
          capabilitiesController = null
        }
      }
    })()
    capabilitiesTask = task
    try {
      await task
    } finally {
      if (capabilitiesTask === task) capabilitiesTask = null
    }
  }

  async function open(): Promise<void> {
    requestEnabled.value = true
    await loadCapabilities()
    if (canRequestPrices.value && pages.value.size === 0 && !loading.value) {
      await loadCatalog(1)
    }
  }

  function setSearch(value: string): void {
    query.search = value
    query.filters.search = value
    query.page = 1
    if (value.length > MARKET_MAX_SEARCH_LENGTH) {
      clearMarketData()
      failure.value = errorCopy('invalid_request')
      return
    }
    // A new query must never bypass a provider/API cooldown. Keep the last
    // good view and its error visible until the explicit retry is allowed.
    if (Date.now() < retryAt.value) return
    clearMarketData()
    clearRetry()
    if (canRequestPrices.value) void loadCatalog(1, { replace: true })
  }

  function setFilters(filters: MarketFilters): void {
    query.filters = { ...filters, search: query.search }
    // Filters and sorting are deliberately local to the loaded pages. They
    // do not trigger a catalog request or claim global catalog ordering.
  }

  function setSort(sort: MarketSort): void {
    query.sort = sort
  }

  function resetFilters(): void {
    query.filters = { ...defaultMarketFilters(), search: query.search }
  }

  function clearAll(): void {
    query.search = ''
    query.filters = defaultMarketFilters()
    query.page = 1
    if (Date.now() < retryAt.value) return
    clearMarketData()
    clearRetry()
    if (canRequestPrices.value) void loadCatalog(1, { replace: true })
  }

  async function loadCatalog(
    page: number,
    options: { replace?: boolean } = {}
  ): Promise<void> {
    if (!canRequestPrices.value || !currency.value) {
      clearMarketData()
      return
    }
    if (
      !Number.isInteger(page) ||
      page < 1 ||
      page > MARKET_MAX_CLIENT_PAGE ||
      !Number.isInteger(query.pageSize) ||
      query.pageSize < 1 ||
      query.pageSize > 100 ||
      query.search.length > MARKET_MAX_SEARCH_LENGTH
    ) {
      failure.value = errorCopy('invalid_request')
      return
    }
    const steamId = session.profile!.steamId
    const own = ++generation
    abortRequest(catalogController)
    const controller = new AbortController()
    catalogController = controller
    const signature = catalogSignature()
    const requestedCurrency = currency.value
    const requestedPageSize = query.pageSize
    if (page === 1) loading.value = true
    else loadingMore.value = true
    failure.value = null

    try {
      const params = new URLSearchParams({
        currency: requestedCurrency,
        page: String(page),
        page_size: String(requestedPageSize),
        search: query.search,
      })
      const result = await session.marketApi<MarketCatalog>(
        `/v1/market/catalog?${params.toString()}`,
        'GET',
        undefined,
        controller.signal
      )
      if (!currentCatalogRequest(own, steamId, signature)) return
      if (!validCatalog(result, page, requestedPageSize, requestedCurrency)) {
        throw new ApiError(502, 'Invalid market catalog response', 'invalid_request')
      }
      const nextPages = options.replace ? new Map<number, MarketPricePoint[]>() : new Map(pages.value)
      nextPages.set(page, result.items)
      // The client intentionally exposes at most five pages. This bounds both
      // memory and provider budget; the server total remains visible to the UI.
      while (nextPages.size > MARKET_MAX_CLIENT_PAGE) {
        const oldest = Math.min(...nextPages.keys())
        nextPages.delete(oldest)
      }
      pages.value = nextPages
      total.value = result.total
      catalogStatus.value = result.status
      lastSyncAt.value = result.lastSyncAt
      query.page = options.replace ? 1 : page
      failure.value = null
      clearRetry()
    } catch (error) {
      if (!currentCatalogRequest(own, steamId, signature) || isAbort(error)) return
      failure.value = asMarketError(error)
      if (error instanceof ApiError) setRetryAfter(error.retryAfter)
    } finally {
      if (own === generation) {
        loading.value = false
        loadingMore.value = false
        if (catalogController === controller) catalogController = null
      }
    }
  }

  async function loadMore(): Promise<void> {
    if (!hasMore.value || loading.value || loadingMore.value) return
    await loadCatalog(query.page + 1)
  }

  async function refreshVisiblePrices(): Promise<void> {
    if (!canRequestPrices.value || !currency.value || !loadedItems.value.length) return
    const steamId = session.profile!.steamId
    const keys = loadedItems.value.slice(0, MAX_BATCH_KEYS).map((point) => point.skinKey)
    if (!keys.length) return
    const own = ++batchGeneration
    abortRequest(batchController)
    const controller = new AbortController()
    batchController = controller
    batchLoading.value = true
    failure.value = null
    const signature = catalogSignature()
    try {
      const result = await session.marketApi<MarketBatchResponse>(
        '/v1/market/prices/batch',
        'POST',
        { keys, currency: currency.value },
        controller.signal
      )
      if (
        own !== batchGeneration ||
        !currentSession(steamId) ||
        signature !== catalogSignature() ||
        !canRequestPrices.value ||
        !result ||
        typeof result.items !== 'object' ||
        result.items === null
      ) {
        return
      }
      const nextPages = new Map(pages.value)
      for (const [page, items] of nextPages) {
        nextPages.set(
          page,
          items.map((point) => {
            const updated = result.items[point.skinKey]
            return validPoint(updated) && updated.skinKey === point.skinKey ? updated : point
          })
        )
      }
      pages.value = nextPages
      failure.value = null
      clearRetry()
    } catch (error) {
      if (own !== batchGeneration || !currentSession(steamId) || isAbort(error)) return
      failure.value = asMarketError(error)
      if (error instanceof ApiError) setRetryAfter(error.retryAfter)
    } finally {
      if (own === batchGeneration) {
        batchLoading.value = false
        if (batchController === controller) batchController = null
      }
    }
  }

  async function refresh(): Promise<void> {
    if (Date.now() < retryAt.value) return
    await loadCapabilities(true)
    if (!canRequestPrices.value) return
    await loadCatalog(1, { replace: true })
    // A manual refresh may reconcile one bounded visible page with the batch
    // endpoint. Initial browsing never pays for this extra request.
    if (canRequestPrices.value && !failure.value) await refreshVisiblePrices()
  }

  function beginDetails(key: string, point: MarketPricePoint | null): void {
    if (!canRequestPrices.value || !currency.value) return
    clearDetails()
    const own = ++detailsGeneration
    const steamId = session.profile!.steamId
    selectedKey.value = key
    selectedPoint.value = point
    detail.value = point
    const controller = new AbortController()
    detailsController = controller
    const requestedCurrency = currency.value
    const encodedKey = encodeURIComponent(key)
    const params = new URLSearchParams({ currency: requestedCurrency })
    detailsLoading.value = true
    salesLoading.value = true
    detailsError.value = null
    salesError.value = null

    const itemTask = (async () => {
      try {
        const result = await session.marketApi<MarketPricePoint>(
          `/v1/market/items/${encodedKey}?${params.toString()}`,
          'GET',
          undefined,
          controller.signal
        )
        if (
          own !== detailsGeneration ||
          !currentSession(steamId) ||
          selectedKey.value !== key ||
          !validPoint(result) ||
          result.skinKey !== key ||
          result.currency !== requestedCurrency
        ) {
          return
        }
        detail.value = result
        selectedPoint.value = result
      } catch (error) {
        if (own !== detailsGeneration || !currentSession(steamId) || isAbort(error)) return
        detailsError.value = asMarketError(error)
        if (error instanceof ApiError) setRetryAfter(error.retryAfter)
      } finally {
        if (own === detailsGeneration) detailsLoading.value = false
      }
    })()

    const salesTask = (async () => {
      try {
        const result = await session.marketApi<MarketSalesHistory>(
          `/v1/market/items/${encodedKey}/sales?${params.toString()}`,
          'GET',
          undefined,
          controller.signal
        )
        if (
          own !== detailsGeneration ||
          !currentSession(steamId) ||
          selectedKey.value !== key ||
          !result ||
          result.skinKey !== key ||
          result.currency !== requestedCurrency ||
          result.isAggregatedOnly !== true
        ) {
          return
        }
        sales.value = result
      } catch (error) {
        if (own !== detailsGeneration || !currentSession(steamId) || isAbort(error)) return
        salesError.value = asMarketError(error)
        if (error instanceof ApiError) setRetryAfter(error.retryAfter)
      } finally {
        if (own === detailsGeneration) salesLoading.value = false
      }
    })()

    void Promise.all([itemTask, salesTask])
  }

  function openDetails(point: MarketPricePoint): void {
    beginDetails(point.skinKey, point)
  }

  /** Deep links use the same gates and never manufacture a placeholder point. */
  function openDeepLink(key: string): void {
    if (!key || key.length > 282) {
      clearDetails()
      selectedKey.value = key
      detailsError.value = errorCopy('invalid_skin_key')
      return
    }
    const existing = loadedItems.value.find((point) => point.skinKey === key) ?? null
    beginDetails(key, existing)
  }

  function closeDetails(): void {
    clearDetails()
  }

  return {
    capabilities,
    capabilitiesLoading,
    capabilitiesError,
    capabilityCopy,
    canRequestPrices,
    currency,
    query,
    pages,
    total,
    catalogStatus,
    lastSyncAt,
    loading,
    loadingMore,
    batchLoading,
    failure,
    retryAt,
    loadedItems,
    filteredItems,
    hasMore,
    selectedKey,
    selectedPoint,
    detail,
    sales,
    detailsLoading,
    salesLoading,
    detailsError,
    salesError,
    availableVariants,
    open,
    refresh,
    loadCapabilities,
    loadCatalog,
    loadMore,
    refreshVisiblePrices,
    setSearch,
    setFilters,
    setSort,
    resetFilters,
    clearAll,
    openDetails,
    openDeepLink,
    closeDetails,
    cancelRequests,
  }
})
