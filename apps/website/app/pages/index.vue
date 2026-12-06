<script setup lang="ts">
const config = useRuntimeConfig()
useSeoMeta({ title: 'CS2 Companion — Your game, your progress' })
const features = [
  { mark: '01', title: 'Know your performance', description: 'Track available FACEIT lifetime statistics and observed ELO snapshots.' },
  { mark: '02', title: 'Every match counts', description: 'Review official provider records and player performance when connected.' },
  { mark: '03', title: 'Explore on your terms', description: 'Browse a clearly labeled offline demo and curated CS2 skin catalog without an account.' },
]
</script>
<template>
  <div>
    <section class="hero">
      <div class="hero-copy"><span class="eyebrow">Independent CS2 companion / V2 preview</span><h1>Your game.<br /><span>Your progress.</span></h1><p>A focused home for FACEIT analytics, match history and the moments that make your next round better.</p><div class="hero-actions"><a class="button" :href="config.public.mobileUrl">Open companion</a><NuxtLink class="button secondary" to="/download">Get the app</NuxtLink></div><p><small>Steam web sign-in · Explicit offline demo · No passwords collected</small></p></div>
      <div class="preview" aria-label="Illustrative dashboard preview, not live data">
        <div class="preview-top"><span class="eyebrow">Player overview</span><small>SAMPLE DATA</small></div><h2>Performance</h2><small>Illustrative dashboard</small>
        <div class="preview-elo"><div><small>FACEIT ELO</small><strong>1842</strong></div><div class="level">8<br /><small>LEVEL</small></div></div>
        <div class="preview-metrics"><div><small>K/D</small><strong>1.24</strong></div><div><small>WIN RATE</small><strong>56%</strong></div><div><small>HS</small><strong>48%</strong></div></div>
        <svg class="preview-chart" viewBox="0 0 320 90" role="img" aria-label="Illustrative ELO trend"><path d="M0 70H320 M0 40H320 M0 10H320" fill="none" stroke="currentColor" opacity=".14" /><path d="M0 76L42 61L82 66L128 45L165 52L210 31L248 35L285 12L320 18V90H0Z" fill="currentColor" opacity=".10" /><path d="M0 76L42 61L82 66L128 45L165 52L210 31L248 35L285 12L320 18" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round" /></svg>
      </div>
    </section>
    <section id="features" class="section"><span class="eyebrow">Built around your game</span><h2>Less noise. More clarity.</h2><div class="features"><article v-for="feature in features" :key="feature.mark"><span class="feature-icon">{{ feature.mark }}</span><h3>{{ feature.title }}</h3><p>{{ feature.description }}</p></article></div></section>
    <section class="section"><span class="eyebrow">Development transparency</span><h2>Know what is available.</h2><p class="notice">This is a development preview. Live provider integration requires configuration and verification. Native sign-in, device push, real inventory and remote match acceptance are not available.</p><details><summary>Is this affiliated with Valve or FACEIT?</summary><p>No. CS2 Companion is an independent project.</p></details><details><summary>Can I explore without signing in?</summary><p>Yes. The offline demo is intentionally separated from live account data.</p></details><details><summary>Is there an Android release?</summary><p>The native demo build is under development. A signed production release is not available.</p></details></section>
  </div>
</template>
