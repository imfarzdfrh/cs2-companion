<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'
import { mapBanner, mapName } from '../utils/maps'
import type { Match } from '../../../../packages/types'
const props = defineProps<{ match: Match }>()
const playedOn = computed(() => {
  const date = props.match.date ? new Date(props.match.date * 1000) : null
  return date && Number.isFinite(date.getTime()) ? date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : ''
})
</script>
<template>
  <NuxtLink :to="'/matches/' + match.id" class="match-row match-card">
    <span class="map-icon">
      <img v-if="mapBanner(match.map)" :src="mapBanner(match.map)!" :alt="mapName(match.map) + ' map'" loading="lazy" />
      <template v-else>{{ mapName(match.map).slice(0, 1) }}</template>
    </span>
    <span class="match-name"><strong>{{ mapName(match.map) }}</strong><small>{{ playedOn || 'Date unavailable' }}</small></span>
    <span class="match-result"><b>{{ typeof match.score === 'object' && match.score ? Object.values(match.score).join(' : ') : match.score || '—' }}</b>
      <small :class="{ win: match.result === 'Victory', loss: match.result === 'Defeat' }">{{ match.result || match.status || 'FACEIT match' }}</small>
    </span>
    <ChevronRight :size="16" class="match-chevron" aria-hidden="true" />
  </NuxtLink>
</template>
