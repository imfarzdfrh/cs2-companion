<script setup lang="ts">
import { AlertCircle, RefreshCw } from 'lucide-vue-next'
defineProps<{ pending: boolean; error: string }>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div v-if="pending" class="panel stack" role="status" aria-busy="true">
    <small>Loading…</small><div class="skeleton" aria-hidden="true" /><div class="skeleton" aria-hidden="true" /><div class="skeleton" aria-hidden="true" />
  </div>
  <div v-else-if="error" class="panel stack error resource-error" role="alert">
    <div class="row"><AlertCircle :size="20" /><strong>Unable to load</strong></div>
    <p>{{ error }}</p><button @click="$emit('retry')"><RefreshCw :size="16" />Retry</button>
  </div>
  <div v-else class="stack resource-ready"><slot /></div>
</template>
