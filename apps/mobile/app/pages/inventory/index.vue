<script setup lang="ts">
import {
  ChevronDown,
  ChevronRight,
  LayoutGrid,
  List,
  Search,
  SlidersHorizontal,
} from 'lucide-vue-next'
import {
  SORTS,
  activeFilterCount,
  defaultFilters,
  describeCaveat,
  filterEntries,
  filterOptions,
  formatAgo,
  formatWait,
  groupChips,
  sortEntries,
  stackItems,
  type InventoryEntry,
} from '../../utils/inventory'

const PAGE = 60
// Collapsed chip row: the first chips plus an operable "+n" disclosure, so
// every category stays reachable without a clipped horizontal strip (U-1).
const CHIP_LIMIT = 7
const DEBOUNCE = 250

const store = useInventory()
const session = useCompanion()
const filters = ref(defaultFilters())
const filtersOpen = ref(false)
const chipsOpen = ref(false)
const view = ref<'grid' | 'list'>('grid')
const selected = shallowRef<InventoryEntry | null>(null)
const shown = ref(PAGE)
const now = ref(Date.now())
const sentinel = ref<HTMLElement | null>(null)
const searchTerm = ref('')

const entries = computed(() => stackItems(store.data?.items ?? []))
const chips = computed(() => groupChips(entries.value))
const hiddenChips = computed(() => Math.max(0, chips.value.length - CHIP_LIMIT))
const shownChips = computed(() =>
  chipsOpen.value || !hiddenChips.value ? chips.value : chips.value.slice(0, CHIP_LIMIT)
)
const options = computed(() => filterOptions(entries.value))
const results = computed(() =>
  sortEntries(filterEntries(entries.value, filters.value), filters.value.sort)
)
const resultCount = computed(() => results.value.reduce((sum, entry) => sum + entry.quantity, 0))
const visible = computed(() => results.value.slice(0, shown.value))
const filterCount = computed(() => activeFilterCount(filters.value))
const filtering = computed(
  () => !!filterCount.value || !!filters.value.query.trim() || filters.value.group !== 'all'
)

const summary = computed(() => store.data?.summary)
const caveat = computed(() => (store.data ? describeCaveat(store.data) : null))
const syncedAgo = computed(() =>
  store.data ? formatAgo(Date.parse(store.data.syncedAt), now.value) : ''
)
const wait = computed(() => {
  const seconds = (store.refreshAt - now.value) / 1000
  return seconds > 0 ? formatWait(seconds) : ''
})
const providerOff = computed(() => store.failure?.code === 'provider_disabled')
const status = computed(() => {
  if (store.loading) return { text: store.data ? 'Updating' : 'Loading', tone: '' }
  if (store.failure) return { text: store.data ? 'Not updated' : 'Unavailable', tone: 'warn' }
  if (store.data?.status === 'partial') return { text: 'Incomplete', tone: 'warn' }
  if (store.data?.stale) return { text: 'Refresh due', tone: 'warn' }
  return { text: 'Up to date', tone: 'good' }
})

/**
 * Pull-to-refresh: the store's real Steam refresh (POST), coalesced with
 * any request already running and refused during the server cooldown.
 * Filters, search, sort and layout are local state and stay untouched.
 */
async function pullRefresh(): Promise<boolean> {
  if (providerOff.value) return false
  const updated = await store.refresh()
  if (!updated && wait.value && store.data) {
    session.message(`Steam refresh available in ${wait.value}`)
  }
  return updated
}

function clearFilters() {
  filters.value = { ...defaultFilters(), sort: filters.value.sort }
  searchTerm.value = ''
}

watch(filters, () => (shown.value = PAGE))
// Typed keys wait a beat before the list re-filters, so phones stay smooth.
let debounceTimer: ReturnType<typeof setTimeout> | undefined
watch(searchTerm, (value) => {
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => {
    filters.value = { ...filters.value, query: value }
  }, DEBOUNCE)
})
onUnmounted(() => clearTimeout(debounceTimer))
// Another account or a sign-out must not leave an item of the old one open.
watch(
  () => store.data?.steamId,
  () => {
    selected.value = null
    filters.value = defaultFilters()
    searchTerm.value = ''
  }
)

