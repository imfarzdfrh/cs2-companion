<script setup lang="ts">
import { Crosshair, Target, Trophy, Percent, Gamepad2 } from 'lucide-vue-next'
import type { Stats } from '../../../../packages/types'
const props = defineProps<{ stats: Stats }>()
const metrics = computed(() => [
  { label: 'K/D ratio', value: props.stats.kd, icon: Crosshair },
  { label: 'Win rate', value: props.stats.winRate == null ? null : props.stats.winRate + '%', icon: Trophy },
  { label: 'Headshots', value: props.stats.hs == null ? null : props.stats.hs + '%', icon: Target },
  { label: 'Matches', value: props.stats.matches, icon: Gamepad2 },
])
</script>
<template>
  <div class="metrics motion-stagger">
    <div class="panel elo-card">
      <div class="stack"><div class="metric-label"><Percent :size="16" /> FACEIT rating</div><div class="metric">{{ stats.elo ?? '—' }}</div><small>{{ stats.source === 'demo' ? 'Sample ELO' : 'Provider ELO' }}</small></div>
      <div class="elo-level"><span>{{ stats.level ?? '—' }}</span><small>LEVEL</small></div>
    </div>
    <div v-for="metric in metrics" :key="metric.label" class="panel metric-card">
      <div class="metric-label"><component :is="metric.icon" :size="16" />{{ metric.label }}</div>
      <div class="metric">{{ metric.value ?? '—' }}</div>
    </div>
  </div>
</template>
