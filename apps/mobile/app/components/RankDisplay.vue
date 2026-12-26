<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'
import { faceitLevelColor, normalizeFaceitLevel } from '../utils/faceit-level'
const props = defineProps<{ level: number | null; elo: number | null; compact?: boolean }>()
const validLevel = computed(() => normalizeFaceitLevel(props.level))
const levelColor = computed(() => faceitLevelColor(validLevel.value))
const eloText = computed(() => props.elo != null && Number.isFinite(props.elo) ? props.elo.toLocaleString('en-US') : '—')
</script>

<template>
  <div class="rank-display" :class="{ 'rank-compact': compact }" :style="{ '--rank-level-color': levelColor }">
    <div class="rank-top"><span><i /> FACEIT RATING</span><ChevronRight v-if="!compact" :size="19" aria-hidden="true" /></div>
    <div class="rank-body">
      <div class="rank-emblem" :class="{ 'rank-unavailable': validLevel === null }">
        <div class="rank-ring" aria-hidden="true" />
        <div class="rank-plate" aria-hidden="true" />
        <div class="rank-level" role="img" :aria-label="validLevel !== null ? 'FACEIT level ' + validLevel : 'FACEIT level unavailable'">
          <strong>{{ validLevel ?? '—' }}</strong>
        </div>
      </div>
      <div class="rank-value"><span>Current ELO</span><strong>{{ eloText }}</strong><small>Competitive rating</small></div>
    </div>
    <div class="rank-scale" aria-label="FACEIT level scale">
      <div class="rank-segments" aria-hidden="true">
        <i v-for="n in 10" :key="n" :class="{ filled: validLevel !== null && n <= validLevel, current: n === validLevel }" :style="{ '--step': n }" />
      </div>
      <div class="rank-scale-labels"><span>LEVEL 1</span><b>{{ validLevel !== null ? 'LEVEL ' + validLevel + ' / 10' : 'LEVEL UNAVAILABLE' }}</b><span>LEVEL 10</span></div>
    </div>
  </div>
</template>
