<script setup lang="ts">
import { ArrowUpRight, ChevronRight, Crosshair, Target, Trophy } from 'lucide-vue-next'
import type { Stats, Match } from '../../../../packages/types'

const store = useCompanion()
const stats = ref<Stats | null>(null)
const matches = ref<Match[]>([])
// Stats and match history load independently: a failure in one section must
// never hide the other section's successful data.
const statsLoading = ref(true)
const statsError = ref('')
const matchesLoading = ref(true)
const matchesError = ref('')
let statsVersion = 0
let matchesVersion = 0
async function loadStats() {
  const version = ++statsVersion
  statsLoading.value = true
  statsError.value = ''
  try {
    const data = await store.stats()
    if (version === statsVersion) stats.value = data
  } catch (e) {
    if (version === statsVersion) statsError.value = (e as Error).message
  } finally {
    if (version === statsVersion) statsLoading.value = false
  }
}
async function loadMatches() {
  const version = ++matchesVersion
  matchesLoading.value = true
  matchesError.value = ''
  try {
    const data = await store.matches()
    if (version === matchesVersion) matches.value = data
  } catch (e) {
    if (version === matchesVersion) matchesError.value = (e as Error).message
  } finally {
    if (version === matchesVersion) matchesLoading.value = false
  }
}
function load() {
  void loadStats()
  void loadMatches()
}
onMounted(load)
const metrics = computed(() => [
  { label: 'K/D ratio', value: stats.value?.kd, icon: Crosshair },
  { label: 'Win rate', value: stats.value?.winRate != null ? stats.value.winRate + '%' : null, icon: Trophy },
  { label: 'Headshots', value: stats.value?.hs != null ? stats.value.hs + '%' : null, icon: Target },
])
</script>

<template>
  <section class="page dashboard">
    <div class="player-intro">
      <NuxtLink to="/profile" class="avatar player-avatar" aria-label="Your profile">
        <img v-if="store.profile?.avatar" :src="store.profile.avatar" alt="" />
        <span v-else>{{ (store.profile?.nickname || 'Player').charAt(0).toUpperCase() }}</span>
      </NuxtLink>
      <div class="player-identity">
        <span class="player-kicker">PLAYER DASHBOARD</span>
        <h1>{{ store.profile?.nickname || 'Player' }}</h1>
      </div>
      <NuxtLink class="player-profile-link" to="/profile" aria-label="Open profile"><ChevronRight :size="22" /></NuxtLink>
    </div>

    <AsyncState :loading="statsLoading" :error="statsError" @retry="loadStats">
      <!-- No aria-label: the card's visible rating text must stay the accessible name (WCAG 2.5.3). -->
      <NuxtLink to="/stats" class="rank-link">
        <RankDisplay :level="stats?.level ?? null" :elo="stats?.elo ?? null" />
      </NuxtLink>
      <div class="section-title dashboard-section"><h2>Performance</h2><NuxtLink to="/stats">All stats <ChevronRight :size="15" /></NuxtLink></div>
      <div class="stat-grid dashboard-metrics">
        <div v-for="metric in metrics" :key="metric.label" class="stat-card">
          <component :is="metric.icon" :size="18" aria-hidden="true" />
          <strong>{{ metric.value ?? '—' }}</strong>
          <small>{{ metric.label }}</small>
        </div>
      </div>
    </AsyncState>
    <AsyncState :loading="matchesLoading" :error="matchesError" @retry="loadMatches">
      <div class="section-title dashboard-section"><h2>Recent matches</h2><NuxtLink to="/matches">View all <ChevronRight :size="15" /></NuxtLink></div>
      <div class="match-list dashboard-matches">
        <MatchRow v-for="match in matches.slice(0, 3)" :key="match.id" :match="match" />
        <p v-if="!matches.length" class="empty">No matches available.</p>
      </div>
    </AsyncState>
    <NuxtLink to="/inventory" class="catalog-promo">
      <div><span>SKIN CATALOG</span><h2>Explore the collection</h2><p>Browse CS2 weapon skins <ArrowUpRight :size="14" /></p></div>
      <img src="/skins/ak47-redline.png" alt="" loading="lazy" />
    </NuxtLink>
    <NuxtLink class="companion-callout" to="/companion">
      <span class="status-dot muted" /><div><strong>Match companion</strong><p>See connection & supported features</p></div><ChevronRight :size="18" />
    </NuxtLink>
  </section>
</template>
