<script setup lang="ts">
import { ImageOff } from 'lucide-vue-next'
import { safeSteamUrl } from '../utils/inventory'

const props = defineProps<{ src: string | null; alt: string; eager?: boolean }>()
const failed = ref(false)
const url = computed(() => safeSteamUrl(props.src, 'image'))
watch(url, () => (failed.value = false))
</script>
<template>
  <span class="inventory-image">
    <img
      v-if="url && !failed"
      :src="url"
      :alt="alt"
      width="360"
      height="270"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      referrerpolicy="no-referrer"
      @error="failed = true"
    />
    <span v-else class="inventory-image-missing">
      <ImageOff :size="24" aria-hidden="true" /><small>No image</small>
    </span>
  </span>
</template>
