<script setup lang="ts">
import { mapName } from '../../utils/maps'
import { nextMatchOffset, MATCH_PAGE_SIZE, appendUniqueMatches } from '../../utils/pagination'
import { Search } from 'lucide-vue-next'
import type { Match } from '../../../../../packages/types'
const store = useCompanion(),
  items = ref<Match[]>([]),
  query = ref(''),
  filter = ref('All'),
  // F-06: initial and load-more states are independent. A load-more failure
  // must never replace the already-loaded pages with an error panel (the
  // old single loading/error pair did exactly that), and its retry must
  // repeat the failed offset instead of reloading from 0.
  loadingInitial = ref(false),
  loadingMore = ref(false),
  error = ref(''),
  moreError = ref(''),
  offset = ref(0),
  hasMore = ref(true)
let loadVersion = 0
async function load(more = false) {
  // Concurrent pagination clicks must not fire overlapping offset requests.
  // loadingInitial starts false (onMounted passes); load() raises it, so a
  // duplicate initial call while one is in flight is still swallowed.
  if (more && (loadingMore.value || loadingInitial.value)) return
  if (!more && loadingInitial.value) return
  const version = ++loadVersion
  if (more) {
    loadingMore.value = true
    moreError.value = ''
  } else {
    loadingInitial.value = true
    error.value = ''
  }
  try {
    const next = more ? nextMatchOffset(offset.value) : 0
    if (more && next === null) {
      // The backend rejects offsets above its documented maximum.
      hasMore.value = false
      return
    }
    const batch = await store.matches(next ?? 0)
    if (version !== loadVersion) return
    // F-05: deduplicate inside the batch and across already-loaded pages.
    items.value = appendUniqueMatches(more ? items.value : [], batch)
    offset.value = next ?? 0
    hasMore.value = batch.length === MATCH_PAGE_SIZE && nextMatchOffset(offset.value) !== null
  } catch (e) {
    if (version !== loadVersion) return
    // F-06: on load-more failure, items/offset/hasMore stay untouched, so
    // the list remains visible and "Retry loading more" re-requests the
    // exact same offset (nextMatchOffset(offset) is unchanged).
    if (more) moreError.value = (e as Error).message
    else error.value = (e as Error).message
  } finally {
    if (version === loadVersion) {
      loadingInitial.value = false
      loadingMore.value = false
    }
  }
}
const filtered = computed(() =>
  items.value.filter(
    (m) =>
      (filter.value === 'All' || m.result === filter.value) &&
      (mapName(m.map) + ' ' + (m.map || '') + ' ' + m.id).toLowerCase().includes(query.value.toLowerCase())
  )
)
const narrowing = computed(() => filter.value !== 'All' || query.value.trim().length > 0)
onMounted(() => load())
onBeforeUnmount(() => {
  // A response landing after navigation away must not mutate this page.
  loadVersion += 1
})
</script>
<template>
  <section class="page">
    <span class="eyebrow">ROUND BY ROUND</span>
    <h1>Match history</h1>
    <p class="subtitle">The wins. The lessons. The next one.</p>
    <label class="search"
      ><Search :size="18" /><input
        v-model="query"
        placeholder="Search map or match ID"
        aria-label="Search matches"
    /></label>
    <div class="segmented">
      <button
        v-for="value in ['All', 'Victory', 'Defeat']"
        :key="value"
        :class="{ active: filter === value }"
        :aria-pressed="filter === value"
        @click="filter = value"
      >
        {{ value }}
      </button>
    </div>
    <AsyncState :loading="loadingInitial" :error="error" @retry="load()"
      ><div class="section-title">
        <h2>{{ store.demo ? 'SAMPLE MATCHES' : 'FACEIT MATCHES' }}</h2>
        <small>{{ filtered.length }} of {{ items.length }} loaded</small>
      </div>
      <p v-if="narrowing && items.length" class="fine-print">
        Search and filters apply to the {{ items.length }} matches loaded so far, not your
        entire FACEIT history.
      </p>
      <MatchRow v-for="match in filtered" :key="match.id" :match="match" />
      <p v-if="!filtered.length" class="empty">
        {{
          items.length
            ? 'No loaded matches match your search or filter.'
            : 'No matches found. Try another search.'
        }}
      </p>
      <div v-if="moreError" class="panel error" role="alert">
        <p>{{ moreError }}</p>
      </div>
      <button
        v-if="moreError"
        class="button secondary"
        :disabled="loadingMore"
        @click="load(true)"
      >
        Retry loading more
      </button>
      <button
        v-else-if="hasMore"
        class="button secondary"
        :disabled="loadingMore"
        @click="load(true)"
      >
        Load more
      </button></AsyncState
    >
  </section>
</template>
