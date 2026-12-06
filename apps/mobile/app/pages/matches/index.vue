<script setup lang="ts">
import type { Match, MatchPage } from '../../../../../packages/types'
import { demoMatches } from '../../utils/demo'
const session = useSession()
const linked = computed(() => session.state === 'demo' || !!session.profile?.faceitId)
const { data, pending, error, reload } = useResource<MatchPage>(signal => !linked.value ? Promise.resolve({ items: [], nextOffset: null }) : session.state === 'demo' ? Promise.resolve({ items: demoMatches, nextOffset: null }) : session.api('/matches', { signal }))
const extra = ref<Match[]>([])
const offset = ref<number | null>(null)
const busy = ref(false)
const moreError = ref('')
const query = ref('')
const resultFilter = ref<'All' | 'Victory' | 'Defeat'>('All')
let controller: AbortController | undefined
watch(data, result => { extra.value = []; offset.value = result?.nextOffset ?? null })
const items = computed(() => {
  const combined = [...(data.value?.items ?? []), ...extra.value]
  return [...new Map(combined.map(item => [item.id, item])).values()].filter(item => (resultFilter.value === 'All' || item.result === resultFilter.value) && ((item.map ?? '') + ' ' + item.id).toLowerCase().includes(query.value.toLowerCase()))
})
async function more() {
  if (busy.value || offset.value == null) return
  busy.value = true
  moreError.value = ''
  controller = new AbortController()
  try {
    const result = await session.api<MatchPage>('/matches?offset=' + offset.value, { signal: controller.signal })
    extra.value.push(...result.items)
    offset.value = result.nextOffset
  } catch (cause) {
    if (!controller.signal.aborted) moreError.value = (cause as Error).message
  } finally { busy.value = false }
}
onUnmounted(() => controller?.abort())
</script>
<template>
  <section class="stack page-stack">
    <div class="page-intro"><span class="eyebrow">Match history</span><h1>Matches</h1><p class="muted">Review your loaded match records.</p></div>
    <NuxtLink v-if="!linked" to="/profile" class="button primary">Associate FACEIT</NuxtLink>
    <template v-else>
      <label>Search loaded matches<input v-model="query" placeholder="Map or match ID" /></label>
      <div class="segmented" role="group" aria-label="Match result"><button v-for="kind in (['All', 'Victory', 'Defeat'] as const)" :key="kind" :aria-pressed="resultFilter === kind" @click="resultFilter = kind">{{ kind }}</button></div><ResourceState :pending="pending" :error="error" @retry="reload">
        <div class="stack"><TransitionGroup name="match-item" tag="div" class="stack motion-stagger"><MatchCard v-for="item in items" :key="item.id" :match="item" /></TransitionGroup><p v-if="!items.length" class="muted">No matching records.</p>
          <p v-if="moreError" role="alert" class="error">{{ moreError }}</p>
          <button v-if="offset !== null" :disabled="busy" @click="more">{{ busy ? 'Loading…' : 'Load more' }}</button>
        </div>
      </ResourceState>
    </template>
  </section>
</template>
