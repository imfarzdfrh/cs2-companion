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
let statsVersion = 0
let matchesVersion = 0
let statsLoaded = false
let matchesLoaded = false
/**
 * Loads FACEIT stats. With `background` (pull-to-refresh) the current stats
 * stay on screen while the new answer is fetched and only a genuine first
 * load shows the skeleton; a failed background refresh keeps the old stats
 * and resolves false so the indicator reports the failure.
 */
async function loadStats(background = false): Promise<boolean> {
  const version = ++statsVersion
  const steamId = store.profile?.steamId
  const isCurrent = () => version === statsVersion && steamId === store.profile?.steamId
  const keepCurrent = background && statsLoaded
  statsLoading.value = !keepCurrent
  if (!keepCurrent) {
    statsError.value = ''
    statsUnlinked.value = false
    stats.value = null
  }
  try {
    const data = await store.stats()
    if (!isCurrent()) return false
    stats.value = data
    statsError.value = ''
    statsUnlinked.value = false
    statsLoaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (isFaceitUnlinkedError(e)) {
      // A definitive answer from the server, not a failed refresh.
      statsUnlinked.value = true
      statsError.value = ''
      statsLoaded = true
      if (!keepCurrent) stats.value = null
      return true
    }
    if (!keepCurrent) statsError.value = (e as Error).message
    return false
  } finally {
    if (version === statsVersion) statsLoading.value = false
  }
}
async function loadMatches(background = false): Promise<boolean> {
  const version = ++matchesVersion
  const steamId = store.profile?.steamId
  const isCurrent = () => version === matchesVersion && steamId === store.profile?.steamId
  const keepCurrent = background && matchesLoaded
  matchesLoading.value = !keepCurrent
  if (!keepCurrent) {
    matchesError.value = ''
    matchesUnlinked.value = false
    matches.value = []
  }
  try {
    const data = await store.matches()
    if (!isCurrent()) return false
    matches.value = data
    matchesError.value = ''
    matchesUnlinked.value = false
    matchesLoaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (isFaceitUnlinkedError(e)) {
      matchesUnlinked.value = true
      matchesError.value = ''
      matchesLoaded = true
      if (!keepCurrent) matches.value = []
      return true
    }
    if (!keepCurrent) matchesError.value = (e as Error).message
    return false
  } finally {
    if (version === matchesVersion) matchesLoading.value = false
  }
}
/** Pull-to-refresh: both dashboard sections reload in parallel. */
async function refreshHome(): Promise<boolean> {
  const [statsUpdated, matchesUpdated] = await Promise.all([
    loadStats(true),
    loadMatches(true),
  ])
  return statsUpdated && matchesUpdated
}
const metrics = computed(() => [
  { label: 'K/D ratio', value: stats.value?.kd, icon: Crosshair },
  { label: 'Win rate', value: stats.value?.winRate != null ? stats.value.winRate + '%' : null, icon: Trophy },
  { label: 'Headshots', value: stats.value?.hs != null ? stats.value.hs + '%' : null, icon: Target },
])
// The newest loaded matches, in order. A match without a known result keeps
// its place as unknown: it is neither skipped nor counted as a loss.
const recentForm = computed(() =>
  matches.value
    .slice(0, 5)
    .map((match) =>
      match.result === 'Victory' ? 'win' : match.result === 'Defeat' ? 'loss' : 'unknown'
    )
)
const showForm = computed(() => recentForm.value.some((outcome) => outcome !== 'unknown'))
const formMarks = { win: 'W', loss: 'L', unknown: '–' }
const formLabel = computed(() => {
  const count = recentForm.value.length
  const scope = count === 1 ? 'Latest match' : `Last ${count} matches, newest first`
  const outcomes = recentForm.value.map((o) => (o === 'unknown' ? 'unknown result' : o))
  return `${scope}: ${outcomes.join(', ')}`
})
onBeforeUnmount(() => {
  statsVersion += 1
  matchesVersion += 1
})
onMounted(() => {
  void loadStats()
  void loadMatches()
})
</script>

<template>
  <PullToRefresh :refresh="refreshHome" :disabled="statsLoading || matchesLoading">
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
    </AsyncState>

    <p v-if="matchesUnlinked" class="empty faceit-matches-note">Link FACEIT in Profile to load your match history.</p>
    <AsyncState
      v-else
      :loading="matchesLoading"
      :error="matchesError"
      title="Couldn’t load recent matches"
      @retry="loadMatches"
    >
      <div class="section-title dashboard-section recent-matches-heading">
        <h2>Recent matches</h2>
        <span v-if="showForm" class="form-strip" role="img" :aria-label="formLabel">
          <i v-for="(outcome, index) in recentForm" :key="index" :class="outcome">{{ formMarks[outcome] }}</i>
        </span>
        <NuxtLink to="/matches">View all <ChevronRight :size="15" aria-hidden="true" /></NuxtLink>
      </div>
      <div class="match-list dashboard-matches recent-matches-list pro-match-list">
        <RecentMatchRow v-for="match in matches.slice(0, 3)" :key="match.id" :match="match" />
        <p v-if="!matches.length" class="empty">No matches recorded yet.</p>
      </div>
    </AsyncState>

    <NuxtLink to="/inventory/catalog" class="catalog-promo">
      <div><span>SKIN CATALOG</span><h2>Explore the collection</h2><p>Browse skins <ArrowUpRight :size="14" /></p></div>
      <img src="/skins/ak47-redline.png" alt="" loading="lazy" />
    </NuxtLink>
    <NuxtLink class="companion-callout" to="/companion">
      <span class="status-dot muted" /><div><strong>Match companion</strong><p>Check available features</p></div><ChevronRight :size="18" />
    </NuxtLink>
    </section>
  </PullToRefresh>
</template>
