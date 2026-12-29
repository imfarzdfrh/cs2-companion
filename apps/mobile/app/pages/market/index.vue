<script setup lang="ts">
import {
  ArrowUpDown,
  LayoutGrid,
  List,
  RefreshCw,
  SearchX,
  SlidersHorizontal,
} from 'lucide-vue-next'
import {
  MARKET_MAX_CLIENT_PAGE,
  formatMarketAge,
  formatMarketWait,
  formatMinorUnits,
  marketActiveFilterCount,
  marketFilterOptions,
  type MarketFilters,
  type MarketSort,
} from '../../utils/market'

const store = useMarket()
const session = useCompanion()
const route = useRoute()
const filtersOpen = ref(false)
const sortOpen = ref(false)
const view = ref<'grid' | 'list'>('grid')
const now = ref(Date.now())
let clock: ReturnType<typeof setInterval> | undefined
let initialized = false
let disposed = false

const searchModel = computed({
  get: () => store.query.search,
  set: (value: string) => store.setSearch(value),
})
const options = computed(() => marketFilterOptions(store.loadedItems))
const filterCount = computed(() => marketActiveFilterCount(store.query.filters))
const marketReady = computed(
  () =>
    store.capabilityCopy.kind === 'ready' &&
    session.authStatus === 'authenticated' &&
    !!session.profile
)
const retryRemaining = computed(() => {
  const seconds = Math.max(0, (store.retryAt - now.value) / 1000)
  return seconds > 0 ? formatMarketWait(seconds) : ''
})
const retryLabel = computed(() => (retryRemaining.value ? `Try again in ${retryRemaining.value}` : ''))
const refreshDisabled = computed(
  () =>
    !marketReady.value ||
    store.capabilitiesLoading ||
    store.loading ||
    store.loadingMore ||
    !!retryRemaining.value
)
const searchDisabled = computed(
  () => !marketReady.value || store.capabilitiesLoading || !!retryRemaining.value
)
const showGatePanel = computed(
  () => !!store.capabilitiesError || (!!store.capabilities && !marketReady.value)
)
const showInitialSkeleton = computed(
  () =>
    !store.capabilitiesError &&
    ((!store.capabilities && !store.capabilitiesLoading) ||
      store.capabilitiesLoading ||
      (marketReady.value && store.loading && store.loadedItems.length === 0))
)
const showCatalogError = computed(
  () => marketReady.value && !!store.failure && store.loadedItems.length === 0
)
const showEmptySearch = computed(
  () =>
    marketReady.value &&
    !store.loading &&
    !store.failure &&
    store.loadedItems.length === 0 &&
    !!store.query.search
)
const showEmptyCatalog = computed(
  () =>
    marketReady.value &&
    !store.loading &&
    !store.failure &&
    store.loadedItems.length === 0 &&
    !store.query.search &&
    store.total === 0
)
const showFilteredEmpty = computed(
  () =>
    marketReady.value &&
    store.loadedItems.length > 0 &&
    store.filteredItems.length === 0 &&
    !store.failure
)
const showGrid = computed(() => store.filteredItems.length > 0)
const resultCopy = computed(() => {
  const loaded = store.loadedItems.length
  const visible = store.filteredItems.length
  if (filterCount.value || store.query.search) {
    return `${visible.toLocaleString('en')} of ${loaded.toLocaleString('en')} loaded results match`
  }
  return `${loaded.toLocaleString('en')} loaded · ${store.total.toLocaleString('en')} in catalog`
})
const sortLabel = computed(() => {
  const labels: Record<MarketSort, string> = {
    default: 'Catalog order',
    'price-asc': 'Price ↑',
    'price-desc': 'Price ↓',
    'name-asc': 'Name A–Z',
    'name-desc': 'Name Z–A',
    'quantity-asc': 'Quantity ↑',
    'quantity-desc': 'Quantity ↓',
  }
  return labels[store.query.sort]
})
const filterChips = computed(() => {
  const filters = store.query.filters
  const chips: { id: string; label: string }[] = []
  if (filters.weapon) chips.push({ id: 'weapon', label: filters.weapon })
  if (filters.exterior) chips.push({ id: 'exterior', label: filters.exterior })
  if (filters.statTrak) chips.push({ id: 'statTrak', label: 'StatTrak™' })
  if (filters.souvenir) chips.push({ id: 'souvenir', label: 'Souvenir' })
  if (filters.minPriceMinor !== null) {
    chips.push({ id: 'minPrice', label: `From ${formatMinorUnits(filters.minPriceMinor, store.currency ?? '')}` })
  }
  if (filters.maxPriceMinor !== null) {
    chips.push({ id: 'maxPrice', label: `Until ${formatMinorUnits(filters.maxPriceMinor, store.currency ?? '')}` })
  }
  return chips
})
const paginationCopy = computed(() => {
  if (store.query.page >= MARKET_MAX_CLIENT_PAGE && store.loadedItems.length < store.total) {
    return `Showing the first ${MARKET_MAX_CLIENT_PAGE} pages. Refine your search to narrow the catalog.`
  }
  if (store.loadedItems.length >= store.total && store.total > 0) {
    return `All ${store.total.toLocaleString('en')} catalog results are loaded.`
  }
  return 'Load more explicitly; there is no infinite-scroll request loop.'
})

