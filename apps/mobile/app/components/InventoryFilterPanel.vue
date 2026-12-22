<script setup lang="ts">
import type { InventoryFilters } from '../utils/inventory'

const filters = defineModel<InventoryFilters>({ required: true })
defineProps<{ rarities: string[]; exteriors: string[] }>()

function set<K extends keyof InventoryFilters>(key: K, value: InventoryFilters[K]) {
  filters.value = { ...filters.value, [key]: value }
}
const flags = [
  { key: 'tradable', label: 'Tradable' },
  { key: 'marketable', label: 'Marketable' },
] as const
const badges = [
  { key: 'statTrak', label: 'StatTrak™ only' },
  { key: 'souvenir', label: 'Souvenir only' },
] as const
const chosen = (event: Event) => (event.target as HTMLSelectElement).value
</script>
<template>
  <div id="inventory-filters" class="inventory-filters panel">
    <label>
      Rarity
      <select :value="filters.rarity" @change="set('rarity', chosen($event))">
        <option value="">Any</option>
        <option v-for="name in rarities" :key="name">{{ name }}</option>
      </select>
    </label>
    <label>
      Exterior
      <select :value="filters.exterior" @change="set('exterior', chosen($event))">
        <option value="">Any</option>
        <option v-for="name in exteriors" :key="name">{{ name }}</option>
      </select>
    </label>
    <label v-for="flag in flags" :key="flag.key">
      {{ flag.label }}
      <select
        :value="filters[flag.key]"
        @change="set(flag.key, chosen($event) as '' | 'yes' | 'no')"
      >
        <option value="">Any</option>
        <option value="yes">Yes</option>
        <option value="no">No</option>
      </select>
    </label>
    <label v-for="badge in badges" :key="badge.key" class="inventory-check">
      <input
        type="checkbox"
        :checked="filters[badge.key]"
        @change="set(badge.key, ($event.target as HTMLInputElement).checked)"
      />
      {{ badge.label }}
    </label>
  </div>
</template>
