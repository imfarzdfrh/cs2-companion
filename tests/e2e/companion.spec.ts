import { test, expect } from '@playwright/test'

test('demo starts and persists without API calls after reload', async ({ page }) => {
  let calls = 0
  await page.route('**/api/v2/**', async route => {
    calls++
    await route.fulfill({ json: { user: null } })
  })
  await page.goto('/')
  const artwork = page.locator('.welcome-art svg')
  await expect(artwork).toBeVisible()
  expect((await artwork.boundingBox())?.height).toBeGreaterThan(80)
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
  await expect(page.getByRole('heading', { name: 'AK-47 | Redline' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'AWP | Asiimov' })).toHaveCount(0)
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


test('match result and catalog category filters are functional', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  await page.goto('/matches')
  await page.getByRole('button', { name: 'Victory', exact: true }).click()
  await expect(page.getByRole('link', { name: /Dust II/ })).toBeVisible()
  await expect(page.getByRole('link', { name: /Mirage/ })).toHaveCount(0)
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Catalog', exact: true }).click()
  await page.getByRole('button', { name: 'Sniper', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'AWP | Asiimov' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'AK-47 | Redline' })).toHaveCount(0)
})

test('light theme persists and desktop navigation fits the screen', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  await page.goto('/profile')
  await page.getByRole('combobox', { name: 'Theme', exact: true }).selectOption('light')
  await page.getByRole('button', { name: 'Save preferences' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Home', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Hello, Player' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('account deletion requires explicit confirmation', async ({ page }) => {
  await page.route('**/api/v2/session', route => route.fulfill({ json: { user: {
    id: 1, nickname: 'Verified player', avatar: '', steamId: '76561198000000000', faceitId: null,
    csrf: 'sample-token', settings: { theme: 'dark', sync_alerts: true },
  } } }))
  let deleted = false
  await page.route('**/api/v2/account', route => {
    deleted = route.request().method() === 'DELETE' && route.request().postDataJSON().confirmation === 'DELETE'
    return route.fulfill({ json: { ok: true } })
  })
  await page.goto('/profile')
  await page.getByRole('button', { name: 'Delete account', exact: true }).click()
  const confirm = page.getByRole('button', { name: 'Permanently delete account' })
  await expect(confirm).toBeDisabled()
  await page.getByLabel('Type DELETE to confirm').fill('DELETE')
  await confirm.click()
  await expect(page.getByRole('button', { name: 'Continue with Steam' })).toBeVisible()
  expect(deleted).toBe(true)
})

test('capture rendered mobile and desktop design evidence', async ({ page }, testInfo) => {
  await page.addInitScript(() => { localStorage.setItem('cs2-v2-demo', 'true'); localStorage.setItem('cs2-v2-theme', 'dark') })
  for (const [path, title, name] of [['/', 'Hello, Player', 'dashboard'], ['/stats', 'Performance', 'stats'], ['/matches', 'Matches', 'matches'], ['/inventory', 'Catalog', 'catalog'], ['/profile', 'Profile', 'profile']]) {
    await page.goto(path!)
    await expect(page.getByRole('heading', { name: title!, exact: true })).toBeVisible()
    await expect(page.getByRole('status')).toHaveCount(0)
    await page.screenshot({ path: testInfo.outputPath(name! + '.png'), fullPage: true, animations: 'disabled' })
    if (name === 'dashboard') await page.screenshot({ path: testInfo.outputPath('dashboard-viewport.png'), animations: 'disabled' })
  }
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('http://localhost:3001/')
  await expect(page.getByRole('heading', { name: /Your game/ })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('website.png'), fullPage: true, animations: 'disabled' })
})


test('original skin renders load from bundled local PNG files without external requests', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('cs2-v2-demo', 'true'))
  await page.route('**/*', route => new URL(route.request().url()).origin === 'http://localhost:3000' ? route.continue() : route.abort())
  await page.goto('/inventory')
  const images = page.locator('.catalog-image')
  await expect(images).toHaveCount(3)
  for (const [index, id] of ['ak47-redline', 'awp-asiimov', 'm4a1s-printstream'].entries()) {
    await expect(images.nth(index)).toHaveAttribute('src', '/skins/' + id + '.png')
    await expect.poll(() => images.nth(index).evaluate(element => (element as HTMLImageElement).naturalWidth)).toBeGreaterThan(100)
  }
  await page.getByRole('textbox', { name: 'Search catalog' }).fill('Printstream')
  await expect(page.getByRole('heading', { name: 'M4A1-S | Printstream' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'AK-47 | Redline' })).toHaveCount(0)
})