function removeFilter(id: string) {
  const filters = { ...store.query.filters }
  if (id === 'weapon') filters.weapon = ''
  if (id === 'exterior') filters.exterior = ''
  if (id === 'statTrak') filters.statTrak = false
  if (id === 'souvenir') filters.souvenir = false
  if (id === 'minPrice') filters.minPriceMinor = null
  if (id === 'maxPrice') filters.maxPriceMinor = null
  store.setFilters(filters)
}
function chooseWeapon(weapon: string) {
  store.setFilters({ ...store.query.filters, weapon: weapon === 'all' ? '' : weapon })
}
function applyFilters(filters: MarketFilters) {
  store.setFilters(filters)
}
function applySort(sort: MarketSort) {
  store.setSort(sort)
}
function retryCatalog() {
  if (store.loadedItems.length > 0 && store.loadedItems.length < store.total) void store.loadMore()
  else void store.loadCatalog(1, { replace: true })
}
function retryDetails() {
  const point = store.detail ?? store.selectedPoint
  if (point) store.openDetails(point)
  else if (store.selectedKey) store.openDeepLink(store.selectedKey)
}
async function openRouteDetails() {
  const skin = route.query.skin
  if (disposed || typeof skin !== 'string' || !skin) return
  if (!store.capabilities || store.capabilitiesLoading) await store.open()
  if (!disposed && store.canRequestPrices) store.openDeepLink(skin)
}
function onVisibilityChange() {
  if (document.visibilityState !== 'visible' || disposed) return
  void store.loadCapabilities(true).then(() => {
    if (!disposed && store.canRequestPrices && store.loadedItems.length === 0) {
      void store.loadCatalog(1)
    }
  })
}

onMounted(() => {
  disposed = false
  if (!initialized) {
    initialized = true
    void store.open().then(openRouteDetails)
  }
  clock = setInterval(() => (now.value = Date.now()), 1000)
  document.addEventListener('visibilitychange', onVisibilityChange)
})
watch(
  () => route.query.skin,
  (skin, previous) => {
    if (skin !== previous && typeof skin === 'string' && skin) void openRouteDetails()
  }
)
watch(
  () => session.profile?.steamId,
  (steamId, previous) => {
    if (steamId && steamId !== previous && !disposed) void store.open().then(openRouteDetails)
  }
)
onUnmounted(() => {
  disposed = true
  clearInterval(clock)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  store.closeDetails()
  store.cancelRequests()
})
</script>

