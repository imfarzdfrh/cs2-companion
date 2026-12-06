<script setup lang="ts">
import type { Snapshot, Stats } from '../../../../packages/types'
import { demoSnapshots, demoStats } from '../utils/demo'
const session = useSession()
const days = ref(30)
const linked = computed(() => session.state === 'demo' || !!session.profile?.faceitId)
const stats = useResource<Stats | null>(signal => !linked.value ? Promise.resolve(null) : session.state === 'demo' ? Promise.resolve(demoStats) : session.api('/stats', { signal }))
const history = useResource<Snapshot[]>(signal => !linked.value ? Promise.resolve([]) : session.state === 'demo' ? Promise.resolve(demoSnapshots(days.value)) : session.api('/snapshots?days=' + days.value, { signal }))
watch(days, history.reload)
const ordered = computed(() => (history.data.value ?? []).filter(row => Number.isFinite(Date.parse(row.date)) && Number.isFinite(row.elo)).slice().sort((a,b) => Date.parse(a.date) - Date.parse(b.date)))
const points = computed(() => {
  const rows = ordered.value
  if (rows.length < 2) return ''
  const times = rows.map(row => Date.parse(row.date))
  const values = rows.map(row => row.elo)
  const start = Math.min(...times), end = Math.max(...times)
  const low = Math.min(...values) - 10, high = Math.max(...values) + 10
  return rows.map((row, i) => (12 + (times[i]! - start) / Math.max(1, end - start) * 296) + ',' + (108 - (row.elo - low) / (high - low) * 96)).join(' ')
})
const first = computed(() => ordered.value[0])
const last = computed(() => ordered.value.at(-1))
const delta = computed(() => first.value && last.value && ordered.value.length > 1 ? last.value.elo - first.value.elo : null)
function shortDate(value: string) { return new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }
</script>
<template>
  <section class="stack page-stack">
    <div class="page-intro"><span class="eyebrow">FACEIT analytics</span><h1>Performance</h1><p class="muted">Lifetime statistics and your recorded rating history.</p></div>
    <NuxtLink v-if="!linked" to="/profile" class="button primary">Associate FACEIT</NuxtLink>
    <template v-else>
      <ResourceState :pending="stats.pending.value" :error="stats.error.value" @retry="stats.reload()"><StatsGrid v-if="stats.data.value" :stats="stats.data.value" /></ResourceState>
      <div class="panel stack">
        <h2>ELO history</h2>
        <div class="segmented" role="group" aria-label="ELO time range"><button v-for="period in [7, 30, 90, 365]" :key="period" :aria-pressed="days === period" @click="days = period">{{ period }}D</button></div>
        <ResourceState :pending="history.pending.value" :error="history.error.value" @retry="history.reload()">
          <template v-if="points && first && last"><div class="chart-summary"><div><small>Latest recorded</small><p class="metric">{{ last.elo }}</p></div><div><small>Period change</small><p class="metric" :class="{ success: (delta ?? 0) > 0, error: (delta ?? 0) < 0 }">{{ (delta ?? 0) > 0 ? "+" : "" }}{{ delta }}</p></div></div><svg class="chart" viewBox="0 0 320 120" role="img" aria-label="ELO history using chronological snapshot dates"><path class="chart-grid" d="M12 12H308 M12 60H308 M12 108H308" fill="none" /><polyline :key="days + ':' + points" class="chart-line" pathLength="1" :points="points" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" fill="none" /></svg><div class="chart-axis"><span>{{ shortDate(first.date) }}</span><span>{{ shortDate(last.date) }}</span></div></template>
          <p v-else class="muted">At least two recorded snapshots are needed.</p>
          <small>Lifetime statistics are independent of this filter. {{ session.state === 'demo' ? 'Illustrative history.' : 'Recorded snapshots, not per-match ELO.' }}</small>
        </ResourceState>
      </div>
    </template>
  </section>
</template>
