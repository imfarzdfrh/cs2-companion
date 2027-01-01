<script setup lang="ts">
import { ExternalLink, UsersRound } from 'lucide-vue-next'
import { scoreDisplay } from '../../utils/score'
import { mapBanner, mapName } from '../../utils/maps'
import type { Match } from '../../../../../packages/types'
import { isFaceitUnlinkedError } from '../../utils/session'
interface PlayerLine {
  id: string
  nickname: string
  map?: string
  kills: string | null
  deaths: string | null
  assists: string | null
  kd: string | null
  hs: string | null
}
interface MatchDetail extends Match {
  playerSide?: 'faction1' | 'faction2' | null
  players: PlayerLine[]
  eloChange: number | null
  timeline: unknown
}
const route = useRoute(),
  store = useCompanion(),
  match = ref<MatchDetail | null>(null),
  error = ref(''),
  unlinked = ref(false),
  loading = ref(true)
let loadVersion = 0
let loaded = false
/**
 * Loads this match. Pull-to-refresh (`background`) keeps the report on
 * screen while it revalidates and reports failure honestly; the route +
 * version guard means a stale answer can never land under another match.
 */
async function load(background = false): Promise<boolean> {
  const version = ++loadVersion
  // Remember which match this load belongs to: a response is applied only
  // while it is still the latest load AND the route still points at the
  // same match, so a previous match can never appear under a new URL.
  const requestedId = String(route.params.id)
  const steamId = store.profile?.steamId
  const isCurrent = () =>
    version === loadVersion &&
    String(route.params.id) === requestedId &&
    steamId === store.profile?.steamId
  const keepCurrent = background && loaded
  loading.value = !keepCurrent
  if (!keepCurrent) {
    error.value = ''
    unlinked.value = false
    match.value = null
  }
  try {
    const data = await store.api<MatchDetail>(
      '/v1/matches/' + encodeURIComponent(requestedId)
    )
    // A newer load (navigation to another match) supersedes this response.
    if (!isCurrent()) return false
    match.value = data
    error.value = ''
    unlinked.value = false
    loaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (isFaceitUnlinkedError(e)) {
      unlinked.value = true
      loaded = true
      if (!keepCurrent) match.value = null
      return true
    }
    if (!keepCurrent) error.value = (e as Error).message
    return false
  } finally {
    if (isCurrent()) loading.value = false
  }
}
const score = computed(() => scoreDisplay(match.value?.score, match.value?.playerSide))
const banner = computed(() => mapBanner(match.value?.map))
const played = computed(() => {
  const date = match.value?.date
  return date != null && Number.isFinite(date) ? new Date(date * 1000).toLocaleString(undefined, {
    dateStyle: 'medium', timeStyle: 'short',
  }) : ''
})
// On param change (this page component may be reused), drop the previous
// match immediately instead of showing it under the new match's URL.
watch(() => route.params.id, () => {
  match.value = null
  void load()
})
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(load)
</script>
<template>
  <PullToRefresh :refresh="() => load(true)" :disabled="loading">
    <section class="page">
    <FaceitEmpty v-if="unlinked" />
    <AsyncState v-else :loading="loading" :error="error" @retry="load">
      <header class="match-hero">
        <img v-if="banner" :src="banner" alt="">
        <div class="report-meta">
          <span>FACEIT</span>
          <strong :data-result="match?.result">{{ match?.result || match?.status || 'Official record' }}</strong>
        </div>
        <div class="report-summary">
          <div>
            <h1>{{ match?.map ? mapName(match.map) : 'Match details' }}</h1>
            <p v-if="played">{{ played }}</p>
          </div>
          <div class="rounds">
            <b class="scoreboard">{{ score.text }}</b>
            <p v-if="score.order !== 'none'">{{ score.order === 'player' ? 'Your team first' : 'Side unknown' }}</p>
          </div>
        </div>
      </header>

      <a
        :href="'https://www.faceit.com/en/cs2/room/' + encodeURIComponent(String(route.params.id))"
        target="_blank" rel="noopener noreferrer" class="room"
      >Open official match <ExternalLink :size="17" aria-hidden="true" /></a>

      <h2 class="roster-title"><UsersRound :size="20" aria-hidden="true" /> Player performance</h2>
      <table v-if="match?.players?.length" aria-label="Player performance">
        <thead>
          <tr>
            <th scope="col">Player</th>
            <th scope="col" aria-label="Kills">K</th>
            <th scope="col" aria-label="Deaths">D</th>
            <th scope="col" aria-label="Assists">A</th>
            <th scope="col">K/D</th>
            <th scope="col" aria-label="Headshot percentage">HS%</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(player, index) in match.players" :key="[player.id, player.map, index].join(':')">
            <th scope="row">
              {{ player.nickname || '—' }}
              <small v-if="player.map">{{ mapName(player.map) }}</small>
            </th>
            <td>{{ player.kills ?? '—' }}</td>
            <td>{{ player.deaths ?? '—' }}</td>
            <td>{{ player.assists ?? '—' }}</td>
            <td>{{ player.kd ?? '—' }}</td>
            <td>{{ player.hs ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty panel">Individual statistics are not available for this match.</p>
    </AsyncState>
    </section>
  </PullToRefresh>
</template>

<style scoped>
.match-hero {
  isolation: isolate;
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: clamp(200px, 58vw, 260px);
  padding: 16px;
  margin: 0;
  background: #182232;
  text-align: left;
}
.match-hero img, .match-hero::before {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  z-index: -2;
}
.match-hero::before {
  content: '';
  z-index: -1;
  background: linear-gradient(#080e1baa, transparent 34%, #080e1bd9 76%, #080e1b);
}
.report-meta, .report-summary, .room {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  overflow-wrap: anywhere;
}
.report-meta { font-size: 15px; font-weight: 700; letter-spacing: .08em; }
.report-meta strong { padding: 5px 12px; border-radius: 6px; background: #131b29; letter-spacing: .02em; }
[data-result="Victory"] { color: #5ce5ba; }
[data-result="Defeat"] { color: #ff978c; }
.report-summary { margin-top: 40px; align-items: flex-end; }
.report-summary h1 { margin: 0; font-size: 34px; line-height: 1.1; color: white; }
.report-summary p { margin: 5px 0 0; color: #d7dce5; font-size: 14px; }
.rounds { text-align: right; }
.scoreboard { display: block; margin: 0; color: white; font-size: clamp(36px, 11vw, 50px); line-height: 1; letter-spacing: -.02em; }
.room { margin: 10px 0 24px; padding: 12px 16px; border-radius: 12px; background: var(--surface); color: var(--gold); font-weight: 600; min-height: 48px; }
.roster-title { display: flex; align-items: center; gap: 8px; font-size: 20px; margin-bottom: 12px; }
.roster-title svg { color: var(--gold); }
table { width: 100%; table-layout: fixed; border-spacing: 0; border-collapse: separate; border-radius: 13px; overflow: hidden; background: var(--surface); font-variant-numeric: tabular-nums; }
th, td { padding: 12px 2px; text-align: center; font-size: 15px; overflow-wrap: anywhere; }
thead { background: var(--panel); color: var(--muted); }
th:first-child { width: 36%; padding-left: 10px; text-align: left; }
th:nth-child(5), th:nth-child(6) { width: 16%; }
tbody tr + tr > * { border-top: 1px solid var(--border); }
td:nth-child(5) { color: var(--gold); font-weight: 700; }
small { display: block; color: var(--muted); font-weight: 400; }
</style>