<template>
  <section class="page market-page" :aria-busy="store.loading || store.detailsLoading">
    <header class="market-header">
      <div class="market-header-copy">
        <span class="eyebrow">PRICE INTELLIGENCE</span>
        <h1>Market</h1>
        <p>{{ store.capabilities?.provider === 'cs2cap' ? 'Steam Community Market · via CS2Cap' : 'Verified listings. No guesswork.' }}</p>
      </div>
      <span v-if="store.capabilities" class="market-provider-pill" :class="store.capabilityCopy.kind">
        {{ store.capabilityCopy.kind === 'ready' ? 'AUTHORIZED' : store.capabilityCopy.kind.toUpperCase().replace('_', ' ') }}
      </span>
      <button
        v-if="store.capabilities && marketReady"
        type="button"
        class="icon-button market-refresh"
        aria-label="Refresh market"
        :title="retryRemaining ? `Refresh available in ${retryRemaining}` : 'Refresh market'"
        :disabled="refreshDisabled"
        @click="store.refresh()"
      >
        <RefreshCw :size="20" :class="{ 'market-spin': store.loading || store.batchLoading }" aria-hidden="true" />
      </button>
    </header>

    <div v-if="store.capabilities" class="market-context">
      <span><b>{{ store.currency || '—' }}</b> currency</span>
      <span v-if="store.lastSyncAt">Synced {{ formatMarketAge(store.lastSyncAt, now) }}</span>
      <span v-else>Memory-only session data</span>
    </div>

    <MarketSearchBar v-model="searchModel" :disabled="searchDisabled" />

    <template v-if="marketReady">
      <div class="market-weapon-chips" role="group" aria-label="Verified weapon metadata">
        <button type="button" :aria-pressed="!store.query.filters.weapon" @click="chooseWeapon('all')">All</button>
        <button
          v-for="weapon in options.weapons"
          :key="weapon"
          type="button"
          :aria-pressed="store.query.filters.weapon === weapon"
          @click="chooseWeapon(weapon)"
        >
          {{ weapon }}
        </button>
      </div>
      <p v-if="!options.weapons.length" class="market-metadata-note">Weapon filters appear when the catalog supplies verified weapon metadata.</p>

      <div class="market-tools">
        <button
          type="button"
          class="market-tool-button"
          aria-haspopup="dialog"
          aria-controls="market-filters-sheet"
          :aria-expanded="filtersOpen"
          @click="filtersOpen = true"
        >
          <SlidersHorizontal :size="17" aria-hidden="true" /> Filters
          <span v-if="filterCount">{{ filterCount }}</span>
        </button>
        <button
          type="button"
          class="market-tool-button market-sort-button"
          aria-haspopup="dialog"
          aria-controls="market-sort-sheet"
          :aria-expanded="sortOpen"
          @click="sortOpen = true"
        >
          <ArrowUpDown :size="17" aria-hidden="true" /> {{ sortLabel }}
        </button>
        <span class="market-view" role="group" aria-label="Market layout">
          <button type="button" :aria-pressed="view === 'grid'" :aria-label="view === 'grid' ? 'Grid layout, active' : 'Grid layout'" @click="view = 'grid'">
            <LayoutGrid :size="18" aria-hidden="true" />
          </button>
          <button type="button" :aria-pressed="view === 'list'" :aria-label="view === 'list' ? 'List layout, active' : 'List layout'" @click="view = 'list'">
            <List :size="18" aria-hidden="true" />
          </button>
        </span>
      </div>

      <div v-if="filterChips.length" class="market-active-chips" role="group" aria-label="Active market filters">
        <button v-for="chip in filterChips" :key="chip.id" type="button" :aria-label="`Remove ${chip.label} filter`" @click="removeFilter(chip.id)">
          {{ chip.label }} <span aria-hidden="true">×</span>
        </button>
        <button type="button" class="market-clear-filters" @click="store.resetFilters()">Clear all</button>
      </div>

      <div class="market-results-bar">
        <p role="status" aria-live="polite">{{ resultCopy }}</p>
        <span>{{ store.catalogStatus === 'stale' ? 'Stale catalog' : 'Loaded pages' }}</span>
      </div>
      <p v-if="store.capabilities?.provider === 'cs2cap'" class="market-scope-note">
        Private preview — up to 300 Steam listings, refreshed at most every 4 hours. Search is limited to this preview; check the Steam listing for the current price.
      </p>
      <p v-else class="market-scope-note">Server search covers the catalog. Filters and sorting apply only to loaded results.</p>
    </template>

    <MarketStatePanel
      v-if="showGatePanel"
      :copy="store.capabilityCopy"
      :error="store.capabilitiesError"
      :busy="store.capabilitiesLoading"
      :retry-label="retryLabel"
      @retry="store.loadCapabilities(true)"
    />

    <div v-else-if="showInitialSkeleton" class="market-grid" role="status" aria-label="Loading market catalog">
      <span class="sr-only">Loading verified market results…</span>
      <div v-for="n in 4" :key="n" class="market-card market-skeleton" :class="view === 'list' ? 'is-list' : 'is-grid'" aria-hidden="true">
        <span class="market-card-stage"><span class="market-skeleton-image" /></span>
        <span class="market-card-copy"><i /><i /><i /><i /></span>
      </div>
    </div>

    <template v-else-if="marketReady">
      <p v-if="store.failure && store.loadedItems.length" class="market-inline-error" role="alert">
        <b>{{ store.failure.title }}.</b> {{ store.failure.body }}
        <button type="button" :disabled="!!retryLabel" @click="retryCatalog">{{ retryLabel || 'Retry' }}</button>
      </p>
      <p v-if="store.catalogStatus === 'stale' && store.lastSyncAt" class="market-stale-note">
        Catalog data is stale. Last sync {{ formatMarketAge(store.lastSyncAt, now) }}; values are labeled on each card.
      </p>

      <MarketStatePanel
        v-if="showCatalogError"
        :copy="store.capabilityCopy"
        :error="store.failure"
        :busy="store.loading || store.loadingMore"
        :retry-label="retryLabel"
        @retry="retryCatalog"
      />
      <section v-else-if="showEmptySearch" class="market-empty-state" role="status">
        <SearchX :size="28" aria-hidden="true" />
        <span class="eyebrow">NO CATALOG MATCH</span>
        <h2>No skins match “{{ store.query.search }}”</h2>
        <p>Try a shorter name or clear the server search. No sample items are substituted.</p>
        <button type="button" class="button secondary" @click="store.setSearch('')">Clear search</button>
      </section>
      <section v-else-if="showEmptyCatalog" class="market-empty-state" role="status">
        <SearchX :size="28" aria-hidden="true" />
        <span class="eyebrow">CATALOG EMPTY</span>
        <h2>No market items are available</h2>
        <p>The authorized provider returned an empty catalog. This is not a price of zero.</p>
      </section>
      <section v-else-if="showFilteredEmpty" class="market-empty-state" role="status">
        <SearchX :size="28" aria-hidden="true" />
        <span class="eyebrow">LOADED RESULTS</span>
        <h2>No loaded results match these filters</h2>
        <p>Filters are local to the pages currently loaded. Load more or clear them to broaden the view.</p>
        <button type="button" class="button secondary" @click="store.resetFilters()">Clear filters</button>
      </section>

      <TransitionGroup v-if="showGrid" name="market-cards" tag="ul" class="market-grid" :class="`is-${view}`">
        <li v-for="(point, index) in store.filteredItems" :key="point.skinKey" :style="{ '--i': Math.min(index, 9) }">
          <MarketSkinCard :point="point" :view="view" @open="store.openDetails(point)" />
        </li>
      </TransitionGroup>

      <button v-if="store.hasMore" type="button" class="button secondary market-load-more" :disabled="store.loadingMore || !!retryLabel" @click="store.loadMore()">
        <RefreshCw :size="17" :class="{ 'market-spin': store.loadingMore }" aria-hidden="true" />
        {{ store.loadingMore ? 'Loading next page…' : retryLabel || 'Load more' }}
      </button>
      <p v-if="store.loadedItems.length" class="market-pagination-note fine-print">{{ paginationCopy }}</p>
    </template>

    <footer class="market-footer-note fine-print">
      Read-only market data · {{ store.capabilities?.storageMode === 'memory' ? 'memory only' : 'no persistent provider storage' }} · no trading actions
    </footer>

    <MarketFilterSheet
      v-if="filtersOpen"
      :filters="store.query.filters"
      :weapons="options.weapons"
      :exteriors="options.exteriors"
      @apply="applyFilters"
      @close="filtersOpen = false"
    />
    <MarketSortSheet v-if="sortOpen" :sort="store.query.sort" @apply="applySort" @close="sortOpen = false" />
    <MarketSkinDetails
      v-if="store.selectedKey"
      :skin-key="store.selectedKey"
      :point="store.selectedPoint"
      :detail="store.detail"
      :sales="store.sales"
      :variants="store.availableVariants"
      :loading="store.detailsLoading"
      :sales-loading="store.salesLoading"
      :error="store.detailsError"
      :sales-error="store.salesError"
      :retry-label="retryLabel"
      @close="store.closeDetails()"
      @select="store.openDetails"
      @retry="retryDetails"
    />
  </section>
</template>

<style src="~/assets/market.css"></style>
