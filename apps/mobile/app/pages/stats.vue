<script setup lang="ts">
import { ChevronDown, Minus, TrendingDown, TrendingUp } from 'lucide-vue-next'
import type { Stats } from '../../../../packages/types'
import { mapStatGroups } from '../utils/maps'
import { statNumber, statPercent, statText } from '../utils/stats'
import { isFaceitUnlinkedError } from '../utils/session'

type Snapshot = { elo: number; date: string }

const periods = [
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 0, label: 'All time' },
]
const chart = { width: 320, height: 140, pad: 8 }

const store = useCompanion()
const data = ref<Stats | null>(null)
const loading = ref(true)
const error = ref('')
const unlinked = ref(false)
const days = ref(30)
const points = ref<Snapshot[]>([])
const historyLoading = ref(true)
const historyError = ref('')
// Requests are versioned so a slow, superseded response is ignored.
let statsVersion = 0
let historyVersion = 0

async function load() {
  const version = ++statsVersion
  loading.value = true
  error.value = ''
  unlinked.value = false
  try {
    const stats = await store.stats()
    if (version !== statsVersion) return
    data.value = stats
    // After stats, because the stats request records the latest snapshot.
    void loadHistory()
  } catch (e) {
    if (version !== statsVersion) return
    data.value = null
    if (isFaceitUnlinkedError(e)) unlinked.value = true
    else error.value = (e as Error).message
  } finally {
    if (version === statsVersion) loading.value = false
  }
}

async function loadHistory() {
  const version = ++historyVersion
  historyLoading.value = true
  historyError.value = ''
  try {
    const history = await store.api<Snapshot[]>('/v1/snapshots?days=' + days.value)
    if (version !== historyVersion) return
    points.value = (Array.isArray(history) ? history : [])
      .filter((p) => Number.isFinite(p?.elo) && Number.isFinite(Date.parse(p?.date)))
      .sort((a, b) => Date.parse(a.date) - Date.parse(b.date))
  } catch (e) {
    if (version !== historyVersion) return
    points.value = []
    if (isFaceitUnlinkedError(e)) unlinked.value = true
    else historyError.value = (e as Error).message
  } finally {
    if (version === historyVersion) historyLoading.value = false
  }
}

const count = (value?: string | null) => statNumber(value)?.toLocaleString('en-US')
const lifetime = computed(() => [
  { label: 'K/D ratio', value: statText(data.value?.kd) },
  { label: 'Win rate', value: statPercent(data.value?.winRate) },
  { label: 'Headshots', value: statPercent(data.value?.hs) },
  { label: 'Matches', value: count(data.value?.matches) },
  { label: 'Win streak', value: statText(data.value?.streak) },
])
const mapGroups = computed(() => mapStatGroups(data.value?.maps))

const range = computed(() => {
  const values = points.value.map((p) => p.elo)
  return { min: Math.min(...values), max: Math.max(...values) }
})
const flat = computed(() => range.value.min === range.value.max)
const coordinates = computed(() => {
  const total = points.value.length
  if (!total) return []
  const { width, height, pad } = chart
  const { min, max } = range.value
  const start = Date.parse(points.value[0]!.date)
  const end = Date.parse(points.value[total - 1]!.date)
  return points.value.map((p, i) => {
    const progress =
      start === end ? i / Math.max(1, total - 1) : (Date.parse(p.date) - start) / (end - start)
    return {
      x: pad + progress * (width - pad * 2),
      y: flat.value
        ? height / 2
        : height - pad - ((p.elo - min) / (max - min)) * (height - pad * 2),
      elo: p.elo,
      date: p.date,
    }
  })
})
const line = computed(() => coordinates.value.map((p) => `${p.x},${p.y}`).join(' '))
const area = computed(() => {
  const first = coordinates.value[0]
  const last = coordinates.value[coordinates.value.length - 1]
  return first && last ? `${first.x},${chart.height} ${line.value} ${last.x},${chart.height}` : ''
})
const change = computed(() =>
  points.value.length > 1 ? points.value[points.value.length - 1]!.elo - points.value[0]!.elo : null
)
const newestFirst = computed(() => [...points.value].reverse())

