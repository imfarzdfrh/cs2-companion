<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  SearchX,
  Settings2,
  ShieldOff,
} from 'lucide-vue-next'
import type { MarketErrorCopy, MarketStateCopy } from '../utils/market'

const props = withDefaults(
  defineProps<{
    copy: MarketStateCopy
    error?: MarketErrorCopy | null
    search?: string
    busy?: boolean
    retryLabel?: string
  }>(),
  { error: null, search: '', busy: false, retryLabel: '' }
)
defineEmits<{ retry: []; clear: [] }>()

const icon = computed(() => {
  if (props.error) return AlertTriangle
  if (props.copy.kind === 'ready') return CheckCircle2
  if (props.copy.kind === 'misconfigured' || props.copy.kind === 'decoder_missing') return Settings2
  if (props.copy.kind === 'disabled' || props.copy.kind === 'unauthorized') return ShieldOff
  return SearchX
})
</script>

<template>
  <section
    class="market-state-panel"
    :class="`is-${error ? 'error' : copy.kind}`"
    :role="error ? 'alert' : 'status'"
    aria-live="polite"
  >
    <span class="market-state-icon"><component :is="icon" :size="25" aria-hidden="true" /></span>
    <span class="eyebrow">{{ error ? 'MARKET UNAVAILABLE' : copy.kind === 'ready' ? 'MARKET READY' : 'PROVIDER STATUS' }}</span>
    <h2>{{ error?.title || copy.title }}</h2>
    <p>{{ error?.body || copy.body }}</p>
    <p v-if="!error && copy.action" class="market-state-action">{{ copy.action }}</p>
    <p v-if="!error && search" class="market-state-query">Search: “{{ search }}”</p>
    <button
      v-if="error"
      type="button"
      class="button secondary"
      :disabled="busy || !!retryLabel"
      @click="$emit('retry')"
    >
      <RefreshCw :size="17" :class="{ 'market-spin': busy }" aria-hidden="true" />
      {{ retryLabel || (busy ? 'Trying again…' : 'Try again') }}
    </button>
    <button v-else-if="search" type="button" class="button secondary" @click="$emit('clear')">
      Clear search
    </button>
  </section>
</template>
