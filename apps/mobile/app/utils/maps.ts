import { statNumber, statText } from './stats.ts'

const mapNames: Record<string, string> = {
  dust2: 'Dust II', dustii: 'Dust II', mirage: 'Mirage', inferno: 'Inferno',
  ancient: 'Ancient', anubis: 'Anubis', nuke: 'Nuke', overpass: 'Overpass',
  train: 'Train', vertigo: 'Vertigo', cache: 'Cache', office: 'Office', italy: 'Italy',
}
const images: Record<string, string> = {
  dust2: 'dust2.jpg', dustii: 'dust2.jpg', mirage: 'mirage.webp', inferno: 'inferno.webp',
  ancient: 'ancient.webp', anubis: 'anubis.webp', nuke: 'nuke.webp',
  overpass: 'overpass.webp', train: 'train.webp', vertigo: 'vertigo.webp', cache: 'cache.webp',
}
function mapKey(map?: string | null): string {
  return (map || '').toLowerCase().replace(/[^a-z0-9]/g, '').replace(/^(de|cs)(?=[a-z])/, '')
}
export function mapBanner(map?: string | null): string | null {
  const image = images[mapKey(map)]
  return image ? `/banners/${image}` : null
}
export function mapName(map?: string | null): string {
  if (!map) return 'Map unavailable'
  return mapNames[mapKey(map)] || map.replace(/^(de|cs)_/i, '').replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

export interface MapStatRow {
  name: string
  matches: number | null
  winRate: number | null
  kd: string | null
}

export interface MapStatGroup {
  /** FACEIT game mode as reported (e.g. "5v5", "Wingman"), or null if unsent. */
  mode: string | null
  rows: MapStatRow[]
}

type Segment = Record<string, unknown> & { label: string; stats: Record<string, unknown> }

function isMapSegment(segment: Record<string, unknown> | null | undefined): segment is Segment {
  return (
    !!segment &&
    typeof segment.label === 'string' &&
    (segment.type === undefined || segment.type === 'Map') &&
    !!segment.stats &&
    typeof segment.stats === 'object'
  )
}

const played = (rows: MapStatRow[]) => rows.reduce((sum, row) => sum + (row.matches ?? 0), 0)

/**
 * Table rows for FACEIT lifetime map segments: the 5v5 group when FACEIT reports
 * it, otherwise one group per game mode (most played first), so modes are never
 * mixed. Only values present in the payload are returned; repeated segments are
 * not summed.
 */
export function mapStatGroups(segments?: Array<Record<string, unknown>> | null): MapStatGroup[] {
  const byMode = new Map<string | null, MapStatRow[]>()
  for (const segment of (Array.isArray(segments) ? segments : []).filter(isMapSegment)) {
    const mode = statText(segment.mode)
    if (!byMode.has(mode)) byMode.set(mode, [])
    byMode.get(mode)!.push({
      name: mapName(segment.label),
      matches: statNumber(segment.stats['Matches']),
      winRate: statNumber(segment.stats['Win Rate %']),
      kd: statText(segment.stats['Average K/D Ratio']),
    })
  }
  const groups = [...byMode]
    .map(([mode, rows]) => ({
      mode,
      rows: rows.sort((a, b) => (b.matches ?? -1) - (a.matches ?? -1)),
    }))
    .sort((a, b) => played(b.rows) - played(a.rows))
  const competitive = groups.filter((group) => group.mode === '5v5')
  return competitive.length ? competitive : groups
}
