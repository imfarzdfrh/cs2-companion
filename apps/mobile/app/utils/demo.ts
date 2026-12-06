import type { Stats, Match, MatchDetail, CatalogItem, Snapshot, Notice } from '../../../../packages/types'
export const demoStats: Stats = { source: 'demo', elo: 1842, level: 9, kd: 1.24, winRate: 56, hs: 48, matches: 248 }
export const demoMatches: Match[] = [
  { id: 'demo-1', map: 'Dust II', result: 'Victory', status: 'FINISHED', date: 1792317600, score: { faction1: 13, faction2: 9 } },
  { id: 'demo-2', map: 'Mirage', result: 'Defeat', status: 'FINISHED', date: 1792231200, score: { faction1: 8, faction2: 13 } },
  { id: 'demo-3', map: 'Inferno', result: 'Victory', status: 'FINISHED', date: 1792144800, score: { faction1: 13, faction2: 11 } },
]
export function demoDetail(id: string): MatchDetail {
  const match = demoMatches.find(item => item.id === id)
  if (!match) throw new Error('Sample match not found')
  return { ...match, players: [{ id: 'demo-player', nickname: 'Sample player', map: match.map, kills: 26, deaths: 18, assists: 7, kd: 1.44 }] }
}
export const demoCatalog: CatalogItem[] = [
  { id: 'ak47-redline', name: 'AK-47 | Redline', weapon: 'Rifle', image: '/skins/ak47-redline.png' },
  { id: 'awp-asiimov', name: 'AWP | Asiimov', weapon: 'Sniper', image: '/skins/awp-asiimov.png' },
  { id: 'm4a1s-printstream', name: 'M4A1-S | Printstream', weapon: 'Rifle', image: '/skins/m4a1s-printstream.png' },
]
export function demoSnapshots(days: number): Snapshot[] {
  return [1680, 1740, 1720, 1790, 1842].map((elo, i) => ({
    elo, date: new Date(Date.UTC(2026, 9, 18) - (4 - i) * 86400000 * Math.max(1, Math.floor(days / 5))).toISOString(),
  }))
}
export const demoNotices: Notice[] = [{ id: 1, title: 'Welcome to the offline sample experience', read: false, date: '2026-10-18T12:00:00Z' }]
