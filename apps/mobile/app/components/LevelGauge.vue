<script setup lang="ts">
const props = defineProps<{ level: number | null }>()
const validLevel = computed(() => typeof props.level === 'number' && Number.isInteger(props.level) && props.level >= 1 && props.level <= 10 ? props.level : null)
const segments = Array.from({ length: 10 }, (_, index) => {
  const angle = (-90 + index * 36 + 3) * Math.PI / 180
  const end = (-90 + (index + 1) * 36 - 3) * Math.PI / 180
  const point = (radian: number) => [64 + 53 * Math.cos(radian), 64 + 53 * Math.sin(radian)].map(n => n.toFixed(3)).join(' ')
  return { index: index + 1, path: 'M ' + point(angle) + ' A 53 53 0 0 1 ' + point(end) }
})
</script>
<template>
  <div class="level-gauge" role="img" :aria-label="validLevel === null ? 'FACEIT skill level unavailable' : 'FACEIT skill level ' + validLevel + ' of 10'" :data-level="validLevel ?? 'unknown'">
    <svg viewBox="0 0 128 128" aria-hidden="true" focusable="false">
      <circle cx="64" cy="64" r="44" class="level-gauge-inner" />
      <path v-for="segment in segments" :key="segment.index" :d="segment.path" class="level-segment" :class="{ 'is-filled': validLevel !== null && segment.index <= validLevel }" :style="{ '--segment-delay': (segment.index - 1) * 30 + 'ms' }" />
    </svg>
    <div class="level-gauge-label" aria-hidden="true"><span>LEVEL</span><strong>{{ validLevel ?? '—' }}</strong><small>OF 10</small></div>
  </div>
</template>
<style scoped>
.level-gauge { position: relative; width: clamp(96px, 30vw, 144px); aspect-ratio: 1; align-self: center; flex-shrink: 0; color: var(--accent); }
.level-gauge svg { display: block; width: 100%; height: 100%; }
.level-gauge-inner { fill: var(--accent-soft); stroke: var(--border); stroke-width: 1; }
.level-segment { fill: none; stroke: var(--border); stroke-width: 8; stroke-linecap: round; }
.level-segment.is-filled { stroke: var(--accent); animation: segment-in 240ms var(--ease-out, ease-out) var(--segment-delay) backwards; }
.level-gauge-label { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px; }
.level-gauge-label span, .level-gauge-label small { font-size: .58rem; font-weight: 750; letter-spacing: .08em; color: var(--muted); line-height: 1.15; }
.level-gauge-label strong { color: var(--text); font-size: clamp(2rem, 8vw, 3rem); font-variant-numeric: tabular-nums; font-weight: 850; line-height: 1; letter-spacing: -.05em; }
@keyframes segment-in { from { opacity: .15; } to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .level-segment.is-filled { animation: none; } }
</style>
