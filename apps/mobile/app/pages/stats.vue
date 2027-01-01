<script setup lang="ts">
import type { Stats } from '../../../../packages/types'
import { isFaceitUnlinkedError } from '../utils/session'
const store = useCompanion(),
  data = ref<Stats | null>(null),
  days = ref(30),
  points = ref<{ elo: number; date: string }[]>([]),
  error = ref(''),
  unlinked = ref(false),
  loading = ref(true)
let loadVersion = 0
let loaded = false
/**
 * Loads stats plus the selected period's ELO snapshots. A pull-to-refresh
 * (`background`) keeps the visible stats and chart while fetching, keeps
 * them on failure, and resolves false so the indicator can say so.
 */
async function load(background = false): Promise<boolean> {
  const version = ++loadVersion
  const steamId = store.profile?.steamId
  const isCurrent = () => version === loadVersion && steamId === store.profile?.steamId
  const keepCurrent = background && loaded
  loading.value = !keepCurrent
  if (!keepCurrent) {
    error.value = ''
    unlinked.value = false
  }
  try {
    const stats = await store.stats()
    if (!isCurrent()) return false
    data.value = stats
    error.value = ''
    unlinked.value = false
    const history = await store.api<{ elo: number; date: string }[]>(
      '/v1/snapshots?days=' + days.value
    )
    if (!isCurrent()) return false
    points.value = (Array.isArray(history) ? history : [])
      .filter((p) => Number.isFinite(p?.elo) && Number.isFinite(Date.parse(p?.date)))
      .sort((a, b) => Date.parse(a.date) - Date.parse(b.date))
    loaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (isFaceitUnlinkedError(e)) {
      unlinked.value = true
      loaded = true
      if (!keepCurrent) {
        data.value = null
        points.value = []
      }
      return true
    }
    if (!keepCurrent) {
      data.value = null
      points.value = []
      error.value = (e as Error).message
    }
    return false
  } finally {
    if (version === loadVersion) loading.value = false
  }
}
const coordinates = computed(() => {
  const values = points.value.map((p) => p.elo)
  if (!values.length) return []
  const min = Math.min(...values) - 20, max = Math.max(...values) + 20
  const start = Date.parse(points.value[0]!.date), end = Date.parse(points.value[points.value.length - 1]!.date)
  return points.value.map((p, i) => ({
    x: start === end ? 20 + (i * 300) / Math.max(1, values.length - 1) : 20 + ((Date.parse(p.date) - start) / (end - start)) * 300,
    y: 135 - ((p.elo - min) / (max - min)) * 105,
    elo: p.elo,
    date: p.date,
  }))
})
const line = computed(() => coordinates.value.map((p) => `${p.x},${p.y}`).join(' '))
const change = computed(() => points.value.length > 1 ? points.value[points.value.length - 1]!.elo - points.value[0]!.elo : null)
function shortDate(date: string) {
  return new Date(date).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(() => {
  void load()
})
watch(days, () => {
  void load()
})
</script>
<template>
  <PullToRefresh :refresh="() => load(true)" :disabled="loading">
    <section class="page">
    <span class="eyebrow">FACEIT</span>
    <h1>Your progress</h1>

    <template v-if="unlinked && !loading && !error">
      <FaceitEmpty />
    </template>
    <template v-else>
      <p class="period-label">ELO history period</p>
      <div class="segmented" role="group" aria-label="ELO history period">
        <button
          v-for="period in [
            { v: 7, t: '7 days' },
            { v: 30, t: '30 days' },
            { v: 90, t: '90 days' },
            { v: 0, t: 'All time' },
          ]"
          :key="period.v"
          :class="{ active: days === period.v }"
          :aria-pressed="days === period.v"
          @click="days = period.v"
        >
          {{ period.t }}
        </button>
      </div>
      <AsyncState :loading="loading" :error="error" @retry="load"
        ><RankDisplay :level="data?.level ?? null" :elo="data?.elo ?? null" compact />
        <div class="panel chart-panel">
          <div class="section-title"><h2>ELO history</h2></div>
          <div class="chart-summary">
            <span v-if="change !== null" class="elo-change" :class="{ negative: change < 0 }">{{ change > 0 ? '+' : '' }}{{ change }} ELO <small>in selected period</small></span>
          </div>
          <svg
            v-if="points.length > 1"
            viewBox="0 0 340 160"
            role="img"
            aria-label="ELO snapshot history"
          >
            <defs>
              <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                <stop stop-color="#f2a633" stop-opacity=".3" />
                <stop offset="1" stop-color="#f2a633" stop-opacity="0" />
              </linearGradient>
            </defs>
            <path d="M20 40H320 M20 85H320 M20 130H320" stroke="currentColor" opacity=".09" />
            <polygon :points="'20,155 ' + line + ' 320,155'" fill="url(#area)" />
            <polyline
              :points="line"
              fill="none"
              stroke="#f2a633"
              stroke-width="3"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
            <circle v-for="(point, index) in coordinates" :key="index" :cx="point.x" :cy="point.y" r="3" fill="#f2a633"><title>{{ shortDate(point.date) }}: {{ point.elo }} ELO</title></circle>
          </svg>
          <div v-if="points.length > 1" class="chart-dates"><span>{{ shortDate(points[0]!.date) }}</span><span>{{ shortDate(points[points.length - 1]!.date) }}</span></div>
          <p v-else class="empty chart-empty">
            {{ points.length === 1 ? 'First ELO snapshot recorded. The chart appears after another observation.' : 'No snapshots in this period yet.' }}
          </p>
          <p class="fine-print">
            ELO is recorded at sync time, not after every match.
          </p>
        </div>
        <h2 class="lifetime">Lifetime stats</h2>
        <div class="stat-grid lifetime-grid">
          <div
            v-for="metric in [
              { label: 'K/D ratio', value: data?.kd },
              { label: 'Win rate', value: data?.winRate != null ? data.winRate + '%' : null },
              { label: 'Headshots', value: data?.hs != null ? data.hs + '%' : null },
              { label: 'Matches', value: data?.matches },
              { label: 'Win streak', value: data?.streak },
            ]"
            :key="metric.label"
            class="stat-card"
          >
            <small>{{ metric.label }}</small
            ><strong>{{ metric.value ?? '—' }}</strong>
          </div>
        </div>
      </AsyncState>
    </template>
    </section>
  </PullToRefresh>
</template>

<style scoped>
.period-label, .lifetime {
  margin: 22px 0 10px;
  font-weight: 700;
  font-size: 17px;
  color: var(--text);
}
.segmented {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  padding: 4px;
  gap: 2px;
  background: var(--surface);
  border-radius: 14px;
}
.segmented button { min-height: 44px; padding: 4px 2px; font-size: 14px; border-radius: 10px; }
.segmented button:not(.active) { background: transparent; color: var(--muted); border-color: transparent; }
.segmented button.active { background: #ffce32; border-color: transparent; color: #14171c; }
.chart-panel { background: linear-gradient(155deg, color-mix(in srgb, var(--gold) 7%, var(--surface)), var(--surface) 60%); }
.chart-dates, .fine-print { font-size: 13px; color: var(--muted); }
.lifetime-grid { grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; }
.stat-card { grid-column: span 2; border-radius: 13px; padding: 14px 8px; }
.stat-card:nth-child(n+4) { grid-column: span 3; }
.stat-card::before { display: none; }
.stat-card small { font-size: 14px; }
.stat-card strong { font-size: clamp(20px, 6vw, 28px); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
</style>
