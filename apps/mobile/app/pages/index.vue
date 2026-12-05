<script setup lang="ts">
import type { Stats, MatchPage } from '../../../../packages/types'
import { demoStats, demoMatches } from '../utils/demo'
const session = useSession()
const linked = computed(() => session.state === 'demo' || !!session.profile?.faceitId)
const stats = useResource<Stats | null>(signal => !linked.value ? Promise.resolve(null) : session.state === 'demo' ? Promise.resolve(demoStats) : session.api('/stats', { signal }))
const matches = useResource<MatchPage>(signal => !linked.value ? Promise.resolve({ items: [], nextOffset: null }) : session.state === 'demo' ? Promise.resolve({ items: demoMatches, nextOffset: null }) : session.api('/matches?limit=3', { signal }))
</script>
<template>
  <section class="stack">
    <span class="eyebrow">Player overview</span><h1>Hello, {{ session.profile?.nickname || 'Player' }}</h1>
    <div v-if="!linked" class="panel stack"><h2>Connect FACEIT</h2><p>Associate your public FACEIT profile with your verified Steam account.</p><NuxtLink to="/profile" class="button primary">Manage accounts</NuxtLink></div>
    <template v-else>
      <div class="row"><h2>Performance</h2><NuxtLink to="/stats">All stats</NuxtLink></div>
      <ResourceState :pending="stats.pending.value" :error="stats.error.value" @retry="stats.reload()"><StatsGrid v-if="stats.data.value" :stats="stats.data.value" /></ResourceState>
      <div class="row"><h2>Recent matches</h2><NuxtLink to="/matches">View all</NuxtLink></div>
      <ResourceState :pending="matches.pending.value" :error="matches.error.value" @retry="matches.reload()">
        <div class="stack"><MatchCard v-for="item in matches.data.value?.items || []" :key="item.id" :match="item" /><p v-if="!matches.data.value?.items.length" class="muted">No matches found.</p></div>
      </ResourceState>
    </template>
    <NuxtLink class="panel match" to="/inventory"><h2>Concept catalog</h2><p class="muted">Explore illustrations and favorites.</p></NuxtLink>
  </section>
</template>
