<script setup lang="ts">
import { ChevronRight, TriangleAlert } from 'lucide-vue-next'

type Variant = 'list' | 'history' | 'rating' | 'stats' | 'detail' | 'block'

const props = withDefaults(
  defineProps<{ loading?: boolean; error?: string; title?: string; variant?: Variant }>(),
  { error: '', title: 'Couldn’t load this data', variant: 'list' }
)
defineEmits<{ retry: [] }>()

// Placeholder blocks mirror the layout that replaces them, so content doesn't jump.
const shapes: Record<Variant, string[]> = {
  rating: ['sk-rating', 'sk-heading', 'sk-board'],
  list: ['sk-heading', 'sk-row', 'sk-row', 'sk-row'],
  history: ['sk-record', 'sk-heading', 'sk-row', 'sk-row', 'sk-row'],
  stats: ['sk-rating', 'sk-chart', 'sk-block'],
  detail: ['sk-hero', 'sk-table'],
  block: ['sk-block'],
}

// Browser network failures arrive as raw engine strings ("Failed to fetch").
const message = computed(() =>
  /^(failed to fetch|load failed|networkerror)/i.test(props.error)
    ? 'Can’t reach the server. Check your connection and try again.'
    : props.error
)
const accountRelated = computed(() => /record not found/i.test(props.error))
</script>
<template>
  <div v-if="loading" class="skeleton" role="status">
    <span class="sr-only">Loading…</span>
    <span v-for="(shape, index) in shapes[variant]" :key="index" :class="['sk', shape]" />
  </div>
  <div v-else-if="error" class="panel error state-card" role="alert">
    <span class="state-icon" aria-hidden="true"><TriangleAlert :size="20" /></span>
    <h2 class="state-title">{{ title }}</h2>
    <p>{{ message }}</p>
    <div class="state-actions">
      <button class="button secondary" type="button" @click="$emit('retry')">Try again</button>
      <NuxtLink v-if="accountRelated" to="/profile" class="state-link">
        Account settings <ChevronRight :size="16" aria-hidden="true" />
      </NuxtLink>
    </div>
  </div>
  <slot v-else />
</template>
