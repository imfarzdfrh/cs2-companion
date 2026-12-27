<script setup lang="ts">
import { X } from 'lucide-vue-next'
import type { InventoryFilters } from '../utils/inventory'

// Filters live in a bottom sheet (Phase 02.1): the weapon cards stay the
// visual focus and the panel no longer pushes the list down on small
// screens. A native modal dialog gives focus trap, Escape dismissal,
// inert background and focus return to the Filters button for free.
const filters = defineModel<InventoryFilters>({ required: true })
defineProps<{ rarities: string[]; exteriors: string[] }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement | null>(null)

onMounted(() => {
  dialog.value?.showModal()
  document.body.style.overflow = 'hidden'
})
onUnmounted(() => {
  document.body.style.overflow = ''
})
</script>
<template>
  <dialog
    id="inventory-filters-sheet"
    ref="dialog"
    class="inventory-filter-sheet"
    aria-labelledby="inventory-filters-title"
    @close="emit('close')"
    @click.self="dialog?.close()"
  >
    <div class="inventory-filter-sheet-body">
      <header>
        <h2 id="inventory-filters-title">Filters</h2>
        <button
          type="button"
          class="icon-button"
          aria-label="Close filters"
          @click="dialog?.close()"
        >
          <X :size="20" />
        </button>
      </header>
      <InventoryFilterPanel v-model="filters" :rarities="rarities" :exteriors="exteriors" />
      <footer>
        <button type="button" class="button primary" @click="dialog?.close()">Done</button>
      </footer>
    </div>
  </dialog>
</template>
