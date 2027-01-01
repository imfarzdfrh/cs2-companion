<script setup lang="ts">
import type { MarketPriceStatus } from '../../../../packages/types'
import { formatMinorUnits } from '../utils/market'

const props = withDefaults(
  defineProps<{
    minor: number | null
    currency: string
    status?: MarketPriceStatus
    label?: string
    ambiguous?: boolean
  }>(),
  { status: 'fresh', label: 'Listing from', ambiguous: false }
)

const formatted = computed(() => formatMinorUnits(props.minor, props.currency))
const hasPrice = computed(() => !props.ambiguous && props.minor !== null && formatted.value !== '—')
const note = computed(() => {
  if (props.ambiguous) return 'Choose a verified variant'
  if (!hasPrice.value) return props.status === 'unavailable' ? 'Price unavailable' : 'No listing price'
  return ''
})
</script>

<template>
  <span class="market-price" :class="{ 'is-unavailable': !hasPrice }">
    <small class="market-price-label">{{ label }} · {{ currency }}</small>
    <strong>{{ formatted }}</strong>
    <small v-if="note" class="market-price-note">{{ note }}</small>
  </span>
</template>
