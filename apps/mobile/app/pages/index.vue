<script setup lang="ts">
import { ArrowUpRight, ChevronRight, Crosshair, Target, Trophy } from 'lucide-vue-next'
import type { Stats, Match } from '../../../../packages/types'
import { isFaceitUnlinkedError } from '../utils/session'

const store = useCompanion()
const stats = ref<Stats | null>(null)
const matches = ref<Match[]>([])
// Stats and match history load independently: a failure in one section must
// never hide the other section's successful data.
const statsLoading = ref(true)
const statsError = ref('')
const statsUnlinked = ref(false)
const matchesLoading = ref(true)
const matchesError = ref('')
const matchesUnlinked = ref(false)
// ELO progression uses the real snapshot endpoint (/v1/snapshots) and is
// loaded only after a successful stats response — never fabricated.
const eloPoints = ref<{ elo: number; date: string }[]>([])
const eloLoading = ref(false)
const eloError = ref('')
let statsVersion = 0
let matchesVersion = 0
let eloVersion = 0
async function loadStats() {
  const version = ++statsVersion
  statsLoading.value = true
  statsError.value = ''
  statsUnlinked.value = false
  stats.value = null
  try {
    const data = await store.stats()
    if (version === statsVersion) {
      stats.value = data
      void loadElo()
    }
  } catch (e) {
    if (version !== statsVersion) return
    if (isFaceitUnlinkedError(e)) statsUnlinked.value = true
    else statsError.value = (e as Error).message
  } finally {
    if (version === statsVersion) statsLoading.value = false
  }
}
async function loadElo() {
  const version = ++eloVersion
  eloLoading.value = true
  eloError.value = ''
  try {
    const history = await store.api<{ elo: number; date: string }[]>('/v1/snapshots?days=30')
    if (version !== eloVersion) return
    eloPoints.value = (Array.isArray(history) ? history : [])
      .filter((p) => Number.isFinite(p?.elo) && Number.isFinite(Date.parse(p?.date)))
      .sort((a, b) => Date.parse(a.date) - Date.parse(b.date))
  } catch (e) {
    if (version !== eloVersion) return
    eloPoints.value = []
    eloError.value = (e as Error).message
  } finally {
    if (version === eloVersion) eloLoading.value = false
  }
}
async function loadMatches() {
  const version = ++matchesVersion
  matchesLoading.value = true
  matchesError.value = ''
  matchesUnlinked.value = false
  matches.value = []
  try {
    const data = await store.matches()
    if (version === matchesVersion) matches.value = data
  } catch (e) {
    if (version !== matchesVersion) return
    if (isFaceitUnlinkedError(e)) matchesUnlinked.value = true
    else matchesError.value = (e as Error).message
  } finally {
    if (version === matchesVersion) matchesLoading.value = false
  }
}
const metrics = computed(() => [
  { label: 'K/D ratio', value: stats.value?.kd, icon: Crosshair },
  { label: 'Win rate', value: stats.value?.winRate != null ? stats.value.winRate + '%' : null, icon: Trophy },
  { label: 'Headshots', value: stats.value?.hs != null ? stats.value.hs + '%' : null, icon: Target },
])
const eloChange = computed(() =>
  eloPoints.value.length > 1 ? eloPoints.value[eloPoints.value.length - 1]!.elo - eloPoints.value[0]!.elo : null
)
/** Real W/L results only; matches without a result are never guessed. */
const formMatches = computed(() =>
  matches.value.filter((m) => m.result === 'Victory' || m.result === 'Defeat').slice(0, 5)
)
function shortDate(date: string) {
  return new Date(date).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}
onMounted(() => {
  void loadStats()
  void loadMatches()
})
</script>

<template>
  <section class="page dashboard">
    <div class="player-intro">
      <NuxtLink to="/profile" class="avatar player-avatar" aria-label="Your profile">
        <PlayerAvatar :icon-size="22" />
      </NuxtLink>
      <div class="player-identity">
        <span class="player-kicker">PLAYER DASHBOARD</span>
        <h1><PlayerName tag="span" /></h1>
        <ProfileRetry />
      </div>
      <NuxtLink class="player-profile-link" to="/profile" aria-label="Open profile"><ChevronRight :size="22" /></NuxtLink>
    </div>

    <div v-if="statsUnlinked" class="dashboard-faceit">
      <FaceitEmpty />
    </div>
    <AsyncState v-else :loading="statsLoading" :error="statsError" @retry="loadStats">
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
      <div v-if="stats && (stats.matches || stats.streak)" class="perf-meta">
        <span v-if="stats.matches"><small>MATCHES</small><b>{{ stats.matches }}</b></span>
        <span v-if="stats.streak"><small>WIN STREAK</small><b>{{ stats.streak }}</b></span>
      </div>

      <div class="section-title dashboard-section"><h2>ELO progression</h2><NuxtLink to="/stats">Full history <ChevronRight :size="15" /></NuxtLink></div>
      <div class="dashboard-elo">
        <div v-if="eloLoading" class="skeleton elo-skeleton" role="status">Loading…</div>
        <div v-else-if="eloError" class="elo-error" role="alert">
          <p>{{ eloError }}</p>
          <button type="button" class="button secondary elo-retry" @click="loadElo">Retry</button>
        </div>
        <p v-else-if="!eloPoints.length" class="empty chart-empty">No snapshots in this period yet.</p>
        <p v-else-if="eloPoints.length === 1" class="empty chart-empty">First ELO snapshot recorded. The chart appears after another observation.</p>
        <template v-else>
          <div class="elo-head">
            <span class="elo-change" :class="{ negative: eloChange! < 0, zero: eloChange === 0 }">{{ eloChange! > 0 ? '+' : '' }}{{ eloChange }} ELO</span>
            <span class="elo-range">{{ shortDate(eloPoints[0]!.date) }} – {{ shortDate(eloPoints[eloPoints.length - 1]!.date) }}</span>
          </div>
          <EloSparkline :points="eloPoints" />
          <p class="elo-note">Recorded observations, not per-match changes.</p>
        </template>
      </div>
    </AsyncState>

    <p v-if="matchesUnlinked" class="empty faceit-matches-note">Link FACEIT in Profile to load your match history.</p>
    <AsyncState v-else :loading="matchesLoading" :error="matchesError" @retry="loadMatches">
      <div class="section-title dashboard-section"><h2>Recent matches</h2><NuxtLink to="/matches">View all <ChevronRight :size="15" /></NuxtLink></div>
      <div v-if="formMatches.length" class="match-form" role="group" aria-label="Recent form">
        <span class="match-form-label">FORM</span>
        <span
          v-for="m in formMatches"
          :key="m.id"
          class="form-pill"
          :class="m.result === 'Victory' ? 'win' : 'loss'"
          role="img"
          :aria-label="m.result === 'Victory' ? 'Victory' : 'Defeat'"
        >{{ m.result === 'Victory' ? 'W' : 'L' }}</span>
      </div>
      <div class="match-list dashboard-matches">
        <MatchRow v-for="match in matches.slice(0, 3)" :key="match.id" :match="match" />
        <p v-if="!matches.length" class="empty">No matches recorded yet.</p>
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
