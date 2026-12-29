<script setup lang="ts">
import { ExternalLink, X } from 'lucide-vue-next'
import type {
  MarketPricePoint,
  MarketSalesHistory,
  MarketSalesPeriod,
} from '../../../../packages/types'
import {
  displaySkinName,
  formatMinorUnits,
  formatMarketTimestamp,
  formatQuantity,
  phaseLabel,
  safeMarketUrl,
  skinKeyParts,
  wearLabel,
  type MarketErrorCopy,
} from '../utils/market'

const props = defineProps<{
  skinKey: string
  point: MarketPricePoint | null
  detail: MarketPricePoint | null
  sales: MarketSalesHistory | null
  variants: MarketPricePoint[]
  loading: boolean
  salesLoading: boolean
  error: MarketErrorCopy | null
  salesError: MarketErrorCopy | null
  retryLabel?: string
}>()
const emit = defineEmits<{
  close: []
  select: [point: MarketPricePoint]
  retry: []
}>()
const dialog = ref<HTMLDialogElement | null>(null)
const closing = ref(false)
let closeTimer: ReturnType<typeof setTimeout> | undefined

const shown = computed(() => props.detail ?? props.point)
const keyParts = computed(() => skinKeyParts(props.skinKey))
const name = computed(() => {
  if (shown.value) return displaySkinName(shown.value)
  return keyParts.value.variant
    ? `${keyParts.value.name} · ${phaseLabel(keyParts.value.variant)}`
    : keyParts.value.name || props.skinKey
})
const currency = computed(() => shown.value?.currency ?? '')
const ambiguous = computed(() => shown.value?.variantAmbiguous === true)
const itemUrl = computed(() => safeMarketUrl(shown.value?.itemPage ?? null, 'item'))
const marketUrl = computed(() => safeMarketUrl(shown.value?.marketPage ?? null, 'market'))
const status = computed(() => shown.value?.status ?? 'unavailable')
const periods = computed(() => {
  const history = props.sales
  return [
    { label: '24 hours', value: history?.last24Hours ?? null },
    { label: '7 days', value: history?.last7Days ?? null },
    { label: '30 days', value: history?.last30Days ?? null },
    { label: '90 days', value: history?.last90Days ?? null },
  ] as { label: string; value: MarketSalesPeriod | null }[]
})

function money(minor: number | null): string {
  return formatMinorUnits(minor, currency.value)
}
function requestClose() {
  if (closing.value || !dialog.value) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    dialog.value.close()
    return
  }
  closing.value = true
  closeTimer = setTimeout(() => dialog.value?.close(), 200)
}
async function openExternal(event: MouseEvent, url: string | null) {
  if (!url) return
  try {
    const [{ Capacitor }, { Browser }] = await Promise.all([
      import('@capacitor/core'),
      import('@capacitor/browser'),
    ])
    if (Capacitor.isNativePlatform()) {
      event.preventDefault()
      await Browser.open({ url })
    }
  } catch {
    // The validated anchor remains a working browser fallback.
  }
}

onMounted(() => {
  dialog.value?.showModal()
  document.body.style.overflow = 'hidden'
})
onUnmounted(() => {
  clearTimeout(closeTimer)
  document.body.style.overflow = ''
})
</script>

