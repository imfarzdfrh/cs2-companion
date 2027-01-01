<script setup lang="ts">
import { X } from 'lucide-vue-next'
import {
  defaultMarketFilters,
  parseMinorInput,
  type MarketFilters,
} from '../utils/market'

const props = defineProps<{
  filters: MarketFilters
  weapons: string[]
  exteriors: string[]
}>()
const emit = defineEmits<{ close: []; apply: [filters: MarketFilters] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const draft = ref<MarketFilters>({ ...props.filters })
const minText = ref(props.filters.minPriceMinor?.toString() ?? '')
const maxText = ref(props.filters.maxPriceMinor?.toString() ?? '')
const rangeError = ref('')
const closing = ref(false)
let closeTimer: ReturnType<typeof setTimeout> | undefined

const weapons = computed(() =>
  [...new Set([...props.weapons, ...(draft.value.weapon ? [draft.value.weapon] : [])])].sort()
)
const exteriors = computed(() =>
  [...new Set([...props.exteriors, ...(draft.value.exterior ? [draft.value.exterior] : [])])].sort()
)

function set<K extends keyof MarketFilters>(key: K, value: MarketFilters[K]) {
  draft.value = { ...draft.value, [key]: value }
  rangeError.value = ''
}
function chosen(event: Event): string {
  return (event.target as HTMLSelectElement).value
}
function requestClose() {
  if (closing.value || !dialog.value) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    dialog.value.close()
    return
  }
  closing.value = true
  closeTimer = setTimeout(() => dialog.value?.close(), 160)
}
function reset() {
  draft.value = { ...defaultMarketFilters(), search: props.filters.search }
  minText.value = ''
  maxText.value = ''
  rangeError.value = ''
}
function apply() {
  const min = parseMinorInput(minText.value)
  const max = parseMinorInput(maxText.value)
  if (Number.isNaN(min) || Number.isNaN(max)) {
    rangeError.value = 'Use whole minor units only, for example 1250 for 12.50.'
    return
  }
  if (min !== null && max !== null && min > max) {
    rangeError.value = 'Minimum price cannot be greater than maximum price.'
    return
  }
  const next = { ...draft.value, minPriceMinor: min, maxPriceMinor: max }
  emit('apply', next)
  requestClose()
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
    id="market-filters-sheet"
    ref="dialog"
    class="market-sheet market-filter-sheet"
    :class="{ 'is-closing': closing }"
    aria-labelledby="market-filters-title"
    @cancel.prevent="requestClose"
    @close="emit('close')"
    @click.self="requestClose"
  >
    <div class="market-sheet-body">
      <header class="market-sheet-header">
        <div><span class="eyebrow">LOADED RESULTS</span><h2 id="market-filters-title">Filter market</h2></div>
        <button type="button" class="icon-button" aria-label="Close market filters" @click="requestClose">
          <X :size="20" aria-hidden="true" />
        </button>
      </header>
      <div class="market-filter-fields">
        <label>
          Weapon <span class="market-field-hint">verified metadata</span>
          <select :value="draft.weapon" @change="set('weapon', chosen($event))">
            <option value="">All weapons</option>
            <option v-for="weapon in weapons" :key="weapon" :value="weapon">{{ weapon }}</option>
          </select>
        </label>
        <label>
          Exterior
          <select :value="draft.exterior" @change="set('exterior', chosen($event))">
            <option value="">Any exterior</option>
            <option v-for="exterior in exteriors" :key="exterior" :value="exterior">{{ exterior }}</option>
          </select>
        </label>
        <label class="market-check">
          <input
            type="checkbox"
            :checked="draft.statTrak"
            @change="set('statTrak', ($event.target as HTMLInputElement).checked)"
          />
          <span>StatTrak™ only</span>
        </label>
        <label class="market-check">
          <input
            type="checkbox"
            :checked="draft.souvenir"
            @change="set('souvenir', ($event.target as HTMLInputElement).checked)"
          />
          <span>Souvenir only</span>
        </label>
        <fieldset class="market-price-range">
          <legend>Listing price range <span>integer minor units</span></legend>
          <div class="market-price-range-inputs">
            <label>
              Minimum
              <input
                v-model="minText"
                type="number"
                min="0"
                step="1"
                inputmode="numeric"
                placeholder="No minimum"
                aria-label="Minimum market price in minor units"
              />
            </label>
            <label>
              Maximum
              <input
                v-model="maxText"
                type="number"
                min="0"
                step="1"
                inputmode="numeric"
                placeholder="No maximum"
                aria-label="Maximum market price in minor units"
              />
            </label>
          </div>
          <p class="fine-print">For example, 1250 means 12.50 in the displayed currency.</p>
          <p v-if="rangeError" class="market-field-error" role="alert">{{ rangeError }}</p>
        </fieldset>
      </div>
      <p class="market-sheet-note">
        Filters use only verified fields from loaded results. Rarity and comprehensive category filters are not available in this contract.
      </p>
      <footer class="market-sheet-footer">
        <button type="button" class="button secondary" @click="reset">Reset</button>
        <button type="button" class="button primary" @click="apply">Apply filters</button>
      </footer>
    </div>
  </dialog>
</template>
