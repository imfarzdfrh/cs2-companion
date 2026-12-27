<script setup lang="ts">
import { ExternalLink } from 'lucide-vue-next'
import type { InventoryFailure } from '../utils/inventory'

defineProps<{ failure: InventoryFailure; wait: string; busy: boolean }>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div class="panel inventory-failure" role="alert">
    <h2>{{ failure.title }}</h2>
    <p>{{ failure.text }}</p>
    <template v-if="failure.code === 'inventory_private'">
      <p>
        This app reads your inventory without your Steam login, so it can only see what every
        visitor can see. That is why Steam has to show it publicly. Anyone can then view your items,
        and you can switch it back at any time.
      </p>
      <ol>
        <li>Open your Steam privacy settings.</li>
        <li>Set <b>My profile</b> to <b>Public</b>.</li>
        <li>Set <b>Inventory</b> to <b>Public</b>.</li>
        <li>Come back here and try again. Steam can need a minute.</li>
      </ol>
      <a
        class="button primary"
        href="https://steamcommunity.com/my/edit/settings"
        target="_blank"
        rel="noopener noreferrer"
      >
        <ExternalLink :size="16" /> Steam privacy settings
      </a>
      <p class="fine-print">
        Already public? Steam sometimes refuses servers for a while. Try again later.
      </p>
    </template>
    <button class="button secondary" type="button" :disabled="busy || !!wait" @click="$emit('retry')">
      {{ busy ? 'Trying…' : wait ? `Try again in ${wait}` : 'Try again' }}
    </button>
  </div>
</template>
