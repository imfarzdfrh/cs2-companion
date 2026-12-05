<script setup lang="ts">
import type { Snapshot, Stats } from '../../../../packages/types'
import { demoSnapshots, demoStats } from '../utils/demo'
const session = useSession()
const days = ref(30)
const linked = computed(() => session.state === 'demo' || !!session.profile?.faceitId)
const stats = useResource<Stats | null>(signal => !linked.value ? Promise.resolve(null) : session.state === 'demo' ? Promise.resolve(demoStats) : session.api('/stats', { signal }))
const history = useResource<Snapshot[]>(signal => !linked.value ? Promise.resolve([]) : session.state === 'demo' ? Promise.resolve(demoSnapshots(days.value)) : session.api('/snapshots?days=' + days.value, { signal }))
watch(days, history.reload)
const points = computed(() => {
  const rows = (history.data.value ?? []).filter(row => Number.isFinite(Date.parse(row.date)) && Number.isFinite(row.elo))
  if (rows.length < 2) return ''
  const times = rows.map(row => Date.parse(row.date))
  const values = rows.map(row => row.elo)
  const start = Math.min(...times), end = Math.max(...times)
  const low = Math.min(...values) - 10, high = Math.max(...values) + 10
  return rows.map((row, i) => (12 + (times[i]! - start) / Math.max(1, end - start) * 296) + ',' + (108 - (row.elo - low) / (high - low) * 96)).join(' ')
})
</script>
<template>
  <section class="stack">
    <span class="eyebrow">FACEIT analytics</span><h1>Performance</h1>
    <NuxtLink v-if="!linked" to="/profile" class="button primary">Associate FACEIT</NuxtLink>
    <template v-else>
      <ResourceState :pending="stats.pending.value" :error="stats.error.value" @retry="stats.reload()"><StatsGrid v-if="stats.data.value" :stats="stats.data.value" /></ResourceState>
      <div class="panel stack">
        <h2>ELO history</h2>
        <label>Time range<select v-model.number="days"><option :value="7">7 days</option><option :value="30">30 days</option><option :value="90">90 days</option><option :value="365">365 days</option></select></label>
        <ResourceState :pending="history.pending.value" :error="history.error.value" @retry="history.reload()">
          <svg v-if="points" class="chart" viewBox="0 0 320 120" role="img" aria-label="ELO history using chronological snapshot dates"><polyline :points="points" stroke="currentColor" stroke-width="2.5" fill="none" /></svg>
          <p v-else class="muted">At least two recorded snapshots are needed.</p>
          <small>Lifetime statistics are independent of this filter. {{ session.state === 'demo' ? 'Illustrative history.' : 'Recorded snapshots, not per-match ELO.' }}</small>
        </ResourceState>
      </div>
    </template>
  </section>
</template>
