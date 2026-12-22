<script setup lang="ts">
import { ChevronRight } from 'lucide-vue-next'

const props = defineProps<{
  level: number | null
  elo: number | null
  compact?: boolean
  /** FACEIT nickname the numbers belong to, when the API provides it. */
  handle?: string | null
}>()
const validLevel = computed(() =>
  Number.isInteger(props.level) && props.level! >= 1 && props.level! <= 10 ? props.level : null
)
const eloText = computed(() =>
  props.elo != null && Number.isFinite(props.elo) ? props.elo.toLocaleString('en-US') : '—'
)
</script>

<template>
  <div class="rank-display" :class="{ 'rank-compact': compact }">
    <div class="rank-top">
      <span>FACEIT rating</span>
      <span v-if="handle" class="rank-handle">{{ handle }}</span>
      <ChevronRight v-if="!compact" :size="18" aria-hidden="true" />
    </div>
    <div class="rank-body">
      <div class="rank-emblem" :class="{ 'rank-unavailable': validLevel === null }">
        <div class="rank-ring" aria-hidden="true"><i /></div>
        <div class="rank-level">
          <small>Level</small>
          <strong>{{ validLevel ?? '—' }}</strong>
        </div>
      </div>
      <div class="rank-value">
        <span>Current ELO</span>
        <strong>{{ eloText }}</strong>
      </div>
    </div>
    <div class="rank-segments" aria-hidden="true">
      <i
        v-for="n in 10"
        :key="n"
        :class="{ filled: validLevel !== null && n <= validLevel, current: n === validLevel }"
        :style="{ '--step': n }"
      />
    </div>
    <div class="rank-scale-labels">
      <span aria-hidden="true">LEVEL 1</span>
      <b>{{ validLevel !== null ? 'LEVEL ' + validLevel + ' / 10' : 'LEVEL UNAVAILABLE' }}</b>
      <span aria-hidden="true">LEVEL 10</span>
    </div>
  </div>
</template>
