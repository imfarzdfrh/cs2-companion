<script setup lang="ts">
import { mapName } from '../../utils/maps'
import { nextMatchOffset, MATCH_PAGE_SIZE } from '../../utils/pagination'
import { Search } from 'lucide-vue-next'
import type { Match } from '../../../../../packages/types'
const store = useCompanion(),
  items = ref<Match[]>([]),
  query = ref(''),
  filter = ref('All'),
  loading = ref(true),
  error = ref(''),
  offset = ref(0),
  hasMore = ref(true)
let loadVersion = 0
async function load(more = false) {
  // Concurrent pagination clicks must not fire overlapping offset requests.
  if (more && loading.value) return
  const version = ++loadVersion
  loading.value = true
  error.value = ''
  try {
    const next = more ? nextMatchOffset(offset.value) : 0
    if (more && next === null) {
      // The backend rejects offsets above its documented maximum.
      hasMore.value = false
      return
    }
    const batch = await store.matches(next ?? 0)
    if (version !== loadVersion) return
    if (more) {
      // Deduplicate: a retried or overlapping page must not create double rows.
      const seen = new Set(items.value.map((match) => match.id))
      items.value = [...items.value, ...batch.filter((match) => !seen.has(match.id))]
    } else {
      items.value = batch
    }
    offset.value = next ?? 0
    hasMore.value = batch.length === MATCH_PAGE_SIZE && nextMatchOffset(offset.value) !== null
  } catch (e) {
    if (version === loadVersion) error.value = (e as Error).message
  } finally {
    if (version === loadVersion) loading.value = false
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
    <AsyncState :loading="loading" :error="error" @retry="load()"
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
      <button v-if="hasMore" class="button secondary" :disabled="loading" @click="load(true)">
        Load more
      </button></AsyncState
    >
  </section>
</template>
