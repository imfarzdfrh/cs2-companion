/**
 * Isolated visual-state fixtures for redesign screenshots. TEST DATA ONLY.
 *
 * Every identity below is deliberately fake ("fixture_*", SteamID 7656119000000000x).
 * Nothing here ships with the app; it is only fulfilled through Playwright's
 * request interception, exactly like tests/e2e/support/mocks.ts.
 *
 * Shapes mirror the backend (backend/app/main.py): history/detail `score` is a
 * `{ faction1, faction2 }` object in provider order with `playerSide` naming the
 * signed-in player's entry, stats carry a FACEIT `nickname` and provider `maps`
 * segments, detail players carry FACEIT ids and a map number.
 */
import type { Match, Profile, Stats } from '../../packages/types'

export const FACEIT_ID = 'fixture-faceit-0001'

export const profile: Profile = {
  id: 1,
  nickname: 'fixture_player',
  avatar: '',
  steamId: '76561190000000001',
  faceitId: FACEIT_ID,
  csrf: 'fixture-csrf',
  settings: { theme: 'dark', sound: true, vibration: true },
}

export const unlinkedProfile: Profile = { ...profile, faceitId: null }

export const longNameProfile: Profile = {
  ...profile,
  nickname: 'xX_Extremely_Long_Fixture_Username_For_Layout_Testing_Xx',
}

const mapSegment = (label: string, matches: string, winRate: string, kd: string) => ({
  type: 'Map',
  mode: '5v5',
  label,
  stats: { Matches: matches, 'Win Rate %': winRate, 'Average K/D Ratio': kd },
})

export const stats: Stats & { nickname: string } = {
  source: 'faceit',
  kd: '1.24',
  winRate: '56',
  hs: '48',
  elo: 1842,
  level: 8,
  matches: '248',
  streak: '3',
  nickname: 'fixture_faceit',
  maps: [
    mapSegment('Inferno', '58', '52', '1.18'),
    mapSegment('Mirage', '71', '61', '1.31'),
    mapSegment('Nuke', '33', '48', '1.09'),
    mapSegment('Ancient', '40', '55', '1.22'),
    mapSegment('Anubis', '27', '59', '1.27'),
    mapSegment('Dust2', '19', '53', '1.15'),
  ],
}

export const faceitAccount = { faceitId: FACEIT_ID, nickname: stats.nickname! }

export const bigStats = { ...stats, elo: 12845, level: 10, matches: '18452', kd: '12.75' }

export const emptyStats: Stats & { nickname: string } = {
  source: 'faceit',
  kd: null,
  winRate: null,
  hs: null,
  elo: null,
  level: null,
  matches: null,
  streak: null,
  nickname: 'fixture_faceit',
  maps: [],
}

const at = (iso: string) => Math.floor(Date.parse(iso) / 1000)

function row(
  id: string,
  map: string | null,
  result: Match['result'],
  faction1: number,
  faction2: number,
  date: string
): Match {
  const winner = faction1 > faction2 ? 'faction1' : 'faction2'
  const loser = winner === 'faction1' ? 'faction2' : 'faction1'
  const playerSide = result === 'Victory' ? winner : result === 'Defeat' ? loser : null
  return {
    id,
    map,
    result,
    score: { faction1, faction2 },
    playerSide,
    date: at(date),
    status: 'FINISHED',
  }
}

/** The signed-in player is on faction2 in half of these, as in real history. */
export const matches: Match[] = [
  row('1-fx-mirage', 'de_mirage', 'Victory', 13, 9, '2026-12-21T20:14:00Z'),
  row('1-fx-inferno', 'de_inferno', 'Victory', 7, 13, '2026-12-21T19:05:00Z'),
  row('1-fx-nuke', 'de_nuke', 'Defeat', 13, 11, '2026-12-20T21:40:00Z'),
  row('1-fx-ancient', 'de_ancient', 'Victory', 13, 4, '2026-12-19T18:22:00Z'),
  row('1-fx-dust2', 'de_dust2', 'Defeat', 10, 13, '2026-12-18T22:01:00Z'),
  row('1-fx-anubis', 'de_anubis', 'Victory', 11, 13, '2026-12-17T17:48:00Z'),
  row('1-fx-train', 'de_train', 'Defeat', 13, 6, '2026-12-15T20:30:00Z'),
  {
    ...row('1-fx-unknown', null, null, 0, 0, '2026-12-14T16:00:00Z'),
    score: null,
    status: 'CANCELLED',
  },
]

/** 20 rows so that "Load more" is offered. */
export const fullPage: Match[] = Array.from({ length: 20 }, (_, i) => ({
  ...matches[i % 7]!,
  id: `1-fx-page-${i}`,
}))

export const snapshots = [
  { elo: 1688, date: '2026-11-24T18:00:00Z' },
  { elo: 1712, date: '2026-11-29T18:00:00Z' },
  { elo: 1741, date: '2026-12-04T18:00:00Z' },
  { elo: 1726, date: '2026-12-09T18:00:00Z' },
  { elo: 1790, date: '2026-12-13T18:00:00Z' },
  { elo: 1815, date: '2026-12-18T18:00:00Z' },
  { elo: 1842, date: '2026-12-21T21:00:00Z' },
]

const player = (
  id: string,
  nickname: string,
  k: number,
  d: number,
  a: number,
  hs: string | null
) => ({
  id,
  nickname,
  map: 'de_mirage',
  mapNumber: 1,
  kills: String(k),
  deaths: String(d),
  assists: String(a),
  kd: (k / Math.max(1, d)).toFixed(2),
  hs,
})

export const detailPlayers = [
  player('fx-p1', 'fixture_alpha', 22, 14, 6, '55'),
  player(FACEIT_ID, 'fixture_faceit', 19, 15, 4, '47'),
  player('fx-p3', 'fixture_bravo_with_a_long_nickname', 15, 16, 7, '40'),
  player('fx-p4', 'fixture_charlie', 14, 17, 3, null),
  player('fx-p5', 'fixture_delta', 11, 15, 9, '36'),
  player('fx-p6', 'fixture_echo', 21, 17, 2, '62'),
  player('fx-p7', 'fixture_foxtrot', 17, 18, 5, '41'),
  player('fx-p8', 'fixture_golf', 14, 17, 4, '50'),
  player('fx-p9', 'fixture_hotel', 13, 18, 6, '31'),
  player('fx-p10', 'fixture_india', 12, 17, 3, '58'),
]
