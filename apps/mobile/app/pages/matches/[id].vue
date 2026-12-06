<script setup lang="ts">
import type { MatchDetail } from '../../../../../packages/types'
import { demoDetail } from '../../utils/demo'
const route = useRoute()
const session = useSession()
const { data, pending, error, reload } = useResource<MatchDetail>(async signal => session.state === 'demo' ? demoDetail(String(route.params.id)) : session.api('/matches/' + encodeURIComponent(String(route.params.id)), { signal }))
watch(() => route.params.id, reload)
</script>
<template>
  <section class="stack page-stack">
    <NuxtLink class="back-link" to="/matches">← Matches</NuxtLink><h1>Match details</h1>
    <ResourceState :pending="pending" :error="error" @retry="reload">
      <template v-if="data">
        <div class="panel stack promo-card"><div class="stack"><span class="eyebrow">Match summary</span><h2>{{ data.map || 'Map unavailable' }}</h2><strong>{{ data.result || data.status || 'Unknown result' }}</strong><div class="metric">{{ data.score ? Object.values(data.score).join(' : ') : '—' }}</div></div><img src="/art/map.svg" alt="" /></div>
        <div v-for="(player, index) in data.players" :key="player.id + ':' + index" class="panel stack"><h2>{{ player.nickname }}</h2><small>{{ player.map || 'Performance' }}</small><p>K / D / A: {{ player.kills ?? '—' }} / {{ player.deaths ?? '—' }} / {{ player.assists ?? '—' }}</p><small>K/D {{ player.kd ?? '—' }}</small></div>
        <p v-if="!data.players.length" class="muted">Individual statistics unavailable.</p>
        <a v-if="session.state === 'live'" class="button" :href="'https://www.faceit.com/en/cs2/room/' + encodeURIComponent(data.id)" target="_blank" rel="noopener noreferrer">Official FACEIT match ↗</a>
      </template>
    </ResourceState>
  </section>
</template>