<template>
  <dialog
    ref="dialog"
    class="market-sheet market-details-sheet"
    :class="{ 'is-closing': closing }"
    aria-labelledby="market-details-title"
    @cancel.prevent="requestClose"
    @close="emit('close')"
    @click.self="requestClose"
  >
    <div class="market-sheet-body market-details-body">
      <header class="market-sheet-header market-details-header">
        <div>
          <span class="eyebrow">VERIFIED MARKET DETAIL</span>
          <h2 id="market-details-title">{{ name }}</h2>
        </div>
        <button type="button" class="icon-button" aria-label="Close market details" @click="requestClose">
          <X :size="20" aria-hidden="true" />
        </button>
      </header>

      <div v-if="!shown && (loading || salesLoading)" class="market-detail-loading" role="status">
        <span class="market-detail-stage-skeleton" aria-hidden="true" />
        <p>Loading the verified quote and rolling aggregates…</p>
      </div>
      <template v-else>
        <div class="market-detail-stage">
          <MarketSkinImage :src="shown?.imageUrl" :alt="name" :authorized="shown?.provider === 'cs2cap' && !!shown?.imageUrl" :allowed-hosts="['cdn.cs2c.app']" eager />
          <span v-if="shown && (shown.isStatTrak || shown.isSouvenir)" class="market-badges">
            <b v-if="shown.isStatTrak" class="stattrak">StatTrak™</b>
            <b v-if="shown.isSouvenir" class="souvenir">Souvenir</b>
          </span>
        </div>
        <div class="market-detail-subline">
          <span>{{ wearLabel(shown?.exterior ?? null) }}</span>
          <span v-if="shown?.variant || keyParts.variant">
            {{ shown?.variant || phaseLabel(keyParts.variant) }}
          </span>
          <span class="market-status" :class="status">
            {{ loading ? 'Refreshing…' : status === 'stale' ? 'Stale data' : status === 'unavailable' ? 'Unavailable' : 'Fresh data' }}
          </span>
        </div>

        <p v-if="error" class="market-inline-error" role="alert">
          <b>{{ error.title }}.</b> {{ error.body }}
          <button type="button" :disabled="!!retryLabel" @click="emit('retry')">{{ retryLabel || 'Retry quote' }}</button>
        </p>
        <p v-if="loading && shown" class="market-refresh-note" role="status">Refreshing this quote; the last loaded values remain visible.</p>

        <MarketVariantPicker
          v-if="variants.length || ambiguous"
          :variants="variants"
          :current-key="skinKey"
          :ambiguous="ambiguous"
          @select="emit('select', $event)"
        />

        <section v-if="shown" class="market-detail-prices" aria-labelledby="market-price-title">
          <div class="market-detail-section-heading">
            <h3 id="market-price-title">Listing prices</h3>
            <span>{{ currency }}</span>
          </div>
          <div v-if="!ambiguous" class="market-detail-price-grid">
            <MarketPrice :minor="shown.listingMinMinor" :currency="currency" :status="status" label="Listing minimum" />
            <MarketPrice :minor="shown.listingMedianMinor" :currency="currency" :status="status" label="Median listing" />
            <MarketPrice :minor="shown.suggestedPriceMinor" :currency="currency" :status="status" label="Suggested price" />
          </div>
          <MarketPrice v-else :minor="null" :currency="currency" :status="status" ambiguous label="Family quote" />
          <dl class="market-detail-facts">
            <div><dt>{{ shown.provider === 'cs2cap' ? 'Listings at or near lowest ask' : 'Quantity' }}</dt><dd>{{ formatQuantity(shown.quantity) }}</dd></div>
            <div><dt>Weapon</dt><dd>{{ shown.weapon || 'Not supplied' }}</dd></div>
            <div><dt>Exterior</dt><dd>{{ wearLabel(shown.exterior) }}</dd></div>
            <div><dt>Variant</dt><dd>{{ shown.variant || (keyParts.variant ? phaseLabel(keyParts.variant) : 'Not supplied') }}</dd></div>
          </dl>
        </section>

        <section class="market-sales" aria-labelledby="market-sales-title">
          <div class="market-detail-section-heading">
            <div><h3 id="market-sales-title">Rolling sales aggregates</h3><p>Aggregates only — not a historical price chart.</p></div>
            <span v-if="sales">{{ sales.provider }}</span>
          </div>
          <p v-if="salesError" class="market-inline-error" role="alert">
            <b>{{ salesError.title }}.</b> {{ salesError.body }}
            <button type="button" :disabled="!!retryLabel" @click="emit('retry')">{{ retryLabel || 'Retry sales' }}</button>
          </p>
          <div v-else-if="salesLoading" class="market-sales-skeleton" role="status" aria-label="Loading rolling sales aggregates">
            <i v-for="n in 4" :key="n" />
          </div>
          <p v-else-if="!sales || sales.status === 'unavailable'" class="market-sales-empty">Rolling sales are unavailable for this item.</p>
          <p v-else-if="sales.variantAmbiguous" class="market-sales-empty">
            Sales are variant-specific. Choose a verified variant before viewing aggregates; no family aggregate is substituted.
          </p>
          <div v-else class="market-sales-table-wrap">
            <table class="market-sales-table">
              <caption class="sr-only">Rolling sales aggregates for {{ name }}</caption>
              <thead><tr><th scope="col">Period</th><th scope="col">Min</th><th scope="col">Max</th><th scope="col">Avg</th><th scope="col">Median</th><th scope="col">Volume</th></tr></thead>
              <tbody>
                <tr v-for="period in periods" :key="period.label">
                  <th scope="row">{{ period.label }}</th>
                  <td>{{ money(period.value?.minMinor ?? null) }}</td>
                  <td>{{ money(period.value?.maxMinor ?? null) }}</td>
                  <td>{{ money(period.value?.avgMinor ?? null) }}</td>
                  <td>{{ money(period.value?.medianMinor ?? null) }}</td>
                  <td>{{ formatQuantity(period.value?.volume ?? null) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="sales?.fetchedAt" class="fine-print">Sales fetched {{ formatMarketTimestamp(sales.fetchedAt) }}.</p>
        </section>

        <dl class="market-detail-facts market-source-facts">
          <div><dt>Data source</dt><dd>{{ shown?.provider === 'cs2cap' ? 'Steam Community Market via CS2Cap' : shown?.provider || 'Not supplied' }}</dd></div>
          <div><dt>Source updated</dt><dd>{{ formatMarketTimestamp(shown?.sourceUpdatedAt ?? null) }}</dd></div>
          <div><dt>Quote fetched</dt><dd>{{ formatMarketTimestamp(shown?.fetchedAt ?? null) }}</dd></div>
          <div><dt>Availability</dt><dd>{{ status === 'unavailable' ? 'Unavailable' : status === 'stale' ? 'Stale' : 'Fresh' }}</dd></div>
        </dl>

        <div v-if="itemUrl || marketUrl" class="market-detail-links">
          <a v-if="itemUrl" :href="itemUrl" target="_blank" rel="noopener noreferrer" class="button secondary" @click="openExternal($event, itemUrl)">
            <ExternalLink :size="16" aria-hidden="true" /> Skinport item
          </a>
          <a v-if="marketUrl" :href="marketUrl" target="_blank" rel="noopener noreferrer" class="button secondary" @click="openExternal($event, marketUrl)">
            <ExternalLink :size="16" aria-hidden="true" /> {{ shown?.provider === 'cs2cap' ? 'Open in Steam Market' : 'Skinport market' }}
          </a>
        </div>
        <p class="market-detail-disclaimer fine-print">
          Prices and sales are read-only. No purchase, sale, watchlist or price alert is performed here.
        </p>
      </template>
    </div>
  </dialog>
</template>
