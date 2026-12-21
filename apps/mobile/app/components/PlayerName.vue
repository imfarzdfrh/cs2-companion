<script setup lang="ts">
/**
 * Shared display of the authenticated user's Steam persona name.
 *
 * Reads the single shared identity source in the companion store so the
 * Dashboard, Header and Profile always show the same real name. While the
 * Steam profile is pending it renders a design-consistent skeleton; when no
 * valid name exists and the Steam lookup failed it renders an explicit error
 * status (pages provide the retry action). It never invents a placeholder.
 */
withDefaults(defineProps<{ tag?: string }>(), { tag: 'span' })
const store = useCompanion()
</script>
<template>
  <component :is="tag" v-if="store.displayName" class="player-name">{{
    store.displayName
  }}</component>
  <component
    :is="tag"
    v-else-if="store.profileNameFailed"
    class="player-name player-name-error"
    >Steam profile unavailable</component
  >
  <component
    :is="tag"
    v-else
    class="player-name player-name-skeleton skeleton-line"
    role="status"
    aria-label="Loading Steam profile name"
  />
</template>
