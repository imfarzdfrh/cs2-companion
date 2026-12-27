<script setup lang="ts">
import { ExternalLink, Eye, X } from 'lucide-vue-next'
import {
  CATEGORY_LABELS,
  safeInspectLink,
  safeSteamUrl,
  type InventoryEntry,
} from '../utils/inventory'

// A native modal dialog: the browser traps focus, makes the page behind it
// inert, closes on Escape and gives focus back to the card.
const props = defineProps<{ entry: InventoryEntry }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement | null>(null)
const item = computed(() => props.entry.item)
const market = computed(() => safeSteamUrl(item.value.marketUrl, 'market'))
const inspect = computed(() => safeInspectLink(item.value.inspectLink))

const yesNo = (value: boolean | null) => (value === null ? null : value ? 'Yes' : 'No')
const facts = computed(() => {
  const { value } = item
  const rows: [label: string, value: string | number | null][] = [
    ['Category', CATEGORY_LABELS[value.category]],
    ['Type', value.itemType],
    ['Weapon', value.weaponType],
    ['Rarity', value.rarity],
    ['Exterior', value.exterior],
    ['Wear rating', value.wearRating],
    ['Pattern template', value.patternTemplate],
    ['StatTrak™', yesNo(value.statTrak)],
    ['Souvenir', yesNo(value.souvenir)],
    ['Tradable', yesNo(value.tradable)],
    ['Marketable', yesNo(value.marketable)],
    ['Quantity', props.entry.quantity],
    ['Market name', value.marketHashName],
    [props.entry.assetIds.length > 1 ? 'Asset IDs' : 'Asset ID', props.entry.assetIds.join(', ')],
    ['Class ID', value.classId],
    ['Instance ID', value.instanceId],
  ]
  return rows.filter((row): row is [string, string | number] => row[1] !== null)
})
const tags = computed(() => item.value.tags.filter((tag) => tag.name))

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
    ref="dialog"
    class="inventory-sheet"
    aria-labelledby="inventory-sheet-title"
    :style="item.rarityColor ? { '--rarity': item.rarityColor } : undefined"
    @close="emit('close')"
    @click.self="dialog?.close()"
  >
    <div class="inventory-sheet-body">
      <header>
        <h2 id="inventory-sheet-title">{{ item.name ?? 'Unknown item' }}</h2>
        <button type="button" class="icon-button" aria-label="Close details" @click="dialog?.close()">
          <X :size="20" />
        </button>
      </header>
      <InventoryImage :src="item.imageUrlLarge ?? item.imageUrl" :alt="item.name ?? ''" eager />
      <p v-if="item.name === null" class="inventory-note">
        Steam lists this item but sent no description for it. A refresh may fix this.
      </p>
      <div v-if="market || inspect" class="inventory-actions">
        <a v-if="market" class="button primary" :href="market" target="_blank" rel="noopener noreferrer">
          <ExternalLink :size="16" /> Steam Market
        </a>
        <a v-if="inspect" class="button secondary" :href="inspect"><Eye :size="16" /> Inspect in game</a>
      </div>
      <p v-if="inspect" class="fine-print">
        Inspect works on a computer with Steam and CS2 installed. A phone browser can’t open it.
      </p>
      <dl>
        <div v-for="[label, value] in facts" :key="label">
          <dt>{{ label }}</dt>
          <dd>{{ value }}</dd>
        </div>
      </dl>
      <section v-if="item.descriptions.length">
        <h3>Description</h3>
        <p
          v-for="(line, index) in item.descriptions"
          :key="index"
          class="inventory-description"
        >{{ line.text }}</p>
      </section>
      <section v-if="tags.length">
        <h3>Steam tags</h3>
        <ul class="inventory-tags">
          <li v-for="(tag, index) in tags" :key="index">
            <small>{{ tag.categoryName ?? tag.category }}</small> {{ tag.name }}
          </li>
        </ul>
      </section>
    </div>
  </dialog>
</template>
