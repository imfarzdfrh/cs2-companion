/**
 * What the app claims about match and stats data: whose score is whose, what
 * is unknown, and what must not be merged.
 */
import { expect, test, type Page } from '@playwright/test'
import { aliceProfile, mockAppData, mockSessionUser, sampleStats } from './support/mocks'
import type { Match } from '../../packages/types'

const match = (id: string, rest: Partial<Match>): Match => ({
  id,
  map: 'de_mirage',
  result: null,
  score: { faction1: 8, faction2: 5 },
  date: 1735689600,
  ...rest,
})

async function open(page: Page, path: string, data: Parameters<typeof mockAppData>[1]) {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, data)
  await page.goto(path)
}

const row = (page: Page, id: string) => page.locator(`.match-row[href="/matches/${id}"]`)

test('a history score is ordered by playerSide, never by the numbers', async ({ page }) => {
  await open(page, '/matches', {
    matches: [
      // A forfeit style score: the player's side won with fewer rounds.
      match('second-won', { playerSide: 'faction2', result: 'Victory' }),
      match('first-lost', { playerSide: 'faction1', result: 'Defeat' }),
      match('no-side', { playerSide: null, result: 'Victory' }),
      match('no-score', { playerSide: 'faction2', score: null }),
    ],
  })
  await expect(row(page, 'second-won').locator('b')).toHaveText('5 : 8')
  await expect(row(page, 'first-lost').locator('b')).toHaveText('8 : 5')
  await expect(row(page, 'no-side').locator('b')).toHaveText('8 : 5')
  await expect(row(page, 'no-side')).toContainText('Side unknown')
  await expect(row(page, 'second-won')).not.toContainText('Side unknown')
  await expect(row(page, 'no-score').locator('b')).toHaveText('—')
  await expect(row(page, 'no-score')).not.toContainText('Side unknown')
})

test('match detail says whose score comes first', async ({ page }) => {
  await open(page, '/matches/mine', {
    matches: [match('mine', { playerSide: 'faction2', result: 'Victory' })],
  })
  await expect(page.locator('.match-hero .scoreboard')).toHaveText('5 : 8')
  await expect(page.getByText('Your team first')).toBeVisible()
})

test('match detail does not attribute a score without playerSide', async ({ page }) => {
  await open(page, '/matches/other', { matches: [match('other', { result: 'Victory' })] })
  await expect(page.locator('.match-hero .scoreboard')).toHaveText('8 : 5')
  await expect(page.getByText(/Your side is unknown/)).toBeVisible()
  await expect(page.getByText('Your team first')).toHaveCount(0)
})

const line = (id: string, mapNumber: number, kills: string | null) => ({
  id,
  nickname: id,
  map: 'de_mirage',
  mapNumber,
  kills,
  deaths: '10',
  assists: '',
  kd: null,
  hs: '',
})

test('the same map played twice stays two scoreboards, and blanks are dashes', async ({ page }) => {
  const players = [
    line(aliceProfile.faceitId!, 1, '21'),
    line('rival', 1, ''),
    line(aliceProfile.faceitId!, 2, '9'),
  ]
  await open(page, '/matches/series', {
    matches: [match('series', {})],
    matchDetails: { series: { players } as never },
  })
  await expect(page.getByRole('heading', { name: 'Scoreboard' })).toHaveCount(2)
  await expect(page.locator('.table-panel .panel-heading small')).toHaveText([
    'Map 1 · Mirage',
    'Map 2 · Mirage',
  ])
  // One map's numbers must not be presented as the whole match.
  await expect(page.getByRole('heading', { name: 'Your performance' })).toHaveCount(0)
  const rival = page.locator('.player-table tbody tr').filter({ hasText: 'rival' })
  // Kills, assists, K/D and headshots were blank or missing.
  await expect(rival.locator('td')).toHaveText(['—', '10', '—', '—', '—'])
})

test('a single map with blank statistics shows dashes, not zeros or a bare %', async ({ page }) => {
  await open(page, '/matches/solo', {
    matches: [match('solo', {})],
    matchDetails: { solo: { players: [line(aliceProfile.faceitId!, 1, '')] } as never },
  })
  const mine = page.locator('.my-performance .stat-card strong')
  await expect(mine).toHaveText(['—', '10', '—', '—', '—'])
})

test('blank lifetime statistics are dashes, not zeros or a bare %', async ({ page }) => {
  const blank = { ...sampleStats, kd: '', winRate: '', hs: ' ', matches: '', streak: '' }
  await open(page, '/stats', { stats: blank })
  await expect(page.locator('.stat-board.lifetime strong')).toHaveText(['—', '—', '—', '—', '—'])
  await page.goto('/')
  await expect(page.locator('.dashboard-metrics strong')).toHaveText(['—', '—', '—'])
})

const segment = (mode: string, label: string, matches: string) => ({
  type: 'Map',
  mode,
  label,
  stats: { Matches: matches, 'Win Rate %': '', 'Average K/D Ratio': '1.10' },
})

test('map statistics show the labelled 5v5 table, with blanks as dashes', async ({ page }) => {
  await open(page, '/stats', {
    stats: {
      ...sampleStats,
      maps: [
        segment('Wingman', 'de_inferno', '90'),
        segment('5v5', 'de_mirage', '12'),
        segment('5v5', 'de_nuke', ''),
      ],
    },
  })
  const table = page.locator('.map-table-panel')
  await expect(table).toContainText('5v5 · Lifetime')
  await expect(table.locator('tbody th')).toHaveText(['Mirage', 'Nuke'])
  // Blank match count and win rate are unknown, not 0 and 0%.
  await expect(table.locator('tbody tr').nth(1).locator('td')).toHaveText(['—', '—', '1.10'])
})

test('map statistics without 5v5 are one table per game mode', async ({ page }) => {
  await open(page, '/stats', {
    stats: {
      ...sampleStats,
      maps: [segment('1v1', 'de_nuke', '2'), segment('Wingman', 'de_inferno', '9')],
    },
  })
  const tables = page.locator('.map-table-panel')
  await expect(tables).toHaveCount(2)
  await expect(tables.nth(0)).toContainText('Wingman · Lifetime')
  await expect(tables.nth(0).locator('tbody th')).toHaveText(['Inferno'])
  await expect(tables.nth(1)).toContainText('1v1 · Lifetime')
  await expect(tables.nth(1).locator('tbody th')).toHaveText(['Nuke'])
})

test('recent form keeps unknown results in place', async ({ page }) => {
  await open(page, '/', {
    matches: [
      match('a', { result: 'Victory' }),
      match('b', { result: null }),
      match('c', { result: 'Defeat' }),
    ],
  })
  await expect(page.locator('.form-strip i')).toHaveText(['W', '–', 'L'])
  await expect(
    page.getByRole('img', { name: 'Last 3 matches, newest first: win, unknown result, loss' })
  ).toBeVisible()
})

test('recent form is hidden when no result is known', async ({ page }) => {
  await open(page, '/', { matches: [match('a', {}), match('b', {})] })
  await expect(page.locator('.match-row')).toHaveCount(2)
  await expect(page.locator('.form-strip')).toHaveCount(0)
})
