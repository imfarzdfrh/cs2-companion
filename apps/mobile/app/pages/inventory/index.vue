<script setup lang="ts">
import { ChevronRight, RefreshCw, Search, SlidersHorizontal } from 'lucide-vue-next'
import {
  SORTS,
  activeFilterCount,
  defaultFilters,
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
const store = useInventory()
const filters = ref(defaultFilters())
const filtersOpen = ref(false)
const selected = shallowRef<InventoryEntry | null>(null)
const shown = ref(PAGE)
const now = ref(Date.now())
const sentinel = ref<HTMLElement | null>(null)

const entries = computed(() => stackItems(store.data?.items ?? []))
const chips = computed(() => groupChips(entries.value))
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
const syncedAgo = computed(() =>
  store.data ? formatAgo(Date.parse(store.data.syncedAt), now.value) : ''
)
const wait = computed(() => {
  const seconds = (store.refreshAt - now.value) / 1000
  return seconds > 0 ? formatWait(seconds) : ''
})
const status = computed(() => {
  if (store.loading) return { text: store.data ? 'Updating' : 'Loading', tone: '' }
  if (store.failure) return { text: store.data ? 'Not updated' : 'Unavailable', tone: 'warn' }
  if (store.data?.status === 'partial') return { text: 'Incomplete', tone: 'warn' }
  return { text: 'Up to date', tone: 'good' }
})

function clearFilters() {
  filters.value = { ...defaultFilters(), sort: filters.value.sort }
}

watch(filters, () => (shown.value = PAGE))
// Another account or a sign-out must not leave an item of the old one open.
watch(() => store.data?.steamId, () => {
  selected.value = null
  filters.value = defaultFilters()
})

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
  <section class="page inventory" :aria-busy="store.loading">
    <header class="inventory-header">
      <div>
        <h1>Inventory</h1>
        <p v-if="summary">
          <b>{{ summary.totalQuantity }}</b> {{ summary.totalQuantity === 1 ? 'item' : 'items' }}
          <template v-if="summary.uniqueAssets !== summary.totalQuantity">
            in {{ summary.uniqueAssets }} assets
          </template>
          · Synced {{ syncedAgo }}
        </p>
        <p v-else>Your CS2 items from Steam</p>
      </div>
      <span class="inventory-status" :class="status.tone" role="status">{{ status.text }}</span>
      <button
        type="button"
        class="icon-button"
        aria-label="Refresh inventory"
        :title="wait ? `Refresh available in ${wait}` : 'Refresh inventory'"
        :disabled="store.loading || !!wait"
        @click="store.refresh()"
      >
        <RefreshCw :size="20" :class="{ 'inventory-spin': store.loading }" />
      </button>
    </header>

    <p v-if="store.slow" class="inventory-note" role="status">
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
        <div v-for="n in 8" :key="n" class="inventory-card inventory-skeleton" aria-hidden="true">
          <span /><i /><i />
        </div>
      </div>
    </template>

    <template v-else>
      <p v-if="store.failure" class="inventory-note warn" role="status">
        <b>{{ store.failure.title }}.</b> {{ store.failure.text }} You see your items from
        {{ syncedAgo }}.<template v-if="wait"> Next try in {{ wait }}.</template>
      </p>
      <p v-if="store.data.status === 'partial'" class="inventory-note warn" role="status">
        <b>This list is incomplete.</b> Not every page could be read<template
          v-if="store.data.reportedCount"
          >: {{ store.data.summary.uniqueAssets }} of
          {{ store.data.reportedCount }} items arrived</template
        >. Refresh to try again.
      </p>
      <p v-else-if="store.data.hiddenCount" class="inventory-note">
        Steam’s own count is {{ store.data.hiddenCount }} higher than the list it sent.
      </p>

      <div v-if="!entries.length && store.data.status === 'complete'" class="panel empty">
        <h2>No CS2 items</h2>
        <p>Steam says this account’s public CS2 inventory is empty.</p>
      </div>
      <template v-else>
        <div class="inventory-chips" role="group" aria-label="Item category">
          <button
            v-for="chip in chips"
            :key="chip.id"
            type="button"
            :aria-pressed="filters.group === chip.id"
            :disabled="!chip.count && filters.group !== chip.id"
            @click="filters = { ...filters, group: chip.id }"
          >
            {{ chip.label }} <span>{{ chip.count }}</span>
          </button>
        </div>
        <div class="inventory-tools">
          <label class="search">
            <Search :size="18" aria-hidden="true" />
            <input
              :value="filters.query"
              type="search"
              aria-label="Search inventory"
              placeholder="Search your items"
              autocomplete="off"
              @input="filters = { ...filters, query: ($event.target as HTMLInputElement).value }"
            />
          </label>
          <button
            type="button"
            class="inventory-filter-toggle"
            :aria-expanded="filtersOpen"
            aria-controls="inventory-filters"
            @click="filtersOpen = !filtersOpen"
          >
            <SlidersHorizontal :size="17" /> Filters
            <span v-if="filterCount">{{ filterCount }}</span>
          </button>
        </div>
        <InventoryFilterPanel v-show="filtersOpen" v-model="filters" v-bind="options" />
        <div class="inventory-results">
          <p role="status">
            {{ resultCount }} {{ resultCount === 1 ? 'item' : 'items' }}
            <button v-if="filtering && results.length" type="button" @click="clearFilters">
              Clear filters
            </button>
          </p>
          <select v-model="filters.sort" aria-label="Sort items" @change="shown = PAGE">
            <option v-for="sort in SORTS" :key="sort.id" :value="sort.id">{{ sort.label }}</option>
          </select>
        </div>

        <ul v-if="results.length" class="inventory-grid">
          <li v-for="entry in visible" :key="entry.key">
            <InventoryCard :entry="entry" @open="selected = entry" />
          </li>
        </ul>
        <div v-else class="panel empty">
          <h2>No matching items</h2>
          <p>Nothing in your inventory matches this search and these filters.</p>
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
        missing here.
      </p>
    </template>

    <NuxtLink to="/inventory/catalog" class="inventory-link">
      Skin catalog and favorites <ChevronRight :size="16" />
    </NuxtLink>
    <InventoryDetails v-if="selected" :entry="selected" @close="selected = null" />
  </section>
</template>
<style src="~/assets/inventory.css"></style>
