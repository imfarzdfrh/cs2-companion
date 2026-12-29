<script setup lang="ts">
import { X } from 'lucide-vue-next'
import type { MarketSort } from '../utils/market'

const props = defineProps<{ sort: MarketSort }>()
const emit = defineEmits<{ close: []; apply: [sort: MarketSort] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const draft = ref<MarketSort>(props.sort)
const closing = ref(false)
let closeTimer: ReturnType<typeof setTimeout> | undefined

const options: { value: MarketSort; label: string; detail: string }[] = [
  { value: 'default', label: 'Catalog order', detail: 'Server order of loaded pages' },
  { value: 'price-asc', label: 'Price: low to high', detail: 'Listing minimum; missing prices last' },
  { value: 'price-desc', label: 'Price: high to low', detail: 'Listing minimum; missing prices last' },
  { value: 'name-asc', label: 'Name: A–Z', detail: 'Loaded results only' },
  { value: 'name-desc', label: 'Name: Z–A', detail: 'Loaded results only' },
  { value: 'quantity-asc', label: 'Quantity: low to high', detail: 'Missing quantities last' },
  { value: 'quantity-desc', label: 'Quantity: high to low', detail: 'Missing quantities last' },
]

function requestClose() {
  if (closing.value || !dialog.value) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    dialog.value.close()
    return
  }
  closing.value = true
  closeTimer = setTimeout(() => dialog.value?.close(), 160)
}
function apply() {
  emit('apply', draft.value)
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
    id="market-sort-sheet"
    ref="dialog"
    class="market-sheet market-sort-sheet"
    :class="{ 'is-closing': closing }"
    aria-labelledby="market-sort-title"
    @cancel.prevent="requestClose"
    @close="emit('close')"
    @click.self="requestClose"
  >
    <div class="market-sheet-body">
      <header class="market-sheet-header">
        <div><span class="eyebrow">LOADED RESULTS</span><h2 id="market-sort-title">Sort market</h2></div>
        <button type="button" class="icon-button" aria-label="Close market sorting" @click="requestClose">
          <X :size="20" aria-hidden="true" />
        </button>
      </header>
      <fieldset class="market-sort-options">
        <legend class="sr-only">Sort loaded market results</legend>
        <label v-for="option in options" :key="option.value" class="market-sort-option">
          <input v-model="draft" type="radio" name="market-sort" :value="option.value" />
          <span><b>{{ option.label }}</b><small>{{ option.detail }}</small></span>
        </label>
      </fieldset>
      <p class="market-sheet-note">
        Sorting is local to loaded pages. It does not reorder the complete catalog or change server pagination.
      </p>
      <footer class="market-sheet-footer">
        <button type="button" class="button secondary" @click="requestClose">Cancel</button>
        <button type="button" class="button primary" @click="apply">Apply sorting</button>
      </footer>
    </div>
  </dialog>
</template>
