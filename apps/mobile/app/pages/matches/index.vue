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
  hasMore = ref(true)
let loadVersion = 0
async function load(more = false) {
  // Concurrent pagination clicks must not fire overlapping offset requests.
  if (loadingInitial.value || loadingMore.value || (more && !hasMore.value)) return
  if (!more) {
    items.value = []
    offset.value = 0
    hasMore.value = true
    unlinked.value = false
  }
  const version = ++loadVersion
  if (more) loadingMore.value = true
  else loadingInitial.value = true
  if (more) moreError.value = ''
  else error.value = ''
  try {
    const next = more ? nextMatchOffset(offset.value) : 0
    if (more && next === null) {
      // The backend rejects offsets above its documented maximum.
      hasMore.value = false
      return
    }
    const response = await store.matches(next ?? 0)
    if (version !== loadVersion) return
    // Deduplicate inside the batch and across already-loaded pages (first
    // occurrence wins, order preserved). hasMore uses the RAW response
    // length: offset advancement is offset-based, not unique-count-based.
    items.value = appendUniqueMatches(more ? items.value : [], response)
    offset.value = next ?? 0
    hasMore.value = response.length === MATCH_PAGE_SIZE && nextMatchOffset(offset.value) !== null
  } catch (e) {
    if (version === loadVersion) {
      if (!more && isFaceitUnlinkedError(e)) {
        items.value = []
        hasMore.value = false
        unlinked.value = true
      } else if (more) moreError.value = (e as Error).message
      else error.value = (e as Error).message
    }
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
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(() => load())
</script>
<template>
  <section class="page">
    <span class="eyebrow">ROUND BY ROUND</span>
    <h1>Match history</h1>
    <p class="subtitle">The wins. The lessons. The next one.</p>
    <FaceitEmpty v-if="unlinked" />
    <template v-else>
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
        <h2>FACEIT MATCHES</h2>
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
        v-if="moreError && hasMore"
        class="button secondary"
        :disabled="loadingMore"
        aria-label="Load more (retry loading more)"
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
    </template>
  </section>
</template>
