<script setup lang="ts">
import { mapName } from '../../utils/maps'
import { nextMatchOffset, MATCH_PAGE_SIZE, appendUniqueMatches } from '../../utils/pagination'
import { Search } from 'lucide-vue-next'
import type { Match } from '../../../../../packages/types'
import { isFaceitUnlinkedError } from '../../utils/session'
const store = useCompanion(),
  items = ref<Match[]>([]),
  query = ref(''),
  filter = ref('All'),
  loadingInitial = ref(false),
  loadingMore = ref(false),
  error = ref(''),
  unlinked = ref(false),
  moreError = ref(''),
  offset = ref(0),
  hasMore = ref(true),
  refreshing = ref(false)
let loadVersion = 0
let loaded = false
/**
 * Loads matches. Pull-to-refresh (`background`) keeps the loaded list on
 * screen, then swaps in the fresh first page: pagination restarts from
 * offset 0 while the search text and result filter (purely local state)
 * are preserved. A failed background refresh keeps the list untouched.
 */
async function load(more = false, background = false): Promise<boolean> {
  // Concurrent pagination clicks must not fire overlapping offset requests.
  if (
    loadingInitial.value ||
    loadingMore.value ||
    refreshing.value ||
    (more && !hasMore.value)
  ) {
    return false
  }
  const version = ++loadVersion
  const steamId = store.profile?.steamId
  const isCurrent = () => version === loadVersion && steamId === store.profile?.steamId
  const keepCurrent = background && !more && loaded
  if (!more && !keepCurrent) {
    items.value = []
    offset.value = 0
    hasMore.value = true
    unlinked.value = false
  }
  if (more) loadingMore.value = true
  else if (keepCurrent) refreshing.value = true
  else loadingInitial.value = true
  if (more) moreError.value = ''
  else if (!keepCurrent) error.value = ''
  try {
    const next = more ? nextMatchOffset(offset.value) : 0
    if (more && next === null) {
      // The backend rejects offsets above its documented maximum.
      hasMore.value = false
      return false
    }
    const response = await store.matches(next ?? 0)
    if (!isCurrent()) return false
    // Deduplicate inside the batch and across already-loaded pages (first
    // occurrence wins, order preserved). hasMore uses the RAW response
    // length: offset advancement is offset-based, not unique-count-based.
    items.value = appendUniqueMatches(more ? items.value : [], response)
    offset.value = next ?? 0
    hasMore.value = response.length === MATCH_PAGE_SIZE && nextMatchOffset(offset.value) !== null
    if (!more) unlinked.value = false
    loaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (!more && isFaceitUnlinkedError(e)) {
      items.value = []
      hasMore.value = false
      unlinked.value = true
      loaded = true
      return true
    }
    if (more) moreError.value = (e as Error).message
    else if (!keepCurrent) error.value = (e as Error).message
    return false
  } finally {
    if (version === loadVersion) {
      loadingInitial.value = false
      loadingMore.value = false
      refreshing.value = false
    }
  }
}
const filtered = computed(() =>
  items.value.filter(
    (m) =>
      (filter.value === 'All' || m.result === filter.value) &&
      (mapName(m.map) + ' ' + (m.map || '') + ' ' + m.id)
        .toLowerCase()
        .includes(query.value.toLowerCase())
  )
)
const narrowing = computed(() => filter.value !== 'All' || query.value.trim().length > 0)
const filterGroup = ref<HTMLElement>()
function clearNarrowing() {
  query.value = ''
  filter.value = 'All'
  // The button that was pressed disappears, so keep keyboard focus nearby.
  filterGroup.value?.querySelector('button')?.focus()
}
// A summary of the matches that are loaded, not of the whole FACEIT history.
const record = computed(() => ({
  wins: items.value.filter((m) => m.result === 'Victory').length,
  losses: items.value.filter((m) => m.result === 'Defeat').length,
}))
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(() => load())
</script>
<template>
  <PullToRefresh
    :refresh="() => load(false, true)"
    :disabled="loadingInitial || loadingMore || refreshing"
  >
    <section class="page match-history">
    <h1>Match history</h1>
    <FaceitEmpty v-if="unlinked" />
    <template v-else>
      <label class="search"
        ><Search :size="18" aria-hidden="true" /><input
          v-model="query"
          type="search"
          enterkeyhint="search"
          placeholder="Search map or match ID"
          aria-label="Search matches"
      /></label>
      <div ref="filterGroup" class="segmented" role="group" aria-label="Filter by result">
        <button
          v-for="value in ['All', 'Victory', 'Defeat']"
          :key="value"
          type="button"
          :class="{ active: filter === value }"
          :aria-pressed="filter === value"
          @click="filter = value"
        >
          {{ value }}
        </button>
      </div>
      <AsyncState :loading="loadingInitial" :error="error" @retry="load()">
        <div v-if="record.wins + record.losses" class="record-strip">
          <span
            ><b class="win">{{ record.wins }} W</b> ·
            <b class="loss">{{ record.losses }} L</b></span
          >
          <span class="record-bar" aria-hidden="true">
            <i :style="{ flex: record.wins }" />
            <i class="loss" :style="{ flex: record.losses }" />
          </span>
          <small>Results in loaded matches</small>
        </div>
        <div class="section-title">
          <h2>FACEIT MATCHES</h2>
          <small>{{ filtered.length }} of {{ items.length }} loaded</small>
        </div>
        <p v-if="narrowing && items.length" class="fine-print">
          Search and filters apply to the {{ items.length }} matches loaded so far, not your entire
          FACEIT history.
        </p>
        <div class="match-list pro-match-list">
          <RecentMatchRow v-for="match in filtered" :key="match.id" :match="match" />
        </div>
        <p v-if="!filtered.length" class="empty">
          {{
            items.length
              ? 'No loaded matches match your search or filter.'
              : 'No matches found. Try another search.'
          }}
        </p>
        <button
          v-if="!filtered.length && items.length && narrowing"
          class="button secondary empty-action"
          type="button"
          @click="clearNarrowing"
        >
          Clear search and filters
        </button>
        <div v-if="moreError" class="panel error" role="alert">
          <p>{{ moreError }}</p>
        </div>
        <button
          v-if="moreError && hasMore"
          class="button secondary load-more"
          type="button"
          :disabled="loadingMore"
          aria-label="Load more (retry loading more)"
          @click="load(true)"
        >
          Retry loading more
        </button>
        <button
          v-else-if="hasMore"
          class="button secondary load-more"
          type="button"
          :disabled="loadingMore"
          @click="load(true)"
        >
          {{ loadingMore ? 'Loading…' : 'Load more' }}
        </button>
      </AsyncState>
    </template>
    </section>
  </PullToRefresh>
</template>
