import { test, expect } from '@playwright/test'

test('home shows a numbered ten-segment FACEIT level gauge and separate Elo', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto('/')
  const gauge = page.getByRole('img', { name: 'FACEIT skill level 9 of 10' })
  await expect(gauge).toBeVisible()
  await expect(gauge.locator('strong')).toHaveText('9')
  await expect(gauge.locator('.level-segment')).toHaveCount(10)
  await expect(gauge.locator('.level-segment.is-filled')).toHaveCount(9)
  await expect(page.getByText('1842', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('live level comes from the provider and unknown values are never invented', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.route('**/api/v2/session', route => route.fulfill({ json: { user: {
    id: 1, nickname: 'Player', avatar: '', steamId: '76561198000000000', faceitId: 'player-1',
    csrf: 'sample-token', settings: { theme: 'dark', sync_alerts: true },
  } } }))
  let level: number | null = 10
  await page.route('**/api/v2/stats', route => route.fulfill({ json: { source: 'faceit', elo: 2200, level, kd: null, winRate: null, hs: null, matches: null } }))
  await page.route('**/api/v2/matches?*', route => route.fulfill({ json: { items: [], nextOffset: null } }))
  await page.goto('/')
  const gauge = page.getByRole('img', { name: 'FACEIT skill level 10 of 10' })
  await expect(gauge.locator('.level-segment.is-filled')).toHaveCount(10)
  await expect(gauge.locator('.level-segment.is-filled').first()).toHaveCSS('animation-name', 'none')
  level = null
  await page.reload()
  const unknown = page.getByRole('img', { name: 'FACEIT skill level unavailable' })
  await expect(unknown).toBeVisible()
  await expect(unknown.locator('strong')).toHaveText('—')
  await expect(unknown.locator('.level-segment.is-filled')).toHaveCount(0)
})
