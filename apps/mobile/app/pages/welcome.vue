<script setup lang="ts">
import { ArrowRight, LockKeyhole } from 'lucide-vue-next'
import { steamLoginErrorMessage } from '../utils/session'

const store = useCompanion()
const route = useRoute()
const config = useRuntimeConfig()
const loginPending = ref(false)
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
const loginError = computed(() => steamLoginErrorMessage(route.query.auth_error))

function onSteamLogin(event: MouseEvent) {
  // Only the first click starts the OAuth redirect; rapid repeat clicks are
  // cancelled before a second /v1/auth/steam request can be issued. Normal
  // navigation on the first click is intentionally NOT preventDefault()ed.
  if (loginPending.value) {
    event.preventDefault()
    return
  }
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return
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
    <div class="login-hero">
      <img src="/brand/operator.webp" width="960" height="960" fetchpriority="high" alt="" />
    </div>
    <div class="login-content">
      <div class="login-kicker">CS2 Companion</div>
      <h1>Your game.<br><em>Beyond the match.</em></h1>
      <p class="login-description">Track FACEIT stats, review matches and explore your Steam inventory.</p>

      <p v-if="needsLanConfig" class="offline-notice" role="status">
        The API is configured as localhost. On a phone, localhost points to the phone itself.
        Set NUXT_PUBLIC_API_BASE to your computer's local network IP.
      </p>

      <div v-if="loginError" class="login-error" role="alert">{{ loginError }}</div>

      <a
        class="steam-button"
        :class="{ 'steam-button-pending': loginPending }"
        :href="steamAuthUrl"
        :aria-busy="loginPending ? 'true' : undefined"
        @click="onSteamLogin"
      >
        <svg class="steam-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5C5.7.5.6 5.3.1 11.4l6.4 2.7a3.4 3.4 0 0 1 1.9-.6h.2l2.8-4v-.1a4.5 4.5 0 1 1 4.5 4.5h-.1l-4 2.8v.2a3.4 3.4 0 0 1-6.7.7L.6 15.7A12 12 0 1 0 12 .5ZM7.6 18.7l-1.5-.6a2.5 2.5 0 0 0 4.4-.4 2.5 2.5 0 0 0-1.3-3.2 2.5 2.5 0 0 0-1.7-.1l1.5.6a1.9 1.9 0 0 1-1.4 3.7Zm11.2-9.3a3 3 0 1 0-6 0 3 3 0 0 0 6 0Zm-5.2 0a2.3 2.3 0 1 1 4.6 0 2.3 2.3 0 0 1-4.6 0Z" /></svg>
        <span>Continue with Steam</span>
        <ArrowRight v-if="!loginPending" :size="19" aria-hidden="true" />
        <span v-else class="steam-spinner" aria-hidden="true" />
      </a>
      <p class="login-secure" role="status">
        <span v-if="loginPending" class="login-progress">Connecting to Steam…</span>
        <template v-else><LockKeyhole :size="14" aria-hidden="true" /> Secure sign in through Steam</template>
      </p>
      <p class="login-disclaimer">Independent companion. Not affiliated with Valve or FACEIT.</p>
    </div>
  </section>
</template>

<style scoped>
.login-screen {
  --amber: #ffce32;
  display: flex;
  flex-direction: column;
  min-height: 100svh;
  background: #0b0e13;
  color: #fafafa;
}
.login-hero {
  position: relative;
  flex: 1 0 clamp(230px, 48svh, 460px);
  background: #f9be14;
  padding-top: env(safe-area-inset-top);
}
.login-hero img {
  position: absolute;
  inset: env(safe-area-inset-top) 0 0;
  width: 100%;
  height: calc(100% - env(safe-area-inset-top));
  object-fit: cover;
  object-position: 50% 10%;
}
.login-hero::after {
  content: '';
  position: absolute;
  inset: 45% 0 -1px;
  background: linear-gradient(transparent, #0b0e1366 43%, #0b0e13 98%);
}
.login-content {
  position: relative;
  margin-top: -48px;
  padding: 0 clamp(20px, 7vw, 34px) calc(20px + env(safe-area-inset-bottom));
}
.login-kicker {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 14px;
  font-weight: 700;
  letter-spacing: .16em;
  text-transform: uppercase;
  color: var(--amber);
}
.login-kicker::before {
  content: '';
  width: 24px;
  height: 13px;
  transform: skew(-25deg);
  background: repeating-linear-gradient(90deg, currentColor 0 5px, transparent 5px 8px);
}
.login-content h1 {
  margin: 14px 0;
  font-size: clamp(32px, 10.7vw, 52px);
  font-weight: 800;
  line-height: 1;
  letter-spacing: -.025em;
  text-transform: uppercase;
}
.login-content em { color: var(--amber); font-style: normal; }
.login-description { color: #c1c7d0; font-size: 17px; line-height: 1.4; margin: 0 0 24px; }
.offline-notice { margin-bottom: 14px; overflow-wrap: anywhere; }
.steam-button {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr) 20px;
  align-items: center;
  gap: 10px;
  padding: 12px 18px;
  min-height: 58px;
  border-radius: 12px;
  color: #101318;
  background: var(--amber);
  font-size: 19px;
  font-weight: 700;
  text-align: center;
  transition: background-color .16s;
}
.steam-icon { width: 26px; height: 26px; }
.steam-button:active, .steam-button-pending { background: #ffdf79; }
.steam-button:focus-visible { outline: 3px solid white; outline-offset: 4px; }
.steam-spinner {
  width: 20px;
  height: 20px;
  border: 2.5px solid #10131838;
  border-top-color: currentColor;
  border-right-color: currentColor;
  border-radius: 50%;
  animation: steam-spin .75s linear infinite;
}
@keyframes steam-spin { to { transform: rotate(1turn); } }
@media (prefers-reduced-motion: reduce) {
  .steam-spinner { animation: none; }
}
.login-secure { display: flex; align-items: center; justify-content: center; gap: 6px; margin: 12px 0 0; color: #b7c0cd; font-size: 14px; }
.login-progress { color: var(--amber); }
.login-disclaimer { margin: 20px 0 0; font-size: 12px; text-align: center; color: #949daa; }
@media (max-height: 690px) {
  .login-hero { flex-basis: 210px; }
  .login-content h1 { font-size: 32px; margin: 8px 0; }
  .login-description, .login-disclaimer { margin-block: 10px; }
}
</style>
