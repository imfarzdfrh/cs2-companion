<script setup lang="ts">
import { ExternalLink } from 'lucide-vue-next'
import { mapBanner, mapName } from '../../utils/maps'
import { scoreDisplay } from '../../utils/score'
import { statNumber, statPercent, statText } from '../../utils/stats'
import type { Match } from '../../../../../packages/types'
import { isFaceitUnlinkedError } from '../../utils/session'
interface PlayerLine {
  id: string
  nickname: string
  map?: string
  mapNumber?: number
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
  unlinked = ref(false),
  loading = ref(true)
let loadVersion = 0
async function load() {
  const version = ++loadVersion
  // Remember which match this load belongs to: a response is applied only
  // while it is still the latest load AND the route still points at the
  // same match, so a previous match can never appear under a new URL.
  const requestedId = String(route.params.id)
  const isCurrent = () => version === loadVersion && String(route.params.id) === requestedId
  loading.value = true
  error.value = ''
  unlinked.value = false
  match.value = null
  try {
    const data = await store.api<MatchDetail>('/v1/matches/' + encodeURIComponent(requestedId))
    // A newer load (navigation to another match) supersedes this response.
    if (isCurrent()) match.value = data
  } catch (e) {
    if (isCurrent()) {
      if (isFaceitUnlinkedError(e)) unlinked.value = true
      else error.value = (e as Error).message
    }
  } finally {
    if (isCurrent()) loading.value = false
  }
}
const score = computed(() => scoreDisplay(match.value?.score, match.value?.playerSide))
const playedAt = computed(() => {
  const date = match.value?.date ? new Date(match.value.date * 1000) : null
  return date && Number.isFinite(date.getTime())
    ? date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    : ''
})
const heroStyle = computed(() => {
  const banner = mapBanner(match.value?.map)
  // A heavy scrim keeps text readable over any part of the map photo.
  return banner
    ? { backgroundImage: `linear-gradient(180deg, #0e1218c2, #0e1218e6), url(${banner})` }
    : undefined
})
const faceitId = computed(() => store.profile?.faceitId)
const isMe = (player: PlayerLine) => !!faceitId.value && player.id === faceitId.value
// A series reports one row per player per map; within a map, most kills first.
// The map number keeps a map that was played twice apart.
const groups = computed(() => {
  const byMap = new Map<string, PlayerLine[]>()
  for (const player of match.value?.players ?? []) {
    const key = String(player.mapNumber ?? player.map ?? '')
    if (!byMap.has(key)) byMap.set(key, [])
    byMap.get(key)!.push(player)
  }
  return [...byMap].map(([key, rows]) => {
    const { map, mapNumber } = rows[0]!
    const title = [mapNumber && 'Map ' + mapNumber, map && mapName(map)].filter(Boolean)
    return {
      key,
      title: title.join(' · ') || mapName(map),
      rows: [...rows].sort((a, b) => (statNumber(b.kills) ?? -1) - (statNumber(a.kills) ?? -1)),
    }
  })
})
const mine = computed(() => {
  const own = groups.value.length === 1 ? groups.value[0]!.rows.filter(isMe) : []
  const me = own.length === 1 ? own[0] : undefined
  return me
    ? [
        { label: 'Kills', value: statText(me.kills) },
        { label: 'Deaths', value: statText(me.deaths) },
        { label: 'Assists', value: statText(me.assists) },
        { label: 'K/D ratio', value: statText(me.kd) },
        { label: 'Headshots', value: statPercent(me.hs) },
      ]
    : []
})
// On param change (this page component may be reused), drop the previous
// match immediately instead of showing it under the new match's URL.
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
    <FaceitEmpty v-if="unlinked" />
    <AsyncState
      v-else
      :loading="loading"
      :error="error"
      variant="detail"
      title="Couldn’t load this match"
      @retry="load"
    >
      <div class="match-hero" :style="heroStyle">
        <span class="hero-eyebrow">FACEIT match</span>
        <h1>{{ match?.map ? mapName(match.map) : 'Match details' }}</h1>
        <strong
          class="result-pill"
          :class="{ loss: match?.result === 'Defeat', win: match?.result === 'Victory' }"
          >{{ match?.result || match?.status || 'Official record' }}</strong
        >
        <div class="scoreboard">{{ score.text }}</div>
        <span v-if="score.order === 'player'" class="score-note">Your team first</span>
        <span v-else-if="score.order === 'unknown'" class="score-note">
          Your side is unknown · FACEIT team order
        </span>
        <span v-if="playedAt" class="hero-date">{{ playedAt }}</span>
      </div>

      <div v-if="mine.length" class="panel my-performance">
        <div class="panel-heading"><h2>Your performance</h2></div>
        <div class="stat-board lifetime">
          <div v-for="metric in mine" :key="metric.label" class="stat-card">
            <small>{{ metric.label }}</small>
            <strong>{{ metric.value ?? '—' }}</strong>
          </div>
        </div>
      </div>

      <div v-for="group in groups" :key="group.key" class="panel table-panel">
        <div class="panel-heading">
          <h2>Scoreboard</h2>
          <small v-if="groups.length > 1">{{ group.title }}</small>
        </div>
        <table class="player-table">
          <caption class="sr-only">
            Player statistics{{
              groups.length > 1 ? ', ' + group.title : ''
            }}, most kills first
          </caption>
          <thead>
            <tr>
              <th scope="col">Player</th>
              <th scope="col"><abbr title="Kills">K</abbr></th>
              <th scope="col"><abbr title="Deaths">D</abbr></th>
              <th scope="col"><abbr title="Assists">A</abbr></th>
              <th scope="col">K/D</th>
              <th scope="col"><abbr title="Headshot percentage">HS%</abbr></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(player, index) in group.rows"
              :key="player.id + index"
              :class="{ 'is-me': isMe(player) }"
            >
              <th scope="row">
                <span>{{ player.nickname }}</span>
                <span v-if="isMe(player)" class="you-tag">You</span>
              </th>
              <td>{{ statText(player.kills) ?? '—' }}</td>
              <td>{{ statText(player.deaths) ?? '—' }}</td>
              <td>{{ statText(player.assists) ?? '—' }}</td>
              <td>{{ statText(player.kd) ?? '—' }}</td>
              <td>{{ statPercent(player.hs) ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!match?.players?.length" class="empty">
        Individual statistics are not available for this match.
      </p>

      <div class="detail-actions">
        <p class="fine-print">Per-match ELO change and round timeline are unavailable.</p>
        <a
          :href="
            'https://www.faceit.com/en/cs2/room/' + encodeURIComponent(String(route.params.id))
          "
          target="_blank"
          rel="noopener noreferrer"
          class="button secondary"
          >Open official match <ExternalLink :size="16" aria-hidden="true"
        /></a>
      </div>
    </AsyncState>
  </section>
</template>
