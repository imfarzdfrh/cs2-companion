<script setup lang="ts">
import { House, ChartNoAxesCombined, Crosshair, Box, UserRound, Bell, ArrowLeft } from 'lucide-vue-next'

const store = useCompanion()
const route = useRoute()
const shellReady = ref(false)
const splashDone = ref(false)

const tabs = [
  { to: '/', label: 'Home', icon: House },
  { to: '/stats', label: 'Stats', icon: ChartNoAxesCombined },
  { to: '/matches', label: 'Matches', icon: Crosshair },
  { to: '/inventory', label: 'Inventory', icon: Box },
  { to: '/profile', label: 'Profile', icon: UserRound },
]

const normalizedPath = computed(() => route.path.replace(/\/+$/, '') || '/')
const activeTab = computed(() => tabs.findIndex((tab) => normalizedPath.value === tab.to || (tab.to !== '/' && normalizedPath.value.startsWith(tab.to + '/'))))
const isWelcome = computed(() => normalizedPath.value === '/welcome')
const isMatchDetail = computed(() => /^\/matches\/[^/]+$/.test(normalizedPath.value))

onMounted(async () => {
  // Keep the brand visible briefly while the session is restored.
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const splash = new Promise<void>((resolve) => setTimeout(resolve, reducedMotion ? 0 : 1700))
  try {
    await store.init(isWelcome.value)
    if (!store.profile && !store.demo && !isWelcome.value) {
      await navigateTo('/welcome', { replace: true })
    }
  } finally {
    await splash
    splashDone.value = true
    shellReady.value = true
  }
})

watch(
  () => normalizedPath.value,
  async (path) => {
    if (!shellReady.value || path === '/welcome') return
    if (!store.profile && !store.demo) {
      await navigateTo('/welcome', { replace: true })
    }
  }
)
</script>

<template>
  <div class="app-frame">
    <div class="phone-content">
      <template v-if="splashDone && shellReady && store.ready">
        <header v-if="!isWelcome" class="app-header">
          <NuxtLink
            v-if="isMatchDetail"
            to="/matches"
            class="header-back"
            aria-label="Back to matches"
          >
            <ArrowLeft :size="21" />
          </NuxtLink>
          <NuxtLink v-else to="/" class="wordmark" aria-label="CS2 Companion home">
            <BrandMark class="header-brand-mark" />
            <span class="header-brand-copy"><b>CS2 <i>COMPANION</i></b></span>
          </NuxtLink>
          <div class="header-actions">
            <NuxtLink
              v-if="store.profile"
              to="/profile"
              class="header-identity"
              :aria-label="store.displayName ? 'Profile: ' + store.displayName : 'Profile'"
            >
              <PlayerAvatar class="header-avatar" :icon-size="16" />
              <PlayerName class="header-name" />
            </NuxtLink>
            <NuxtLink to="/notifications" class="icon-button" aria-label="Notifications">
              <Bell :size="20" />
            </NuxtLink>
          </div>
        </header>

        <aside v-if="store.demo && !isWelcome" class="demo-strip" aria-label="Demo mode notice">
          <span class="status-dot" />
          <span>DEMO MODE · SAMPLE DATA</span>
          <NuxtLink to="/welcome">Connect account ↗</NuxtLink>
        </aside>

        <aside v-else-if="store.connectionIssue && !isWelcome" class="connection-strip" role="status" aria-label="Server connection status">
          <span class="status-dot muted" />
          <span>Server unavailable · showing connection options</span>
          <NuxtLink to="/welcome">Details</NuxtLink>
        </aside>

        <main id="main-content">
          <NuxtPage />
        </main>

        <nav v-if="!isWelcome" class="bottom-nav" aria-label="Main navigation">
          <span v-if="activeTab >= 0" class="nav-indicator" :style="{ '--tab': activeTab }" aria-hidden="true" />
          <NuxtLink
            v-for="(tab, index) in tabs"
            :key="tab.to"
            :to="tab.to"
            :class="{
              selected: activeTab === index,
            }"
            :aria-current="
              activeTab === index
                ? 'page'
                : undefined
            "
          >
            <span class="nav-icon"><component :is="tab.icon" :size="22" /></span>
            <span>{{ tab.label }}</span>
          </NuxtLink>
        </nav>
      </template>

      <div v-else class="brand-splash" role="status" aria-label="Loading CS2 Companion">
        <BrandMark class="splash-mark" />
      </div>
    </div>

    <div v-if="store.toast" class="toast" role="status">{{ store.toast }}</div>
  </div>
</template>
