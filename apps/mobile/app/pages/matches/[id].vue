<script setup lang="ts">
import { mapBanner, mapName } from '../../utils/maps'
import type { Match } from '../../../../../packages/types'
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
  players: PlayerLine[]
  eloChange: number | null
  timeline: unknown
}
const route = useRoute(),
  store = useCompanion(),
  match = ref<MatchDetail | null>(null),
  error = ref(''),
  loading = ref(true)
let loadVersion = 0
async function load() {
  const version = ++loadVersion
  // F-04: remember which match this load belongs to. A response is only
  // applied while it is still the latest load AND the route still points
  // at the same match — a previous match's late response can never be
  // shown under a new match's URL.
  const requestedId = String(route.params.id)
  const isCurrent = () => version === loadVersion && String(route.params.id) === requestedId
  loading.value = true
  error.value = ''
  try {
    if (store.demo) {
      const found = store.demoMatches.find((m) => m.id === requestedId)
      if (!found) throw new Error('Sample match not found')
      const data: MatchDetail = {
        ...found,
        players: [
          {
            id: 'sample',
            nickname: 'Demo Player',
            kills: '26',
            deaths: '18',
            assists: '7',
            kd: '1.44',
            hs: '46',
          },
        ],
        eloChange: null,
        timeline: null,
      }
      if (isCurrent()) match.value = data
    } else {
      const data = await store.api<MatchDetail>(
        '/v1/matches/' + encodeURIComponent(requestedId)
      )
      // A newer load (navigation to another match) supersedes this response.
      if (isCurrent()) match.value = data
    }
  } catch (e) {
    if (isCurrent()) error.value = (e as Error).message
  } finally {
    if (isCurrent()) loading.value = false
  }
}
const score = computed(() =>
  typeof match.value?.score === 'object' && match.value.score
    ? Object.values(match.value.score).join(' : ')
    : match.value?.score || '—'
)
// F-04: when the route param changes on this (possibly reused) page
// component, drop the previous match immediately and load the new one —
// onMounted alone would keep showing the previous match.
watch(
  () => route.params.id,
  () => {
    match.value = null
    void load()
  }
)
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(load)
</script>
<template>
  <section class="page">
    <AsyncState :loading="loading" :error="error" @retry="load"
      ><div class="match-hero" :style="mapBanner(match?.map) ? { backgroundImage: `linear-gradient(0deg, #101518ed, #10151870), url(${mapBanner(match?.map)})` } : undefined">
        <span class="eyebrow">{{ store.demo ? 'SAMPLE MATCH' : 'FACEIT MATCH' }}</span>
        <h1>{{ match?.map ? mapName(match.map) : 'Match details' }}</h1>
        <strong :class="{ loss: match?.result === 'Defeat', win: match?.result === 'Victory' }">{{
          match?.result || match?.status || 'Official record'
        }}</strong>
        <div class="scoreboard">{{ score }}</div>
      </div>
      <div class="panel">
        <h2>Match summary</h2>
        <p v-if="match?.date">{{ new Date(match.date * 1000).toLocaleString() }}</p>
        <p class="note">Per-match ELO change and round timeline are unavailable.</p>
        <a
          v-if="!store.demo"
          :href="
            'https://www.faceit.com/en/cs2/room/' + encodeURIComponent(String(route.params.id))
          "
          target="_blank"
          rel="noopener noreferrer"
          class="button primary"
          >Open official match ↗</a
        >
      </div>
      <div v-for="player in match?.players" :key="player.id + (player.map || '')" class="panel">
        <div class="section-title">
          <h2>{{ player.nickname }}</h2>
          <small>{{ player.map || 'Performance' }}</small>
        </div>
        <div class="stat-grid">
          <div class="stat-card">
            <small>Kills</small><strong>{{ player.kills ?? '—' }}</strong>
          </div>
          <div class="stat-card">
            <small>Deaths</small><strong>{{ player.deaths ?? '—' }}</strong>
          </div>
          <div class="stat-card">
            <small>Assists</small><strong>{{ player.assists ?? '—' }}</strong>
          </div>
        </div>
        <p class="note">K/D {{ player.kd ?? '—' }} · Headshots {{ player.hs ?? '—' }}%</p>
      </div>
      <p v-if="!match?.players.length" class="empty">
        Individual statistics are not available for this match.
      </p></AsyncState
    >
  </section>
</template>
