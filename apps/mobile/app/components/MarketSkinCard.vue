<script setup lang="ts">
import { Clock3 } from 'lucide-vue-next'
import type { MarketPricePoint } from '../../../../packages/types'
import {
  displaySkinName,
  formatMarketAge,
  formatQuantity,
  marketPriceMinor,
  phaseLabel,
  skinKeyParts,
  variantFlags,
} from '../utils/market'

const props = withDefaults(defineProps<{ point: MarketPricePoint; view?: 'grid' | 'list' }>(), {
  view: 'grid',
})
defineEmits<{ open: [] }>()

const rarity = computed(() => /^#[0-9a-f]{6}$/i.test(props.point.rarityColor ?? '') ? props.point.rarityColor : null)
const name = computed(() => displaySkinName(props.point))
const flags = computed(() => variantFlags(props.point))
const price = computed(() => marketPriceMinor(props.point))
const parts = computed(() => skinKeyParts(props.point.skinKey))
const variant = computed(() => props.point.variant || phaseLabel(parts.value.variant))
const hasVariant = computed(() => !!(props.point.variant || parts.value.variant))
const metadata = computed(() =>
  [props.point.weapon, props.point.exterior].filter((value): value is string => !!value).join(' · ')
)
const statusLabel = computed(() =>
  props.point.status === 'stale'
    ? `Stale · ${formatMarketAge(props.point.fetchedAt ?? props.point.sourceUpdatedAt)}`
    : props.point.status === 'unavailable'
      ? 'Unavailable'
      : 'Fresh'
)
const availability = computed(() =>
  price.value === null
    ? 'No listing price'
    : props.point.status === 'unavailable'
      ? 'Unavailable'
      : 'Listing available'
)
</script>

<template>
  <button
    type="button"
    class="market-card"
    :class="view === 'list' ? 'is-list' : 'is-grid'"
    aria-haspopup="dialog"
    @click="$emit('open')"
  >
    <span class="market-card-stage" :style="rarity ? { '--market-rarity': rarity } : undefined">
      <MarketSkinImage :src="point.imageUrl" :alt="name" :authorized="point.provider === 'cs2cap' && !!point.imageUrl" :allowed-hosts="['cdn.cs2c.app']" />
      <span v-if="flags.statTrak || flags.souvenir" class="market-badges">
        <b v-if="flags.statTrak" class="stattrak">StatTrak™</b>
        <b v-if="flags.souvenir" class="souvenir">Souvenir</b>
      </span>
      <span v-if="point.quantity !== null" class="market-quantity">
        <span aria-hidden="true">×</span><span class="sr-only">Quantity </span>{{ formatQuantity(point.quantity) }}
      </span>
    </span>
    <span class="market-card-copy">
      <span class="market-card-kicker">{{ metadata || 'Verified market metadata' }}</span>
      <strong class="market-card-name">{{ name }}</strong>
      <span v-if="hasVariant" class="market-card-variant">{{ variant }}</span>
      <MarketPrice
        :minor="price"
        :currency="point.currency"
        :status="point.status"
        :ambiguous="point.variantAmbiguous"
      />
      <span class="market-card-footer">
        <span class="market-availability" :class="{ unavailable: point.status === 'unavailable' }">
          {{ availability }}
        </span>
        <span class="market-status" :class="point.status">
          <Clock3 v-if="point.status === 'stale'" :size="13" aria-hidden="true" />
          {{ statusLabel }}
        </span>
      </span>
    </span>
  </button>
</template>