function elo(value: number) {
  return value.toLocaleString('en-US')
}
function shortDate(date: string) {
  return new Date(date).toLocaleDateString(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}
const periodGroup = ref<HTMLElement>()
async function showAllTime() {
  days.value = 0
  // The button that was pressed disappears, so move focus to the chosen period.
  await nextTick()
  periodGroup.value?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus()
}
onMounted(load)
watch(days, loadHistory)
</script>
<template>
  <section class="page">
    <h1>Your progress</h1>
    <FaceitEmpty v-if="unlinked" />
    <AsyncState
      v-else
      :loading="loading"
      :error="error"
      variant="stats"
      title="Couldn’t load your stats"
      @retry="load"
    >
      <RankDisplay
        :level="data?.level ?? null"
        :elo="data?.elo ?? null"
        :handle="data?.nickname"
        compact
      />

      <div class="panel chart-card">
        <div class="panel-heading"><h2>ELO history</h2></div>
        <div ref="periodGroup" class="segmented" role="group" aria-label="ELO history period">
          <button
            v-for="period in periods"
            :key="period.days"
            type="button"
            :class="{ active: days === period.days }"
            :aria-pressed="days === period.days"
            @click="days = period.days"
          >
            {{ period.label }}
          </button>
        </div>
        <AsyncState
          :loading="historyLoading"
          :error="historyError"
          variant="block"
          title="Couldn’t load ELO history"
          @retry="loadHistory"
        >
          <template v-if="points.length > 1">
            <p class="elo-summary">
              <span
                v-if="change !== null"
                class="elo-change"
                :class="{ negative: change < 0, flat: change === 0 }"
              >
                <TrendingUp v-if="change > 0" :size="18" aria-hidden="true" />
                <TrendingDown v-else-if="change < 0" :size="18" aria-hidden="true" />
                <Minus v-else :size="18" aria-hidden="true" />
                {{ change > 0 ? '+' : '' }}{{ change }} ELO
              </span>
              <small>across {{ points.length }} snapshots</small>
            </p>
            <div class="elo-plot">
              <div class="elo-axis" :class="{ single: flat }" aria-hidden="true">
                <span>{{ elo(range.max) }}</span>
                <span v-if="!flat">{{ elo(range.min) }}</span>
              </div>
              <svg
                :viewBox="`0 0 ${chart.width} ${chart.height}`"
                role="img"
                aria-label="ELO snapshot history"
              >
                <path
                  class="elo-grid"
                  :d="`M0 ${chart.pad}H${chart.width} M0 ${chart.height / 2}H${chart.width} M0 ${chart.height - chart.pad}H${chart.width}`"
                />
                <polygon class="elo-area" :points="area" />
                <polyline class="elo-line" :points="line" />
                <circle
                  v-for="(point, index) in coordinates"
                  :key="index"
                  class="elo-dot"
                  :cx="point.x"
                  :cy="point.y"
                  :r="index === coordinates.length - 1 ? 5 : 3"
                >
                  <title>{{ shortDate(point.date) }}: {{ elo(point.elo) }} ELO</title>
                </circle>
              </svg>
              <div class="chart-dates">
                <span>{{ shortDate(points[0]!.date) }}</span>
                <span>{{ shortDate(points[points.length - 1]!.date) }}</span>
              </div>
            </div>
            <details class="values-toggle">
              <summary><ChevronDown :size="16" aria-hidden="true" /> Show values</summary>
              <table class="data-table">
                <caption class="sr-only">
                  ELO snapshots, newest first
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">ELO</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="point in newestFirst" :key="point.date">
                    <td>{{ shortDate(point.date) }}</td>
                    <td>{{ elo(point.elo) }}</td>
                  </tr>
                </tbody>
              </table>
            </details>
          </template>
          <div v-else class="chart-empty">
            <p class="empty">
              {{
                points.length === 1
                  ? 'First ELO snapshot recorded. The chart appears after another observation.'
                  : days
                    ? 'No snapshots in this period yet.'
                    : 'No snapshots recorded yet.'
              }}
            </p>
            <button
              v-if="days && !points.length"
              class="button secondary empty-action"
              type="button"
              @click="showAllTime"
            >
              View full history
            </button>
          </div>
        </AsyncState>
        <p class="fine-print chart-note">
          Snapshots recorded over time, not per-match changes. A new one can be added when your
          stats refresh.
        </p>
      </div>

      <div class="section-title"><h2>Lifetime on FACEIT</h2></div>
      <div class="stat-board lifetime">
        <div v-for="metric in lifetime" :key="metric.label" class="stat-card">
          <small>{{ metric.label }}</small>
          <strong>{{ metric.value ?? '—' }}</strong>
        </div>
      </div>

      <!-- One table per FACEIT game mode, so modes are never read as one record. -->
      <div
        v-for="group in mapGroups"
        :key="group.mode ?? ''"
        class="panel table-panel map-table-panel"
      >
        <div class="panel-heading">
          <h2>Maps</h2>
          <small>{{ group.mode ?? 'Mode not reported' }} · Lifetime</small>
        </div>
        <table class="data-table">
          <caption class="sr-only">
            Lifetime FACEIT statistics by map,
            {{
              group.mode ? group.mode + ' mode' : 'mode not reported'
            }}, most played first
          </caption>
          <thead>
            <tr>
              <th scope="col">Map</th>
              <th scope="col">Matches</th>
              <th scope="col">Win rate</th>
              <th scope="col">K/D</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in group.rows" :key="row.name + index">
              <th scope="row">{{ row.name }}</th>
              <td>{{ row.matches?.toLocaleString('en-US') ?? '—' }}</td>
              <td>
                {{ row.winRate != null ? row.winRate + '%' : '—' }}
                <span v-if="row.winRate != null" class="win-bar" aria-hidden="true">
                  <i :style="{ width: Math.min(100, Math.max(0, row.winRate)) + '%' }" />
                </span>
              </td>
              <td>{{ row.kd ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </AsyncState>
  </section>
</template>
