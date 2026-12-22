<script setup lang="ts">
import { House, ChartNoAxesCombined, Crosshair, Box, UserRound, Bell, ArrowLeft } from 'lucide-vue-next'
import { isProtectedRoutePath, isWelcomePath, normalizeRoutePath } from './utils/session'

const store = useCompanion()
const router = useRouter()

const tabs = [
  { to: '/', label: 'Home', icon: House },
  { to: '/stats', label: 'Stats', icon: ChartNoAxesCombined },
  { to: '/matches', label: 'Matches', icon: Crosshair },
  { to: '/inventory', label: 'Inventory', icon: Box },
  { to: '/profile', label: 'Profile', icon: UserRound },
]

// Gate the shell on vue-router's committed currentRoute rather than Nuxt's
// delayed `useRoute()` shallowRef. Nuxt's _route only syncs once <NuxtPage>
// renders the new page; if the shell hides <NuxtPage> based on stale _route,
// splash and route sync would wait on each other forever.
const currentPath = computed(() => {
  const committed = router.currentRoute.value
  if (!store.sessionChecked && committed.matched.length === 0 && typeof window !== 'undefined') {
    return normalizeRoutePath(window.location.pathname)
  }
  return normalizeRoutePath(committed.path)
})

const isProtectedView = computed(() => isProtectedRoutePath(currentPath.value))
const isWelcome = computed(() => isWelcomePath(currentPath.value))
const isMatchDetail = computed(() => /^\/matches\/[^/]+$/.test(currentPath.value))

const activeTab = computed(() => {
  const path = normalizeRoutePath(router.currentRoute.value.path)
  return tabs.findIndex((tab) =>
    tab.to === '/' ? path === '/' : path === tab.to || path.startsWith(tab.to + '/')
  )
})

const showAuthenticatedShell = computed(
  () => isProtectedView.value && store.authStatus === 'authenticated' && !!store.profile
)
const showWelcomePage = computed(
  () =>
    isWelcome.value &&
    !isProtectedView.value &&
    store.authStatus === 'anonymous' &&
    !store.profile
)
const showUngatedPage = computed(() => !isProtectedView.value && !isWelcome.value)
const showSessionError = computed(
  () => store.authStatus === 'error' && (isProtectedView.value || isWelcome.value)
)
// Everything else (checking session on gated pages, anonymous still on a
// protected path before redirect commits, authenticated before redirect away
// from /welcome commits) shows the neutral brand splash, never user data or login.
</script>

<template>
  <div class="app-frame">
    <div class="phone-content">
      <template v-if="showAuthenticatedShell">
        <header class="app-header">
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

        <main id="main-content">
          <NuxtPage />
        </main>

        <nav class="bottom-nav" aria-label="Main navigation">
          <span v-if="activeTab >= 0" class="nav-indicator" :style="{ '--tab': activeTab }" aria-hidden="true" />
          <NuxtLink
            v-for="(tab, index) in tabs"
            :key="tab.to"
            :to="tab.to"
            :class="{ selected: activeTab === index }"
            :aria-current="activeTab === index ? 'page' : undefined"
          >
            <span class="nav-icon"><component :is="tab.icon" :size="22" /></span>
            <span>{{ tab.label }}</span>
          </NuxtLink>
        </nav>
      </template>

      <main v-else-if="showWelcomePage || showUngatedPage" id="main-content">
        <NuxtPage />
      </main>

      <div v-else-if="showSessionError" class="session-error-wrap">
        <section class="session-error panel" role="alert" aria-labelledby="session-error-title">
          <span class="eyebrow">CONNECTION CHECK</span>
          <h1 id="session-error-title">Couldn’t verify your session</h1>
          <p>
            We couldn’t reach the CS2 Companion server to confirm your Steam session.
            Your account data stays protected. Check your connection and try again.
          </p>
          <button class="button primary" type="button" @click="store.retrySession()">
            Try again
          </button>
          <p class="fine-print session-error-detail">{{ store.authError }}</p>
        </section>
      </div>

      <div
        v-else
        class="brand-splash"
        role="status"
        aria-label="Loading CS2 Companion"
      >
        <div class="splash-inner">
          <BrandMark class="splash-mark" />
          <span class="splash-label">CS2 COMPANION</span>
          <div class="splash-progress" aria-hidden="true"><span /></div>
          <small class="splash-note">Verifying Steam session…</small>
        </div>
      </div>
    </div>

    <div v-if="store.toast" class="toast" role="status">{{ store.toast }}</div>
  </div>
</template>
