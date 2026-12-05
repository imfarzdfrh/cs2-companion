<script setup lang="ts">
import type { Match } from '../../../../packages/types'
defineProps<{ match: Match }>()
</script>
<template>
  <NuxtLink class="panel match stack" :to="'/matches/' + encodeURIComponent(match.id)">
    <div class="row"><strong>{{ match.map || 'Map unavailable' }}</strong><span :class="{ success: match.result === 'Victory', error: match.result === 'Defeat' }">{{ match.result || match.status || 'Unknown' }}</span></div>
    <div class="row"><small>{{ match.date ? new Date(match.date * 1000).toLocaleDateString() : 'Date unavailable' }}</small><strong>{{ match.score ? Object.values(match.score).join(' : ') : '—' }}</strong></div>
  </NuxtLink>
</template>
