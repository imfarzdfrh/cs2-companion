<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'
import { mapBanner, mapName } from '../utils/maps'
import { scoreDisplay } from '../utils/score'
import type { Match } from '../../../../packages/types'

const props = defineProps<{ match: Match }>()
const playedOn = computed(() => {
  const date = props.match.date ? new Date(props.match.date * 1000) : null
  return date && Number.isFinite(date.getTime())
    ? date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
    : ''
})
const outcome = computed(() =>
  props.match.result === 'Victory' ? 'win' : props.match.result === 'Defeat' ? 'loss' : undefined
)
// Target API does not declare `playerSide`; use it only when present, never
// infer the player's side from the numbers or the result.
const playerSide = computed(() =>
  (props.match as Match & { playerSide?: 'faction1' | 'faction2' | null }).playerSide
)
const score = computed(() => scoreDisplay(props.match.score, playerSide.value))
</script>
<template>
  <NuxtLink :to="'/matches/' + match.id" class="match-row match-card" :data-result="outcome">
    <span class="result-badge" aria-hidden="true">{{
      outcome === 'win' ? 'W' : outcome === 'loss' ? 'L' : '–'
    }}</span>
    <span class="map-icon">
      <img v-if="mapBanner(match.map)" :src="mapBanner(match.map)!" alt="" loading="lazy" />
      <template v-else>{{ mapName(match.map).slice(0, 1) }}</template>
    </span>
    <span class="match-main">
      <span class="match-name">
        <strong>{{ mapName(match.map) }}</strong>
        <small>{{ playedOn || 'Date unavailable' }}</small>
      </span>
      <span class="match-result">
        <b>{{ score.text }}</b>
        <small :class="{ win: outcome === 'win', loss: outcome === 'loss' }">{{
          match.result || match.status || 'FACEIT match'
        }}</small>
        <!-- Without this, the left number would read as the player's own. -->
        <small v-if="score.order === 'unknown'" class="side-unknown">Side unknown</small>
      </span>
    </span>
    <ChevronRight :size="16" class="match-chevron" aria-hidden="true" />
  </NuxtLink>
</template>
