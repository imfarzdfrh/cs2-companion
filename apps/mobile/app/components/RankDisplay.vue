<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'
const props = defineProps<{ level: number | null; elo: number | null; compact?: boolean }>()
const validLevel = computed(() => Number.isInteger(props.level) && props.level! >= 1 && props.level! <= 10 ? props.level : null)
const eloText = computed(() => props.elo != null && Number.isFinite(props.elo) ? props.elo.toLocaleString('en-US') : '—')
/**
 * FACEIT level identity color: L1 white, L2–3 green, L4–7 yellow, L8–10 red.
 * The number is announced with an accessible name so no visual "LEVEL"
 * caption is needed next to it.
 */
const tierClass = computed(() => {
  const level = validLevel.value
  if (level === null) return null
  if (level === 1) return 'tier-white'
  if (level <= 3) return 'tier-green'
  if (level <= 7) return 'tier-yellow'
  return 'tier-red'
})
</script>

<template>
  <div class="rank-display" :class="[tierClass, { 'rank-compact': compact }]">
    <div class="rank-top"><span><i /> FACEIT RATING</span><ChevronRight v-if="!compact" :size="19" aria-hidden="true" /></div>
    <div class="rank-body">
      <div class="rank-emblem" :class="{ 'rank-unavailable': validLevel === null }">
        <div class="rank-ring" aria-hidden="true" />
        <div class="rank-plate" aria-hidden="true" />
        <div
          class="rank-level"
          role="img"
          :aria-label="validLevel !== null ? `FACEIT level ${validLevel}` : 'FACEIT level unavailable'"
        >
          <strong>{{ validLevel ?? '—' }}</strong>
        </div>
      </div>
      <div class="rank-value"><span>Current ELO</span><strong>{{ eloText }}</strong><small>Competitive rating</small></div>
    </div>
    <div class="rank-scale" aria-label="FACEIT level scale">
      <div class="rank-segments" aria-hidden="true">
        <i v-for="n in 10" :key="n" :class="{ filled: validLevel !== null && n <= validLevel, current: n === validLevel }" :style="{ '--step': n }" />
      </div>
      <div class="rank-scale-labels"><span>1</span><b>{{ validLevel !== null ? validLevel + ' / 10' : 'UNAVAILABLE' }}</b><span>10</span></div>
    </div>
  </div>
</template>
