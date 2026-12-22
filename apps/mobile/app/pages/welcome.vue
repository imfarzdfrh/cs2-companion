<script setup lang="ts">
import {
  ArrowRight,
  Box,
  ChartNoAxesCombined,
  Crosshair,
  LockKeyhole,
  ShieldCheck,
} from 'lucide-vue-next'
import { steamLoginErrorMessage } from '../utils/session'

const store = useCompanion()
const route = useRoute()
const config = useRuntimeConfig()
const loginPending = ref(false)
const steamAuthUrl = computed(() =>
  new URL('/v1/auth/steam', String(config.public.apiBase)).toString()
)
const needsLanConfig = computed(() => {
  if (typeof window === 'undefined') return false
  try {
    const apiHost = new URL(String(config.public.apiBase)).hostname
    const localApi = apiHost === 'localhost' || apiHost === '127.0.0.1'
    const localPage =
      window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
    return localApi && !localPage
  } catch {
    return true
  }
})
const loginError = computed(() => steamLoginErrorMessage(route.query.auth_error))

function onSteamLogin(event: MouseEvent) {
  // Only the first click starts the OAuth redirect; rapid repeat clicks are
  // cancelled before a second /v1/auth/steam request can be issued. Normal
  // navigation on the first click is intentionally NOT preventDefault()ed.
  if (loginPending.value) {
    event.preventDefault()
    return
  }
  loginPending.value = true
  store.beginSteamLogin()
}

function resetPending() {
  loginPending.value = false
}

onMounted(() => {
  window.addEventListener('pageshow', resetPending)
})
onUnmounted(() => {
  window.removeEventListener('pageshow', resetPending)
})
</script>

<template>
  <section class="login-screen">
    <div class="login-topline"><span>CS2 COMPANION</span></div>

    <div class="login-hero">
      <BrandMark class="login-mark" />
      <ul class="login-features">
        <li>
          <ChartNoAxesCombined :size="20" aria-hidden="true" /> FACEIT level, ELO and lifetime stats
        </li>
        <li><Crosshair :size="20" aria-hidden="true" /> Match history with player scoreboards</li>
        <li><Box :size="20" aria-hidden="true" /> CS2 skin catalog and favorites</li>
      </ul>
    </div>

    <div class="login-content">
      <h1>Your game.<br /><em>Beyond the match.</em></h1>
      <p class="login-description">Sign in with Steam to see your progress and recent matches.</p>

      <p v-if="needsLanConfig" class="offline-notice" role="status">
        The API is configured as localhost. On a phone, localhost points to the phone itself. Set
        NUXT_PUBLIC_API_BASE to your computer's local network IP.
      </p>

      <div v-if="loginError" class="login-error" role="alert">{{ loginError }}</div>

      <a
        class="steam-button"
        :class="{ 'steam-button-pending': loginPending }"
        :href="steamAuthUrl"
        :aria-busy="loginPending ? 'true' : undefined"
        @click="onSteamLogin"
      >
        <svg class="steam-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path
            d="M12 .5C5.7.5.6 5.3.1 11.4l6.4 2.7a3.4 3.4 0 0 1 1.9-.6h.2l2.8-4v-.1a4.5 4.5 0 1 1 4.5 4.5h-.1l-4 2.8v.2a3.4 3.4 0 0 1-6.7.7L.6 15.7A12 12 0 1 0 12 .5ZM7.6 18.7l-1.5-.6a2.5 2.5 0 0 0 4.4-.4 2.5 2.5 0 0 0-1.3-3.2 2.5 2.5 0 0 0-1.7-.1l1.5.6a1.9 1.9 0 0 1-1.4 3.7Zm11.2-9.3a3 3 0 1 0-6 0 3 3 0 0 0 6 0Zm-5.2 0a2.3 2.3 0 1 1 4.6 0 2.3 2.3 0 0 1-4.6 0Z"
          />
        </svg>
        <span>Continue with Steam</span>
        <ArrowRight v-if="!loginPending" :size="19" aria-hidden="true" />
        <span v-else class="steam-spinner" aria-hidden="true" />
      </a>
      <p v-if="loginPending" class="login-progress" role="status">Connecting to Steam…</p>
      <ul class="login-assurances">
        <li>
          <LockKeyhole :size="16" aria-hidden="true" /> You sign in on Steam’s own website. This app
          never sees your password.
        </li>
        <li>
          <ShieldCheck :size="16" aria-hidden="true" /> FACEIT data is a public lookup by SteamID.
          No FACEIT login needed.
        </li>
      </ul>
      <p class="login-disclaimer">Independent companion. Not affiliated with Valve or FACEIT.</p>
    </div>
  </section>
</template>
