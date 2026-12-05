<script setup lang="ts">
import type { Match } from '../../../../packages/types'
defineProps<{ match: Match }>()
</script>
<template>
  <NuxtLink class="panel match match-card" :to="'/matches/' + encodeURIComponent(match.id)">
    <div class="map-thumb"><img src="/art/map.svg" alt="" /></div>
    <div class="match-meta"><strong>{{ match.map || 'Map unavailable' }}</strong><small>{{ match.date ? new Date(match.date * 1000).toLocaleDateString() : 'Date unavailable' }}</small></div>
    <div class="match-end"><span class="result-pill" :class="{ success: match.result === 'Victory', error: match.result === 'Defeat' }">{{ match.result || match.status || 'Unknown' }}</span><strong class="match-score">{{ match.score ? Object.values(match.score).join(' : ') : '—' }}</strong></div>
  </NuxtLink>
</template>
