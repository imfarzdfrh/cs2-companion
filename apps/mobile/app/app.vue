<script setup lang="ts">
import { House, ChartNoAxesCombined, Crosshair, Box, UserRound, Bell, ArrowRight, ShieldCheck } from 'lucide-vue-next'
const session = useSession()
const route = useRoute()
const router = useRouter()
const tabs = [
  { path: '/', name: 'Home', icon: House }, { path: '/stats', name: 'Stats', icon: ChartNoAxesCombined },
  { path: '/matches', name: 'Matches', icon: Crosshair }, { path: '/inventory', name: 'Catalog', icon: Box },
  { path: '/profile', name: 'Profile', icon: UserRound },
]
const activeTab = computed(() => tabs.findIndex(tab => tab.path === '/' ? route.path === '/' : route.path === tab.path || route.path.startsWith(tab.path + '/')))
let media: MediaQueryList | undefined
onMounted(async () => {
  session.initTheme()
  media = window.matchMedia('(prefers-color-scheme: dark)')
  media.addEventListener('change', session.applyTheme)
  const completed = route.query.login === 'complete'
  await session.bootstrap(completed)
  if (completed) await router.replace('/')
})
onUnmounted(() => media?.removeEventListener('change', session.applyTheme))
function demo() {
  session.startDemo()
  void router.replace('/')
}
</script>
<template>
  <div class="shell" :class="{ 'in-app': session.state === 'live' || session.state === 'demo' }">
    <section v-if="session.state === 'booting'" class="welcome" role="status"><span class="brand-mark">C2</span><h1>CS2 Companion</h1><p class="muted">Checking session…</p><div class="skeleton" aria-hidden="true" /></section>
    <section v-else-if="session.state === 'guest' || session.state === 'offline'" class="welcome welcome-enter">
      <div class="brand"><span class="brand-mark">C2</span><span class="brand-label">CS2 Companion<small>INDEPENDENT COMPANION</small></span></div>
      <div class="welcome-art" aria-hidden="true"><WelcomeArtwork /></div>
      <span class="eyebrow">Your next round starts here</span><h1>Your game.<br />Your progress.</h1>
      <p class="muted">Track FACEIT statistics and matches or explore the offline sample experience.</p>
      <p v-if="session.issue" class="panel error" role="alert">{{ session.issue }}</p>
      <p v-if="session.native" class="muted">Native account login is not available. Use the web app for real accounts.</p>
      <div v-if="!session.native" class="welcome-actions"><button v-if="session.state === 'offline'" @click="session.bootstrap(true)">Retry connection</button>
      <button v-else class="primary" @click="session.beginLogin()"><ShieldCheck :size="19" />Continue with Steam<ArrowRight :size="17" /></button></div>
      <button @click="demo">Explore demo</button>
      <small>No Steam password is collected by this app.</small>
    </section>
    <template v-else>
      <a class="skip-link" href="#main-content">Skip to content</a><div class="header-region"><MobileGameBanner v-if="route.path === '/'" /><header class="app-header"><NuxtLink class="brand" to="/"><span class="brand-mark">C2</span><span class="brand-label">CS2 Companion<small>PLAYER INTELLIGENCE</small></span></NuxtLink><NuxtLink class="icon-button" to="/notifications" aria-label="Notifications"><Bell :size="22" /></NuxtLink></header></div>
      <div v-if="session.state === 'demo'" class="banner"><span class="status-dot" aria-hidden="true" />DEMO MODE · SAMPLE DATA</div>
      <main id="main-content" tabindex="-1"><NuxtPage :key="session.state + ':' + (session.profile?.id ?? '')" /></main>
      <nav class="app-nav" aria-label="Main navigation" :style="{ '--nav-index': Math.max(0, activeTab) }">
        <span class="nav-indicator" :class="{ 'nav-indicator-hidden': activeTab < 0 }" aria-hidden="true" />
        <NuxtLink v-for="(tab, index) in tabs" :key="tab.path" :to="tab.path" :class="{ active: activeTab === index }"><component :is="tab.icon" :size="20" /><span>{{ tab.name }}</span></NuxtLink>
      </nav>
    </template>
  </div>
</template>
