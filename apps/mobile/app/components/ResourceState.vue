<script setup lang="ts">
defineProps<{ pending: boolean; error: string }>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div v-if="pending" class="panel" role="status">Loading…</div>
  <div v-else-if="error" class="panel stack error" role="alert">
    <p>{{ error }}</p><button @click="$emit('retry')">Retry</button>
  </div>
  <slot v-else />
</template>
