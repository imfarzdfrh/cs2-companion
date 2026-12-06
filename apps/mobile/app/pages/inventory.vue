<script setup lang="ts">
import { Heart } from 'lucide-vue-next'
import type { CatalogItem } from '../../../../packages/types'
import { demoCatalog } from '../utils/demo'
const session = useSession()
const query = ref('')
const onlyFavorites = ref(false)
const category = ref('All')
const busy = ref(false)
const actionError = ref('')
function localFavorites(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem('cs2-v2-favorites') || '[]')
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === 'string' && demoCatalog.some(item => item.id === id)) : []
  } catch { return [] }
}
const { data, pending, error, reload } = useResource(async signal => session.state === 'demo'
  ? { items: demoCatalog, favorites: localFavorites() }
  : { items: await session.api<CatalogItem[]>('/catalog', { signal }), favorites: await session.api<string[]>('/favorites', { signal }) })
const favorites = ref<string[]>([])
watch(data, value => { favorites.value = value?.favorites ?? [] })
const filtered = computed(() => (data.value?.items ?? []).filter(item =>
  (!onlyFavorites.value || favorites.value.includes(item.id)) && (category.value === 'All' || item.weapon === category.value) && (item.name + ' ' + item.weapon).toLowerCase().includes(query.value.toLowerCase())))
async function toggle(id: string) {
  if (busy.value) return
  busy.value = true
  actionError.value = ''
  const exists = favorites.value.includes(id)
  try {
    if (session.state === 'live') await session.api('/favorites/' + encodeURIComponent(id), { method: exists ? 'DELETE' : 'PUT' })
    const next = exists ? favorites.value.filter(value => value !== id) : [...favorites.value, id]
    if (session.state === 'demo') localStorage.setItem('cs2-v2-favorites', JSON.stringify(next))
    favorites.value = next
  } catch (cause) { actionError.value = (cause as Error).message }
  finally { busy.value = false }
}
</script>
<template>
  <section class="stack page-stack">
    <div class="page-intro"><span class="eyebrow">CS2 skins</span><h1>Catalog</h1></div>
    <p class="muted">Curated CS2 skins with original game renders. Not your personal inventory or live market prices.</p>
    <label>Search catalog<input v-model="query" placeholder="Name or weapon" /></label>
    <div class="segmented" role="group" aria-label="Weapon category"><button v-for="kind in ['All', 'Rifle', 'Sniper']" :key="kind" :aria-pressed="category === kind" @click="category = kind">{{ kind }}</button></div><label class="row">Favorites only<input v-model="onlyFavorites" type="checkbox" /></label>
    <p v-if="actionError" class="error" role="alert">{{ actionError }}</p>
    <ResourceState :pending="pending" :error="error" @retry="reload">
      <TransitionGroup tag="div" name="skin-card" class="catalog-grid motion-stagger">
        <div v-for="item in filtered" :key="item.id" class="panel catalog-card"><img :src="item.image" :alt="item.name + ' skin'" class="catalog-image" decoding="async" /><h2>{{ item.name }}</h2><small>{{ item.weapon }}</small><button class="favorite-button" :disabled="busy" :aria-pressed="favorites.includes(item.id)" @click="toggle(item.id)"><Heart :size="16" aria-hidden="true" :class="{ 'favorite-heart-on': favorites.includes(item.id) }" />{{ favorites.includes(item.id) ? 'Remove favorite' : 'Add favorite' }}</button></div>
        
      </TransitionGroup><p v-if="!filtered.length" class="empty">No matching items.</p>
    </ResourceState>
  </section>
</template>
