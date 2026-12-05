<script setup lang="ts">
import { House, ChartNoAxesCombined, Crosshair, Box, UserRound, Bell } from 'lucide-vue-next'
const session = useSession()
const route = useRoute()
const router = useRouter()
const tabs = [
  { path: '/', name: 'Home', icon: House }, { path: '/stats', name: 'Stats', icon: ChartNoAxesCombined },
  { path: '/matches', name: 'Matches', icon: Crosshair }, { path: '/inventory', name: 'Catalog', icon: Box },
  { path: '/profile', name: 'Profile', icon: UserRound },
]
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
  <div class="shell">
    <section v-if="session.state === 'booting'" class="welcome" role="status"><h1>CS2 Companion</h1><p>Checking session…</p></section>
    <section v-else-if="session.state === 'guest' || session.state === 'offline'" class="welcome">
      <span class="eyebrow">Independent CS2 companion</span>
      <h1>Your game. Your progress.</h1>
      <img src="/art/operative.svg" alt="" />
      <p>Track FACEIT statistics and matches or explore the offline sample experience.</p>
      <p v-if="session.issue" class="panel error" role="alert">{{ session.issue }}</p>
      <p v-if="session.native" class="muted">Native account login is not available. Use the web app for real accounts.</p>
      <button v-else-if="session.state === 'offline'" @click="session.bootstrap(true)">Retry connection</button>
      <button v-else class="primary" @click="session.beginLogin()">Continue with Steam</button>
      <button @click="demo">Explore demo</button>
      <small>No Steam password is collected by this app.</small>
    </section>
    <template v-else>
      <header><NuxtLink class="brand" to="/">CS2<span> COMPANION</span></NuxtLink><NuxtLink to="/notifications" aria-label="Notifications"><Bell :size="24" /></NuxtLink></header>
      <div v-if="session.state === 'demo'" class="banner">DEMO MODE · SAMPLE DATA</div>
      <main id="main-content"><NuxtPage :key="session.state + ':' + (session.profile?.id ?? '')" /></main>
      <nav aria-label="Main navigation">
        <NuxtLink v-for="tab in tabs" :key="tab.path" :to="tab.path"><component :is="tab.icon" :size="20" /><span>{{ tab.name }}</span></NuxtLink>
      </nav>
    </template>
  </div>
</template>
