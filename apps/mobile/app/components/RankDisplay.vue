<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'
const props = defineProps<{ level: number | null; elo: number | null; compact?: boolean }>()
const validLevel = computed(() => Number.isInteger(props.level) && props.level! >= 1 && props.level! <= 10 ? props.level : null)
const eloText = computed(() => props.elo != null && Number.isFinite(props.elo) ? props.elo.toLocaleString('en-US') : '—')
</script>

<template>
  <div class="rank-display" :class="{ 'rank-compact': compact }">
    <div class="rank-top"><span><i /> FACEIT RATING</span><ChevronRight v-if="!compact" :size="19" aria-hidden="true" /></div>
    <div class="rank-body">
      <div class="rank-emblem" :class="{ 'rank-unavailable': validLevel === null }">
        <div class="rank-ring" aria-hidden="true" />
        <div class="rank-plate" aria-hidden="true" />
        <div class="rank-level"><small>LEVEL</small><strong>{{ validLevel ?? '—' }}</strong><span aria-hidden="true">⌃</span></div>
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
