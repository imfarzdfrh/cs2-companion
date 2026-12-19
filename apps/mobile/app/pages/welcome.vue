<script setup lang="ts">
import { ArrowRight, LockKeyhole } from 'lucide-vue-next'
const store = useCompanion()
const config = useRuntimeConfig()
const steamAuthUrl = computed(() => new URL('/v1/auth/steam', String(config.public.apiBase)).toString())
const needsLanConfig = computed(() => {
  if (typeof window === 'undefined') return false
  try {
    const apiHost = new URL(String(config.public.apiBase)).hostname
    const localApi = apiHost === 'localhost' || apiHost === '127.0.0.1'
    const localPage = window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
    return localApi && !localPage
  } catch {
    return true
  }
})
</script>

<template>
  <section class="login-screen">
    <div class="login-topline"><span>CS2 COMPANION</span><span>YOUR GAME. ELEVATED.</span></div>

    <div class="login-hero">
      <div class="hero-orbit orbit-one" aria-hidden="true" />
      <div class="hero-orbit orbit-two" aria-hidden="true" />
      <div class="hero-cross cross-one" aria-hidden="true">+</div>
      <div class="hero-cross cross-two" aria-hidden="true">+</div>
      <div class="hero-mark-wrap"><BrandMark class="login-mark" /></div>
      <div class="hero-caption"><span /> BUILT FOR THE GAME <span /></div>
    </div>

    <div class="login-content">
      <div class="login-kicker"><span /> YOUR COMPANION FOR CS2</div>
      <h1>Your game.<br /><em>Beyond the match.</em></h1>
      <p class="login-description">Your stats, your matches, your journey.<br />Everything you need, all in one place.</p>

      <p v-if="needsLanConfig" class="offline-notice" role="status">
        The API is configured as localhost. On a phone, localhost points to the phone itself.
        Set NUXT_PUBLIC_API_BASE to your computer's local network IP.
      </p>
      <p v-else-if="store.connectionIssue" class="offline-notice" role="status">
        The API server could not be reached. Check the backend address and make sure the server is
        running and reachable from this device.
      </p>

      <a class="steam-button" :href="steamAuthUrl">
        <svg class="steam-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5C5.7.5.6 5.3.1 11.4l6.4 2.7a3.4 3.4 0 0 1 1.9-.6h.2l2.8-4v-.1a4.5 4.5 0 1 1 4.5 4.5h-.1l-4 2.8v.2a3.4 3.4 0 0 1-6.7.7L.6 15.7A12 12 0 1 0 12 .5ZM7.6 18.7l-1.5-.6a2.5 2.5 0 0 0 4.4-.4 2.5 2.5 0 0 0-1.3-3.2 2.5 2.5 0 0 0-1.7-.1l1.5.6a1.9 1.9 0 0 1-1.4 3.7Zm11.2-9.3a3 3 0 1 0-6 0 3 3 0 0 0 6 0Zm-5.2 0a2.3 2.3 0 1 1 4.6 0 2.3 2.3 0 0 1-4.6 0Z" /></svg>
        <span>Continue with Steam</span><ArrowRight :size="19" />
      </a>
      <p class="login-secure"><LockKeyhole :size="13" /> Secure sign in through Steam</p>
      <div class="login-divider"><span /> OR <span /></div>
      <button class="demo-button" @click="store.startDemo">Explore demo <ArrowRight :size="16" /></button>
      <p class="login-disclaimer">Independent companion. Not affiliated with Valve or FACEIT.</p>
    </div>
  </section>
</template>
