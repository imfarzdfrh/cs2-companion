import { test, expect } from '@playwright/test'

test('demo starts and persists without API calls after reload', async ({ page }) => {
  let calls = 0
  await page.route('**/api/v2/**', async route => {
    calls++
    await route.fulfill({ json: { user: null } })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Explore demo' }).click()
  await expect(page.getByText('DEMO MODE · SAMPLE DATA')).toBeVisible()
  await expect(page.getByText('1842')).toBeVisible()
  calls = 0
  await page.reload()
  await expect(page.getByText('1842')).toBeVisible()
  expect(calls).toBe(0)
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Catalog', exact: true }).click()
  await page.getByRole('button', { name: 'Add favorite' }).first().click()
  await page.getByRole('checkbox', { name: 'Favorites only' }).check()
  await expect(page.getByRole('heading', { name: 'Amber Circuit' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Midnight Signal' })).toHaveCount(0)
})

test('successful login callback overrides saved demo state', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  await page.route('**/api/v2/session', route => route.fulfill({ json: { user: {
    id: 1, nickname: 'Verified player', avatar: '', steamId: '76561198000000000',
    faceitId: null, csrf: 'sample-token', settings: { theme: 'dark', sync_alerts: true },
  } } }))
  await page.goto('/?login=complete')
  await expect(page.getByRole('heading', { name: 'Hello, Verified player' })).toBeVisible()
  await expect(page.getByText('DEMO MODE · SAMPLE DATA')).toHaveCount(0)
})

test('failed logout keeps the live session visible', async ({ page }) => {
  await page.route('**/api/v2/session', route => route.fulfill({ json: { user: {
    id: 1, nickname: 'Verified player', avatar: '', steamId: '76561198000000000',
    faceitId: null, csrf: 'sample-token', settings: { theme: 'system', sync_alerts: true },
  } } }))
  await page.route('**/api/v2/auth/logout', route => route.fulfill({ status: 503, json: { detail: 'Try again' } }))
  await page.goto('/profile')
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('alert')).toHaveText('Try again')
  await expect(page.getByRole('heading', { name: 'Verified player' })).toBeVisible()
})

test('offline boot offers a deliberate demo fallback', async ({ page }) => {
  await page.route('**/api/v2/session', route => route.abort())
  await page.goto('/')
  await expect(page.getByRole('button', { name: 'Retry connection' })).toBeVisible()
  await page.getByRole('button', { name: 'Explore demo' }).click()
  await expect(page.getByText('DEMO MODE · SAMPLE DATA')).toBeVisible()
})

test('phone screens do not overflow at 320px', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 })
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  for (const [url, title] of [['/', 'Hello, Player'], ['/stats', 'Performance'], ['/matches', 'Matches'], ['/inventory', 'Catalog'], ['/profile', 'Profile']]) {
    await page.goto(url!)
    await expect(page.getByRole('heading', { name: title!, exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
})

test('website describes the release state honestly', async ({ page }) => {
  await page.goto('http://localhost:3001/download')
  await expect(page.getByRole('heading', { name: 'Get the companion' })).toBeVisible()
  await expect(page.getByText(/signed Android release and iOS app are not available/)).toBeVisible()
})
