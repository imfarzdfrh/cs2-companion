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

function toNumber(value: unknown): number | null {
  const parsed = typeof value === 'string' && value.trim() ? Number(value) : value
  return typeof parsed === 'number' && Number.isFinite(parsed) ? parsed : null
}

/**
 * Table rows for FACEIT lifetime map segments, most played first. Only values
 * present in the payload are returned; nothing is derived or invented.
 */
export function mapStatRows(segments?: Array<Record<string, unknown>> | null): MapStatRow[] {
  const maps = (Array.isArray(segments) ? segments : []).filter(isMapSegment)
  // FACEIT reports each mode separately (5v5, Wingman…); prefer 5v5 when present.
  const competitive = maps.filter((segment) => segment.mode === '5v5')
  return (competitive.length ? competitive : maps)
    .map((segment) => {
      const kd = segment.stats['Average K/D Ratio']
      return {
        name: mapName(segment.label),
        matches: toNumber(segment.stats['Matches']),
        winRate: toNumber(segment.stats['Win Rate %']),
        kd: typeof kd === 'string' ? kd : null,
      }
    })
    .sort((a, b) => (b.matches ?? -1) - (a.matches ?? -1))
}
