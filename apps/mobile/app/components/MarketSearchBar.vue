<script setup lang="ts">
import { Search, X } from 'lucide-vue-next'
import { MARKET_SEARCH_DEBOUNCE_MS, MARKET_MAX_SEARCH_LENGTH } from '../utils/market'

const props = withDefaults(defineProps<{ modelValue: string; disabled?: boolean }>(), {
  disabled: false,
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const input = ref(props.modelValue)
const composing = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined

function schedule() {
  clearTimeout(timer)
  if (composing.value || props.disabled) return
  timer = setTimeout(() => emit('update:modelValue', input.value), MARKET_SEARCH_DEBOUNCE_MS)
}
function onInput(event: Event) {
  input.value = (event.target as HTMLInputElement).value
  schedule()
}
function clear() {
  clearTimeout(timer)
  input.value = ''
  emit('update:modelValue', '')
}
watch(
  () => props.modelValue,
  (value) => {
    clearTimeout(timer)
    if (value !== input.value) input.value = value
  }
)
onUnmounted(() => clearTimeout(timer))
</script>

<template>
  <label class="market-search" :class="{ 'is-disabled': disabled }">
    <Search :size="19" aria-hidden="true" />
    <input
      v-model="input"
      type="search"
      aria-label="Search market catalog"
      placeholder="Search skins by name"
      autocomplete="off"
      autocapitalize="none"
      spellcheck="false"
      :maxlength="MARKET_MAX_SEARCH_LENGTH"
      :disabled="disabled"
      @input="onInput"
      @compositionstart="composing = true"
      @compositionend="composing = false; schedule()"
      @keydown.esc.prevent="clear"
    />
    <button
      v-if="input"
      type="button"
      class="market-search-clear"
      aria-label="Clear market search"
      :disabled="disabled"
      @click="clear"
    >
      <X :size="18" aria-hidden="true" />
    </button>
  </label>
</template>
