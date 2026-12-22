<script setup lang="ts">
import { RefreshCw } from 'lucide-vue-next'
/**
 * Retry action for a failed Steam profile lookup. Shown only when no valid
 * Steam persona name could be loaded for the signed-in account.
 */
const store = useCompanion()
</script>
<template>
  <button
    v-if="store.profileNameFailed"
    type="button"
    class="profile-retry"
    :disabled="store.profileSyncing"
    @click="store.syncProfile(true)"
  >
    <RefreshCw :size="14" :class="{ spinning: store.profileSyncing }" aria-hidden="true" />
    {{ store.profileSyncing ? 'Retrying…' : 'Try again' }}
  </button>
</template>
