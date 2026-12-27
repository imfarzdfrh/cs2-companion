<script setup lang="ts">
import { ExternalLink, ShieldOff } from 'lucide-vue-next'
import type { InventoryFailure } from '../utils/inventory'

const props = defineProps<{ failure: InventoryFailure; wait: string; busy: boolean }>()
defineEmits<{ retry: [] }>()
// Provider-disabled is a configuration state, not an incident: retrying
// cannot help, so the panel drops the retry button and the alert tone.
const configState = computed(() => props.failure.code === 'provider_disabled')
const privateState = computed(() => props.failure.code === 'inventory_private')
</script>
<template>
  <div class="panel inventory-failure" :class="{ 'is-config': configState }" :role="configState ? 'status' : 'alert'">
    <span v-if="configState" class="inventory-failure-mark" aria-hidden="true">
      <ShieldOff :size="22" />
    </span>
    <h2>{{ failure.title }}</h2>
    <p>{{ failure.text }}</p>
    <template v-if="privateState">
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
    <button
      v-if="!configState"
      class="button secondary"
      type="button"
      :disabled="busy || !!wait"
      @click="$emit('retry')"
    >
      {{ busy ? 'Trying…' : wait ? `Try again in ${wait}` : 'Try again' }}
    </button>
  </div>
</template>
