<script setup lang="ts">
import { Bell, ChartNoAxesCombined, ChevronRight, ExternalLink, MonitorSmartphone } from 'lucide-vue-next'
const features = [
  { icon: Bell, title: 'Match notifications', detail: 'In-app updates from configured FACEIT webhooks.' },
  { icon: ChartNoAxesCombined, title: 'Stats sync', detail: 'Get notified when your stats are updated.' },
  { icon: ExternalLink, title: 'Official match rooms', detail: 'Open a FACEIT room from your match history.' },
]
</script>
<template>
  <section class="page">
    <h1>Match companion</h1>
    <div class="availability">
      <MonitorSmartphone :size="36" aria-hidden="true" />
      <h2>Remote acceptance is not available</h2>
      <p>Confirm your match in CS2 or the official FACEIT client. A FACEIT alert doesn’t confirm that CS2 is showing an Accept prompt.</p>
    </div>
    <h2>In the app</h2>
    <ul>
      <li v-for="feature in features" :key="feature.title">
        <component :is="feature.icon" :size="21" aria-hidden="true" />
        <div><strong>{{ feature.title }}</strong><p>{{ feature.detail }}</p></div>
      </li>
    </ul>
    <p>No Windows companion is paired. Device push notifications are off.</p>
    <NuxtLink to="/notifications" class="button primary">
      Open notification center <ChevronRight :size="19" aria-hidden="true" />
    </NuxtLink>
  </section>
</template>
<style scoped>
.availability {
  margin: 18px 0 26px;
  border-radius: 16px;
  color: white;
  padding: 20px;
  background: linear-gradient(25deg, #101724 18%, #101724ec 55%, #10172455), url('/banners/nuke.webp') center / cover;
}
.availability svg { margin-bottom: 20px; color: #ffce32; }
.availability h2 { color: white; font-size: 23px; line-height: 1.15; }
.availability p { margin-top: 8px; color: #e0e5ef; }
p { color: var(--muted); line-height: 1.45; font-size: 15px; margin: 0; }
ul { padding: 0 16px; margin: 12px 0; background: var(--surface); border-radius: 14px; }
li { display: flex; gap: 14px; align-items: center; padding: 16px 0; }
li + li { border-top: 1px solid var(--border); }
li svg { flex: none; color: var(--gold); }
strong { font-size: 18px; }
.button { margin-top: 18px; min-height: 48px; }
</style>
