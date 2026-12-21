<script setup lang="ts">
import { UserRound } from 'lucide-vue-next'
import { avatarInitial } from '../utils/profile'

/**
 * Shared avatar for the authenticated Steam account.
 *
 * Uses the real Steam avatar from the shared identity source; when it is not
 * available (or fails to load on a weak connection) falls back to the initial
 * of the real persona name, then to a neutral icon — never a fabricated
 * letter. While the profile is still loading it renders a skeleton.
 */
withDefaults(defineProps<{ alt?: string; iconSize?: number }>(), {
  alt: 'Steam avatar',
  iconSize: 20,
})
const store = useCompanion()
const failed = ref(false)

watch(
  () => store.profile?.avatar,
  () => {
    failed.value = false
  }
)
const showImage = computed(() => !!store.profile?.avatar && !failed.value)
const initial = computed(() => avatarInitial(store.displayName))
</script>
<template>
  <img
    v-if="showImage"
    :src="store.profile!.avatar"
    :alt="alt"
    referrerpolicy="no-referrer"
    decoding="async"
    @error="failed = true"
  />
  <span v-else-if="initial" aria-hidden="true">{{ initial }}</span>
  <span
    v-else-if="store.profile"
    class="avatar-fallback-icon"
    role="img"
    aria-label="Steam profile avatar unavailable"
  >
    <UserRound :size="iconSize" aria-hidden="true" />
  </span>
  <span v-else class="avatar-skeleton skeleton-line" aria-hidden="true" />
</template>
