<script setup lang="ts">
/**
 * Compact ELO snapshot sparkline for the homepage.
 *
 * Plots only real saved snapshots from /v1/snapshots — never interpolates or
 * fabricates points. The parent page owns loading/empty/error states and only
 * renders this component when at least two valid points exist.
 */
const props = defineProps<{ points: { elo: number; date: string }[] }>()

const coordinates = computed(() => {
  const values = props.points.map((p) => p.elo)
  const min = Math.min(...values) - 15
  const max = Math.max(...values) + 15
  const start = Date.parse(props.points[0]!.date)
  const end = Date.parse(props.points[props.points.length - 1]!.date)
  const spread = Math.max(1, values.length - 1)
  return props.points.map((p, i) => ({
    x: start === end ? 8 + (i * 324) / spread : 8 + ((Date.parse(p.date) - start) / (end - start)) * 324,
    y: 78 - ((p.elo - min) / (max - min)) * 66,
    elo: p.elo,
    date: p.date,
  }))
})
const line = computed(() => coordinates.value.map((p) => `${p.x},${p.y}`).join(' '))
function shortDate(date: string) {
  return new Date(date).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}
</script>

<template>
  <svg
    class="elo-sparkline"
    viewBox="0 0 340 90"
    role="img"
    aria-label="ELO progression"
    preserveAspectRatio="none"
  >
    <defs>
      <linearGradient id="elo-home-area" x1="0" y1="0" x2="0" y2="1">
        <stop stop-color="#f2a633" stop-opacity=".28" />
        <stop offset="1" stop-color="#f2a633" stop-opacity="0" />
      </linearGradient>
    </defs>
    <path d="M8 45H332" stroke="currentColor" opacity=".08" />
    <polygon :points="'8,84 ' + line + ' 332,84'" fill="url(#elo-home-area)" />
    <polyline
      :points="line"
      fill="none"
      stroke="#f2a633"
      stroke-width="2.5"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
    <g v-for="point in coordinates" :key="point.date">
      <circle :cx="point.x" :cy="point.y" r="2.5" fill="#f2a633">
        <title>{{ shortDate(point.date) }}: {{ point.elo }} ELO</title>
      </circle>
    </g>
    <circle
      :cx="coordinates[coordinates.length - 1]!.x"
      :cy="coordinates[coordinates.length - 1]!.y"
      r="5.5"
      fill="#f2a633"
      opacity=".22"
      aria-hidden="true"
    />
    <circle
      :cx="coordinates[coordinates.length - 1]!.x"
      :cy="coordinates[coordinates.length - 1]!.y"
      r="3"
      fill="#ffd194"
      stroke="#f2a633"
      stroke-width="1.5"
      aria-hidden="true"
    />
  </svg>
</template>
