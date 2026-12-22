<script setup lang="ts">
import { Crosshair } from 'lucide-vue-next'
</script>

<template>
  <div class="panel empty faceit-empty" role="status">
    <Crosshair :size="36" />
    <h2>Connect your FACEIT account</h2>
    <p>
      Your Steam account is signed in, but FACEIT is not linked yet. Link FACEIT using your verified
      Steam ID in Profile to load your own statistics and match history.
    </p>
    <NuxtLink to="/profile" class="button primary">Connect FACEIT</NuxtLink>
  </div>
</template>
