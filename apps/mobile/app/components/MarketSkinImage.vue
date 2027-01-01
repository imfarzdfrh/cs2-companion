<script setup lang="ts">
import { safeAuthorizedImageUrl } from '../utils/market'

const props = withDefaults(
  defineProps<{
    src?: string | null
    alt: string
    /** False by default: the current contract authorizes no artwork source. */
    authorized?: boolean
    /** Future owner-configured hosts; empty means external artwork is refused. */
    allowedHosts?: string[]
    eager?: boolean
  }>(),
  { src: null, authorized: false, allowedHosts: () => [], eager: false }
)

const failed = ref(false)
const url = computed(() =>
  props.authorized
    ? safeAuthorizedImageUrl(
        props.src ?? null,
        props.allowedHosts.map((host) => host.toLowerCase())
      )
    : null
)
const fallbackMark = computed(() => Array.from(props.alt.trim())[0]?.toUpperCase() || 'CS2')
watch(
  () => [props.src, props.authorized, props.allowedHosts.join('|')],
  () => (failed.value = false)
)
</script>

<template>
  <span class="market-skin-image">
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
    <span
      v-else
      class="market-image-fallback"
      role="img"
      :aria-label="alt ? `${alt} — artwork unavailable` : 'Artwork unavailable'"
    >
      <span class="market-fallback-geometry" aria-hidden="true">
        <i /><i /><b>{{ fallbackMark }}</b>
      </span>
      <small>Artwork not available</small>
    </span>
  </span>
</template>
