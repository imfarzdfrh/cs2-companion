<script setup lang="ts">
import { CATEGORY_LABELS, type InventoryEntry } from '../utils/inventory'

const props = defineProps<{ entry: InventoryEntry; view?: 'grid' | 'list' }>()
defineEmits<{ open: [] }>()
const item = computed(() => props.entry.item)
const name = computed(() => item.value.name ?? 'Unknown item')
// "StatTrak™" is shown as a badge, so the name keeps its room for the skin.
const shortName = computed(() => name.value.replace('StatTrak™ ', ''))
const kind = computed(
  () => item.value.exterior ?? item.value.itemType ?? CATEGORY_LABELS[item.value.category]
)
</script>
<template>
  <button
    type="button"
    class="inventory-card"
    :class="view === 'list' ? 'is-list' : 'is-grid'"
    :style="item.rarityColor ? { '--rarity': item.rarityColor } : undefined"
    aria-haspopup="dialog"
    @click="$emit('open')"
  >
    <span class="inventory-card-image">
      <span class="inventory-card-stage" aria-hidden="true" />
      <InventoryImage :src="item.imageUrl" alt="" />
      <span class="inventory-badges">
        <b v-if="item.statTrak" class="stattrak">StatTrak™</b>
        <b v-if="item.souvenir" class="souvenir">Souvenir</b>
      </span>
      <b v-if="entry.quantity > 1" class="inventory-quantity">
        <span aria-hidden="true">×</span><span class="sr-only">Quantity </span>{{ entry.quantity }}
      </b>
    </span>
    <span class="inventory-card-copy">
      <strong>{{ shortName }}</strong>
      <small>{{ kind }}</small>
      <small v-if="item.rarity" class="inventory-rarity">{{ item.rarity }}</small>
    </span>
  </button>
</template>
