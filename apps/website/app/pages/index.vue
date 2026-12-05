<script setup lang="ts">
const config = useRuntimeConfig()
useSeoMeta({ title: 'CS2 Companion — Your game, your progress' })
</script>
<template>
  <div>
  <section class="hero"><div><p>INDEPENDENT COMPANION · DEVELOPMENT PREVIEW</p><h1>Your game.<br />Your progress.</h1><p>Explore FACEIT analytics, match history and a concept catalog in a phone-first experience.</p><a class="button" :href="config.public.mobileUrl">Open companion</a></div><img src="/art/operative.svg" alt="" /></section>
  <section class="features"><article><h2>Performance</h2><p>Track available FACEIT lifetime statistics and observed ELO snapshots.</p></article><article><h2>Matches</h2><p>Review official provider records when connected.</p></article><article><h2>Explore offline</h2><p>Clearly labeled demo data, no account required.</p></article></section>
  </div>
</template>
