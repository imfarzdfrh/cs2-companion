<script setup lang="ts">
import { Box, ChevronRight, Radio } from 'lucide-vue-next'
import type { Stats, Match } from '../../../../packages/types'
import { isFaceitUnlinkedError } from '../utils/session'
import { statPercent, statText } from '../utils/stats'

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
async function loadStats() {
  const version = ++statsVersion
  statsLoading.value = true
  statsError.value = ''
  statsUnlinked.value = false
  stats.value = null
  try {
    const data = await store.stats()
    if (version === statsVersion) stats.value = data
  } catch (e) {
    if (version !== statsVersion) return
    if (isFaceitUnlinkedError(e)) statsUnlinked.value = true
    else statsError.value = (e as Error).message
  } finally {
    if (version === statsVersion) statsLoading.value = false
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
  { label: 'K/D ratio', value: statText(stats.value?.kd) },
  { label: 'Win rate', value: statPercent(stats.value?.winRate) },
  { label: 'Headshots', value: statPercent(stats.value?.hs) },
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
onMounted(() => {
  void loadStats()
  void loadMatches()
})
</script>

<template>
  <section class="page dashboard">
    <div class="player-intro">
      <NuxtLink to="/profile" class="avatar player-avatar" aria-label="Your profile">
        <img v-if="store.profile?.avatar" :src="store.profile.avatar" alt="" />
        <span v-else>{{ (store.profile?.nickname || 'Player').charAt(0).toUpperCase() }}</span>
      </NuxtLink>
      <div class="player-identity">
        <h1>{{ store.profile?.nickname || 'Player' }}</h1>
        <span class="player-meta">Signed in with Steam</span>
      </div>
    </div>

    <div v-if="statsUnlinked" class="dashboard-faceit">
      <FaceitEmpty />
    </div>
    <AsyncState
      v-else
      :loading="statsLoading"
      :error="statsError"
      variant="rating"
      title="Couldn’t load your rating"
      @retry="loadStats"
    >
      <!-- No aria-label: the card's visible rating text must stay the accessible name (WCAG 2.5.3). -->
      <NuxtLink to="/stats" class="rank-link">
        <RankDisplay
          :level="stats?.level ?? null"
          :elo="stats?.elo ?? null"
          :handle="stats?.nickname"
        />
      </NuxtLink>
      <div class="section-title dashboard-section">
        <h2>Performance</h2>
        <NuxtLink to="/stats">All stats <ChevronRight :size="15" aria-hidden="true" /></NuxtLink>
      </div>
      <div class="stat-board dashboard-metrics">
        <div v-for="metric in metrics" :key="metric.label" class="stat-card">
          <small>{{ metric.label }}</small>
          <strong>{{ metric.value ?? '—' }}</strong>
        </div>
      </div>
    </AsyncState>

    <p v-if="matchesUnlinked" class="empty faceit-matches-note">
      Link FACEIT in Profile to load your match history.
    </p>
    <AsyncState
      v-else
      :loading="matchesLoading"
      :error="matchesError"
      title="Couldn’t load recent matches"
      @retry="loadMatches"
    >
      <div class="section-title dashboard-section">
        <h2>Recent matches</h2>
        <span v-if="showForm" class="form-strip" role="img" :aria-label="formLabel">
          <i v-for="(outcome, index) in recentForm" :key="index" :class="outcome">{{
            formMarks[outcome]
          }}</i>
        </span>
        <NuxtLink to="/matches">View all <ChevronRight :size="15" aria-hidden="true" /></NuxtLink>
      </div>
      <div class="match-list dashboard-matches">
        <MatchRow v-for="match in matches.slice(0, 3)" :key="match.id" :match="match" />
        <p v-if="!matches.length" class="empty">No matches recorded yet.</p>
      </div>
    </AsyncState>

    <div class="link-list">
      <NuxtLink to="/inventory">
        <Box :size="20" aria-hidden="true" />
        <span><strong>Skin catalog</strong><small>Browse CS2 weapon skins</small></span>
        <ChevronRight :size="16" aria-hidden="true" />
      </NuxtLink>
      <NuxtLink to="/companion">
        <Radio :size="20" aria-hidden="true" />
        <span
          ><strong>Match companion</strong><small>Connection and supported features</small></span
        >
        <ChevronRight :size="16" aria-hidden="true" />
      </NuxtLink>
    </div>
  </section>
</template>
