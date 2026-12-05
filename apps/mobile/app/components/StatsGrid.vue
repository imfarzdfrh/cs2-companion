<script setup lang="ts">
import type { Stats } from '../../../../packages/types'
const props = defineProps<{ stats: Stats }>()
const metrics = computed(() => [
  ['ELO', props.stats.elo], ['Level', props.stats.level], ['K/D', props.stats.kd],
  ['Win rate', props.stats.winRate == null ? null : props.stats.winRate + '%'],
  ['Headshots', props.stats.hs == null ? null : props.stats.hs + '%'], ['Matches', props.stats.matches],
])
</script>
<template>
  <div class="metrics">
    <div v-for="metric in metrics" :key="String(metric[0])" class="panel"><small>{{ metric[0] }}</small><div class="metric">{{ metric[1] ?? '—' }}</div></div>
  </div>
</template>
