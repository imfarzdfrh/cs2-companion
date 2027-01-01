<script setup lang="ts">
import type { MarketPricePoint } from '../../../../packages/types'
import { phaseLabel, skinKeyParts } from '../utils/market'

defineProps<{ variants: MarketPricePoint[]; currentKey: string; ambiguous?: boolean }>()
defineEmits<{ select: [point: MarketPricePoint] }>()

function label(point: MarketPricePoint): string {
  return point.variant || phaseLabel(skinKeyParts(point.skinKey).variant)
}
</script>

<template>
  <section class="market-variant-picker" aria-labelledby="market-variant-title">
    <div>
      <span class="eyebrow">VERIFIED VARIANTS</span>
      <h3 id="market-variant-title">Choose a variant</h3>
    </div>
    <p v-if="ambiguous" class="market-variant-warning">
      This family has variant-specific pricing. No generic price is assigned to a phase.
    </p>
    <div v-if="variants.length" class="market-variant-chips" role="group" aria-label="Available verified variants">
      <button
        v-for="point in variants"
        :key="point.skinKey"
        type="button"
        :aria-pressed="point.skinKey === currentKey"
        @click="$emit('select', point)"
      >
        {{ label(point) }}
      </button>
    </div>
    <p v-else class="market-variant-empty">
      No verified sibling variants are loaded. Choose a catalog result or search for the exact variant; no phase is guessed.
    </p>
  </section>
</template>