let clock: ReturnType<typeof setInterval> | undefined
let observer: IntersectionObserver | undefined
watch(sentinel, (element) => {
  observer?.disconnect()
  if (element) observer?.observe(element)
})
// Observing again reports the current position, so a tall screen keeps filling.
watch(shown, async () => {
  await nextTick()
  if (!sentinel.value) return
  observer?.unobserve(sentinel.value)
  observer?.observe(sentinel.value)
})
onMounted(() => {
  void store.open()
  clock = setInterval(() => (now.value = Date.now()), 1000)
  observer = new IntersectionObserver(
    ([entry]) => {
      if (entry?.isIntersecting) shown.value += PAGE
    },
    { rootMargin: '600px' }
  )
  if (sentinel.value) observer.observe(sentinel.value)
})
onUnmounted(() => {
  clearInterval(clock)
  observer?.disconnect()
})
</script>
<template>
  <div>
    <PullToRefresh :refresh="pullRefresh" failure-label="Inventory not updated">
      <section class="page inventory" :aria-busy="store.loading">
    <header class="inventory-header">
      <div>
        <h1>Inventory</h1>
        <p v-if="summary">
          <b>{{ summary.totalQuantity.toLocaleString('en') }}</b>
          {{ summary.totalQuantity === 1 ? 'item' : 'items' }}
          <template v-if="summary.uniqueAssets !== summary.totalQuantity">
            in {{ summary.uniqueAssets.toLocaleString('en') }} assets
          </template>
          · Synced {{ syncedAgo }}
        </p>
        <p v-else>Your CS2 items from Steam</p>
      </div>
      <span class="inventory-status" :class="status.tone">{{ status.text }}</span>
    </header>

    <p v-if="store.slow" class="inventory-note">
      Steam is answering slowly. This can take up to a minute.
    </p>

    <template v-if="!store.data">
      <InventoryFailurePanel
        v-if="store.failure"
        :failure="store.failure"
        :wait="wait"
        :busy="store.loading"
        @retry="store.refresh()"
      />
      <div v-else class="inventory-grid" role="status" aria-label="Loading your Steam inventory">
        <div v-for="n in 8" :key="n" class="inventory-card inventory-skeleton is-grid" aria-hidden="true">
          <span class="inventory-card-image"><span class="inventory-card-stage" /><i /></span>
          <span class="inventory-card-copy"><i /><i /></span>
        </div>
      </div>
    </template>

    <template v-else>
      <p v-if="store.failure" class="inventory-note warn">
        <b>{{ store.failure.title }}.</b> {{ store.failure.text }} You see your items from
        {{ syncedAgo }}.<template v-if="wait"> Next try in {{ wait }}.</template>
      </p>
      <div v-if="caveat" class="inventory-caveat" :class="caveat.kind">
        <b>{{ caveat.title }}.</b> {{ caveat.text }}
        <button
          v-if="caveat.kind === 'partial'"
          type="button"
          class="inventory-caveat-retry"
          :disabled="store.loading || !!wait"
          @click="store.refresh()"
        >
          Refresh to try again
        </button>
      </div>

      <div v-if="!entries.length && store.data.status === 'complete'" class="panel empty">
        <h2>No CS2 items</h2>
        <p>Steam says this account’s public CS2 inventory is empty.</p>
      </div>
      <template v-else>
        <div class="inventory-chips" role="group" aria-label="Item category">
          <button
            v-for="chip in shownChips"
            :key="chip.id"
            type="button"
            :aria-pressed="filters.group === chip.id"
            :disabled="!chip.count && filters.group !== chip.id"
            @click="filters = { ...filters, group: chip.id }"
          >
            {{ chip.label }} <span>{{ chip.count.toLocaleString('en') }}</span>
          </button>
          <button
            v-if="hiddenChips"
            type="button"
            class="inventory-chips-more"
            :aria-expanded="chipsOpen"
            @click="chipsOpen = !chipsOpen"
          >
            {{ chipsOpen ? 'Fewer' : `+${hiddenChips} more` }}
            <component :is="chipsOpen ? ChevronDown : ChevronRight" :size="15" aria-hidden="true" />
          </button>
        </div>
        <div class="inventory-tools">
          <label class="search">
            <Search :size="18" aria-hidden="true" />
            <input
              :value="searchTerm"
              type="search"
              aria-label="Search inventory"
              placeholder="Search your items"
              autocomplete="off"
              @input="searchTerm = ($event.target as HTMLInputElement).value"
            />
          </label>
          <button
            type="button"
            class="inventory-filter-toggle"
            :aria-expanded="filtersOpen"
            aria-haspopup="dialog"
            aria-controls="inventory-filters-sheet"
            @click="filtersOpen = !filtersOpen"
          >
            <SlidersHorizontal :size="17" /> Filters
            <span v-if="filterCount">{{ filterCount }}</span>
          </button>
        </div>
        <InventoryFiltersSheet
          v-if="filtersOpen"
          v-model="filters"
          v-bind="options"
          @close="filtersOpen = false"
        />
        <div class="inventory-results">
          <p role="status">
            {{ resultCount.toLocaleString('en') }} {{ resultCount === 1 ? 'item' : 'items' }}
            <template v-if="filtering && results.length">
              <button type="button" @click="clearFilters">Clear filters</button>
            </template>
            <template v-else-if="store.data.truncated">
              · first {{ results.length.toLocaleString('en') }} of your items
            </template>
          </p>
          <span class="inventory-view" role="group" aria-label="Layout">
            <button
              type="button"
              :aria-pressed="view === 'grid'"
              :aria-label="view === 'grid' ? 'Grid layout, active' : 'Grid layout'"
              :title="view === 'grid' ? 'Grid layout, active' : 'Grid layout'"
              @click="view = 'grid'"
            >
              <LayoutGrid :size="18" aria-hidden="true" />
            </button>
            <button
              type="button"
              :aria-pressed="view === 'list'"
              :aria-label="view === 'list' ? 'List layout, active' : 'List layout'"
              :title="view === 'list' ? 'List layout, active' : 'List layout'"
              @click="view = 'list'"
            >
              <List :size="18" aria-hidden="true" />
            </button>
          </span>
          <select v-model="filters.sort" aria-label="Sort items" @change="shown = PAGE">
            <option v-for="sort in SORTS" :key="sort.id" :value="sort.id">{{ sort.label }}</option>
          </select>
        </div>

        <ul v-if="results.length" class="inventory-grid" :class="`is-${view}`">
          <li
            v-for="(entry, index) in visible"
            :key="entry.key"
            :style="{ '--i': Math.min(index, 9) }"
          >
            <InventoryCard :entry="entry" :view="view" @open="selected = entry" />
          </li>
        </ul>
        <div v-else class="panel empty">
          <h2>No matching items</h2>
          <p>Nothing in your inventory matches this search and these filters.</p>
          <ul class="inventory-hints">
            <li>Try a shorter part of the name.</li>
            <li>Check the category chips above the search field.</li>
            <li>Clear the filters to see everything again.</li>
          </ul>
          <button type="button" class="button secondary" @click="clearFilters">Clear filters</button>
        </div>
        <button
          v-if="visible.length < results.length"
          ref="sentinel"
          type="button"
          class="button secondary"
          @click="shown += PAGE"
        >
          Show more
        </button>
      </template>
      <p class="fine-print">
        Steam doesn’t list items inside storage units or items under trade protection, so they are
        missing here. Attributes in the details come from Steam only; this app adds nothing.
      </p>
    </template>

    <NuxtLink to="/inventory/catalog" class="inventory-link">
      Skin catalog and favorites <ChevronRight :size="16" />
    </NuxtLink>
      </section>
    </PullToRefresh>
    <InventoryDetails v-if="selected" :entry="selected" @close="selected = null" />
  </div>
</template>
<style src="~/assets/inventory.css"></style>
