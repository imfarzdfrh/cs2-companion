<script setup lang="ts">
import { Search, Heart, Box, ChevronRight, X } from 'lucide-vue-next'
import type { CatalogItem } from '../../../../packages/types'
import { inertOutside, trapTab } from '../utils/modal'
const store = useCompanion(),
  items = ref<CatalogItem[]>([]),
  selected = ref<CatalogItem | null>(null),
  tab = ref('Skins'),
  query = ref(''),
  category = ref('All'),
  error = ref(''),
  loading = ref(true),
  preview = ref(false)
async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await store.catalog()
    selected.value = items.value[0] || null
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
}
const filtered = computed(() =>
  items.value.filter(
    (i) =>
      (tab.value !== 'Favorites' || store.favorites.includes(i.id)) &&
      (category.value === 'All' || i.weapon === category.value) &&
      (i.name + ' ' + i.weapon).toLowerCase().includes(query.value.toLowerCase())
  )
)
// Preview dialog: focus moves in, stays in, and returns to the button that
// opened it; the rest of the app is inert while it is open.
const backdrop = ref<HTMLElement>()
const dialog = ref<HTMLElement>()
const closeButton = ref<HTMLButtonElement>()
let returnFocus: HTMLElement | null = null
let releaseBackground: (() => void) | undefined
function openPreview(event: MouseEvent) {
  // Not document.activeElement: Safari does not focus a clicked button.
  returnFocus = event.currentTarget as HTMLElement
  preview.value = true
}
function onPreviewKeydown(event: KeyboardEvent) {
  if (!preview.value) return
  if (event.key === 'Escape') preview.value = false
  else trapTab(event, dialog.value)
}
watch(preview, async (open) => {
  document.body.style.overflow = open ? 'hidden' : ''
  if (open) {
    await nextTick()
    if (!preview.value || !backdrop.value) return
    releaseBackground = inertOutside(backdrop.value)
    closeButton.value?.focus()
  } else {
    releaseBackground?.()
    returnFocus?.focus()
  }
})
onMounted(() => {
  void load()
  window.addEventListener('keydown', onPreviewKeydown)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onPreviewKeydown)
  releaseBackground?.()
  document.body.style.overflow = ''
})
</script>
<template>
  <section class="page inventory">
    <div class="section-title">
      <h1>Inventory <Box class="gold" :size="23" /></h1>
      <span class="pill">CATALOG</span>
    </div>
    <div class="segmented">
      <button
        v-for="t in ['Skins', 'Loadouts', 'Favorites']"
        :key="t"
        :class="{ active: tab === t }"
        :aria-pressed="tab === t"
        @click="tab = t"
      >
        {{ t }}
      </button>
    </div>
    <p class="fine-print">Curated CS2 skins · not your Steam inventory</p>
    <div v-if="tab === 'Loadouts'" class="panel empty">
      <Box :size="36" />
      <h2>Your loadout, coming later</h2>
      <p>Steam inventory ownership and loadout synchronization are not connected.</p>
    </div>
    <AsyncState v-else :loading="loading" :error="error" @retry="load"
      ><template v-if="selected"
        ><div class="skin-showcase">
          <div class="skin-topline">
            <span class="eyebrow">CS2 SKIN COLLECTION</span
            ><button
              class="icon-button"
              :aria-label="
                !store.favoritesReady ? 'Toggle favorite' : store.favorites.includes(selected.id) ? 'Remove favorite' : 'Add favorite'
              "
              @click="store.toggleFavorite(selected.id)"
            >
              <Heart
                :size="21"
                :fill="store.favorites.includes(selected.id) ? 'currentColor' : 'none'"
              />
            </button>
          </div>
          <img :src="selected.image" :alt="selected.name + ' skin render'" />
          <div>
            <span class="eyebrow">{{ selected.weapon }}</span>
            <h2>{{ selected.name }}</h2>
            <p>Game render · Not an owned item</p>
          </div>
        </div>
        <div class="skin-thumbnails">
          <button
            v-for="item in items"
            :key="item.id"
            :class="{ active: selected.id === item.id }"
            :aria-pressed="selected.id === item.id"
            :aria-label="item.name"
            @click="selected = item"
          >
            <img :src="item.image" :alt="item.name" />
          </button>
        </div>
        <button class="button secondary" @click="openPreview">
          <Box :size="18" /> View skin render <ChevronRight :size="16" />
        </button>
        <div class="panel price-panel">
          <div>
            <small>Market price</small>
            <h2>Not available</h2>
          </div>
          <span class="pill">NO PRICE SOURCE</span>
        </div></template
      ><label class="search"
        ><Search :size="18" /><input
          v-model="query"
          aria-label="Search catalog"
          placeholder="Find a skin…" /></label
      ><select v-model="category" aria-label="Weapon category">
        <option>All</option>
        <option>Rifle</option>
        <option>Sniper</option></select
      ><button v-for="item in filtered" :key="item.id" class="catalog-row" @click="selected = item">
        <img :src="item.image" alt="" /><span
          ><b>{{ item.name }}</b
          ><small>{{ item.weapon }} · {{ item.rarity }}</small></span
        ><Heart v-if="store.favorites.includes(item.id)" :size="16" /><ChevronRight
          v-else
          :size="16"
        />
      </button>
      <p v-if="!filtered.length" class="empty">
        No items here yet. Add a favorite or change the filter.
      </p></AsyncState
    >
    <div
      v-if="preview && selected"
      ref="backdrop"
      class="modal-backdrop"
      @click.self="preview = false"
    >
      <section
        ref="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="preview-title"
        class="modal"
      >
        <button
          ref="closeButton"
          class="icon-button"
          aria-label="Close preview"
          @click="preview = false"
        >
          <X :size="20" aria-hidden="true" />
        </button>
        <h2 id="preview-title">{{ selected.name }}</h2>
        <img :src="selected.image" :alt="selected.name" />
        <p>This is a representative 2D game render, not your personal item. No 3D model is available.</p>
        <button class="button primary" @click="preview = false">Done</button>
      </section>
    </div>
  </section>
</template>
