import { test, expect } from '@playwright/test'
import {
  aliceProfile,
  deferred,
  expectNoDemoText,
  fulfillJson,
  mockAppData,
  mockSessionUser,
} from './support/mocks'

test('authenticated navigation, theme persistence and server-backed favorites', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, { favorites: [] })

  await page.goto('/')
  const headerLogo = page.locator('.header-brand-mark')
  await expect(headerLogo).toBeVisible()
  await expect(headerLogo).toHaveAttribute('src', '/brand/cs2-logo.webp')
  await expect(headerLogo).toHaveJSProperty('naturalWidth', 660)
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Inventory' }).click()
  await expect(page).toHaveURL(/\/inventory$/)
  await expect(page.getByText('Curated CS2 skins · not your Steam inventory')).toBeVisible()

  await page.getByRole('button', { name: 'Add favorite', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Remove favorite', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Favorites', exact: true }).click()
  await expect(page.locator('.catalog-row').filter({ hasText: 'AK-47 | Redline' })).toBeVisible()
  await expect(page.locator('.catalog-row')).toHaveCount(1)

  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await page.getByRole('button', { name: 'light', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()

  await page.getByRole('navigation').getByRole('link', { name: 'Matches' }).click()
  await page.getByLabel('Search matches').fill('Mirage')
  await expect(page.locator('.match-row').filter({ hasText: 'Mirage' })).toBeVisible()
  await expect(page.locator('.match-row')).toHaveCount(1)
  await page.screenshot({ path: 'artifacts/mobile-light.png', fullPage: false, animations: 'disabled' })
})

test('website renders honest download state and has no demo branding or tags', async ({ page }) => {
  await page.goto('http://localhost:3001')
  await expect(page.getByRole('heading', { name: 'YOUR ULTIMATE CS2 COMPANION.' })).toBeVisible()
  const websiteLogos = page.locator('.logo img')
  await expect(websiteLogos).toHaveCount(2)
  for (const logo of await websiteLogos.all()) {
    await expect(logo).toHaveAttribute('src', '/brand/cs2-logo.webp')
    await expect(logo).toHaveJSProperty('naturalWidth', 660)
  }
  expect(await page.locator('[class*="demo"]').count()).toBe(0)
  expect(await page.locator('body').innerText()).not.toMatch(/\bdemo\b/i)

  await page.getByRole('link', { name: 'Get the app', exact: true }).click()
  await expect(page.getByText('No verified public APK is available.', { exact: false })).toBeVisible()
  expect(await page.locator('body').innerText()).not.toMatch(/\bdemo\b/i)

  for (const path of ['/privacy', '/terms', '/']) {
    await page.goto('http://localhost:3001' + path)
    expect(await page.locator('body').innerText()).not.toMatch(/\bdemo\b/i)
  }
  const signin = page.locator('header.site-header a.signin')
  await expect(signin).toHaveAttribute('href', /\/welcome$/)

  await page.goto('http://localhost:3001/download')
  await page.screenshot({ path: 'artifacts/website-mobile.png', fullPage: false, animations: 'disabled' })
})

test('major authenticated screens fit a phone in both themes', async ({ page }) => {
  test.setTimeout(90_000)
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)

  for (const theme of ['dark', 'light']) {
    await page.goto('/profile')
    await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
    await page.getByRole('button', { name: theme, exact: true }).click()
    for (const route of ['', 'stats', 'inventory', 'profile', 'matches']) {
      await page.goto('/' + route)
      await expect(page.locator('main h1').first()).toBeVisible()
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
      ).toBe(true)
      await page.screenshot({
        path: `artifacts/mobile-${route || 'home'}-${theme}.png`,
        fullPage: false,
        animations: 'disabled',
      })
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('http://localhost:3001')
  await expect(page.getByRole('heading', { name: 'YOUR ULTIMATE CS2 COMPANION.' })).toBeVisible()
  await page.screenshot({ path: 'artifacts/website-desktop.png', fullPage: true, animations: 'disabled' })
})

test('phone layout stays within 320–430px and bottom navigation is viewport-fixed', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    await expect(page.locator('.bottom-nav')).toBeVisible()
    const metrics = await page.evaluate(() => {
      const nav = document.querySelector('.bottom-nav')
      const rect = nav?.getBoundingClientRect()
      return {
        viewport: window.innerWidth,
        document: document.documentElement.scrollWidth,
        position: nav ? getComputedStyle(nav).position : '',
        left: rect?.left ?? -1,
        right: rect?.right ?? Number.POSITIVE_INFINITY,
        width: rect?.width ?? 0,
      }
    })
    expect(metrics.document).toBeLessThanOrEqual(metrics.viewport)
    expect(metrics.position).toBe('fixed')
    expect(metrics.left).toBeGreaterThanOrEqual(0)
    expect(metrics.right).toBeLessThanOrEqual(metrics.viewport + 1)
    expect(metrics.width).toBeLessThanOrEqual(metrics.viewport + 1)
  }
})

test('welcome content remains reachable on short phone screens with Steam login only', async ({ page }) => {
  await mockSessionUser(page, null)
  for (const size of [{ width: 320, height: 568 }, { width: 360, height: 640 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(size)
    await page.goto('/welcome')
    await expect(page.getByRole('link', { name: /Continue with Steam/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /demo/i })).toHaveCount(0)
    await expectNoDemoText(page)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
})

test('inventory preview modal remains fixed to the viewport while the page animates', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/inventory')
  await page.getByRole('button', { name: 'View skin render' }).click()
  const bounds = await page.locator('.modal-backdrop').evaluate((element) => {
    const rect = element.getBoundingClientRect()
    return { position: getComputedStyle(element).position, left: rect.left, width: rect.width }
  })
  expect(bounds.position).toBe('fixed')
  expect(bounds.left).toBe(0)
  expect(bounds.width).toBeGreaterThanOrEqual(320)
})

test('unexpected server profile settings payloads do not break the profile screen', async ({ page }) => {
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) => fulfillJson(route, 200, { ...aliceProfile, settings: 'not-an-object' })
  )
  await mockAppData(page)
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Sound' })).toBeChecked()
})

test('brand splash leads to Steam sign in only (never a demo button)', async ({ page }) => {
  const gate = deferred()
  let requested = false
  await page.route('**/v1/me', async (route) => {
    requested = true
    await gate.promise
    await fulfillJson(route, 401, { detail: 'Unauthorized' })
  })
  await page.goto('/')
  await expect.poll(() => requested).toBe(true)
  await expect(page.getByRole('status', { name: 'Loading CS2 Companion' })).toBeVisible()
  const splashLogo = page.getByRole('img', { name: 'CS2 Companion logo' })
  await expect(splashLogo).toBeVisible()
  await expect(splashLogo).toHaveAttribute('src', '/brand/cs2-logo.webp')
  await expect(splashLogo).toHaveJSProperty('naturalWidth', 660)
  await expect(page.locator('.steam-button')).toHaveCount(0)
  gate.resolve()
  await expect(page).toHaveURL(/\/welcome$/)
  await expect(page.getByRole('heading', { name: /Your game/ })).toBeVisible()
  const loginLogo = page.locator('.login-mark')
  await expect(loginLogo).toBeVisible()
  await expect(loginLogo).toHaveAttribute('src', '/brand/cs2-logo.webp')
  await expect(loginLogo).toHaveJSProperty('naturalWidth', 660)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toHaveAttribute('href', /\/v1\/auth\/steam$/)
  await expectNoDemoText(page)
})

test('tactical dashboard renders real FACEIT stats, snapshot chart and nav states', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {
    stats: {
      source: 'faceit',
      kd: '1.24',
      winRate: '56',
      hs: '48',
      elo: 1842,
      level: 8,
      matches: '248',
      streak: '3',
    },
  })
  await page.goto('/')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  const rating = page.locator('.rank-display')
  await expect(rating.locator('.rank-level strong')).toHaveText('8')
  await expect(rating.locator('.rank-value strong')).toHaveText('1,842')
  await expect(rating.locator('.rank-segments .filled')).toHaveCount(8)
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(page.locator('.rank-ring')).toHaveCSS('animation-name', 'none')
  await page.locator('.rank-link').click()
  await expect(page.getByRole('heading', { name: 'Your progress' })).toBeVisible()
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Stats' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('img', { name: 'ELO snapshot history' })).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'Matches' }).click()
  await page.getByRole('link').filter({ hasText: 'Dust II' }).first().click()
  await expect(page.getByRole('heading', { name: 'Dust II' })).toBeVisible()
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Matches' })).toHaveAttribute('aria-current', 'page')
})

test('welcome with a trailing slash remains outside the dashboard shell', async ({ page }) => {
  await mockSessionUser(page, null)
  await page.goto('/welcome/')
  await expect(page.getByRole('heading', { name: /Your game/ })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Main navigation' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Continue with Steam' })).toBeVisible()
  await expectNoDemoText(page)
})

test('Home recent matches uses the Pro Max cards, form strip and honest score orientation', async ({
  page,
}) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {
    matches: [
      { id: 'm-mirage-1', map: 'de_mirage', result: 'Victory', score: { faction1: 13, faction2: 7 }, date: 1735689600 },
      { id: 'm-inferno-2', map: 'de_inferno', result: 'Victory', score: { faction1: 13, faction2: 9 }, date: 1735693200 },
      { id: 'm-nuke-3', map: 'de_nuke', result: 'Defeat', score: { faction1: 11, faction2: 13 }, date: 1735696800 },
    ],
  })
  await page.goto('/')
  const heading = page.locator('.recent-matches-heading')
  await expect(heading.locator('h2')).toHaveText('Recent matches')
  await expect(heading.locator('h2')).toHaveCSS('text-transform', 'uppercase')
  await expect(heading.locator('h2')).toHaveCSS('font-size', '16px')
  await expect(heading.locator('h2')).toHaveCSS('letter-spacing', '0.96px')
  await expect(heading.locator('a')).toHaveText('View all')
  await expect(heading.locator('a')).toHaveCSS('color', 'rgb(242, 179, 93)')
  await expect(heading.locator('.form-strip i')).toHaveText(['W', 'W', 'L'])
  await expect(heading.locator('.form-strip')).toHaveAttribute(
    'aria-label',
    'Last 3 matches, newest first: win, win, loss'
  )
  const slash = await heading.locator('h2').evaluate((el) => {
    const cs = getComputedStyle(el, '::before')
    return [cs.width, cs.height, cs.backgroundColor, cs.transform]
  })
  expect(slash).toEqual(['3px', '14px', 'rgb(242, 179, 93)', 'matrix(1, 0, -0.249328, 1, 0, 0)'])

  const list = page.locator('.recent-matches-list')
  await expect(list.locator('.match-card')).toHaveCount(3)
  const first = list.locator('.match-card').first()
  await expect(first).toHaveAttribute('data-result', 'win')
  await expect(first.locator('.result-badge')).toHaveText('W')
  await expect(first.locator('.result-badge')).toHaveCSS('color', 'rgb(82, 201, 158)')
  await expect(first.locator('.map-icon img')).toHaveAttribute('src', '/banners/mirage.webp')
  await expect(first.locator('.match-name strong')).toHaveText('Mirage')
  await expect(first.locator('.match-result b')).toHaveText('13 : 7')
  await expect(first.locator('.match-result small.win')).toHaveText('Victory')
  await expect(first.locator('.match-result .side-unknown')).toHaveText('Side unknown')
  await expect(first.locator('.match-chevron')).toBeVisible()
  const third = list.locator('.match-card').nth(2)
  await expect(third).toHaveAttribute('data-result', 'loss')
  await expect(third.locator('.result-badge')).toHaveText('L')
  await expect(third.locator('.result-badge')).toHaveCSS('color', 'rgb(244, 130, 122)')
  await expect(third.locator('.match-result small.loss')).toHaveText('Defeat')
  const cardStyle = await first.evaluate((el) => {
    const cs = getComputedStyle(el)
    return {
      display: cs.display,
      columns: cs.gridTemplateColumns,
      borderRadius: cs.borderRadius,
      border: cs.border,
      background: cs.backgroundColor,
      transition: cs.transition,
      animation: cs.animationName,
    }
  })
  expect(cardStyle.display).toBe('grid')
  expect(cardStyle.borderRadius).toBe('10px')
  expect(cardStyle.border).toBe('1px solid rgb(42, 53, 73)')
  expect(cardStyle.background).toBe('rgb(22, 29, 41)')
  expect(cardStyle.transition).toContain('0.18s cubic-bezier(0.2, 0.7, 0.2, 1)')
  expect(cardStyle.animation).toBe('none')

  await first.click()
  await expect(page).toHaveURL(/\/matches\/m-mirage-1$/)

  await page.goBack()
  await heading.locator('a').click()
  await expect(page).toHaveURL(/\/matches$/)
  // The separate Matches page is not restyled by the Home transfer.
  await expect(page.locator('.recent-matches-heading')).toHaveCount(0)
  await expect(page.locator('.result-badge')).toHaveCount(0)
})

test('Home recent matches empty and error states stay intact', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, { matches: [] })
  await page.goto('/')
  await expect(page.getByText('No matches recorded yet.')).toBeVisible()
  await expect(page.locator('.recent-matches-heading .form-strip')).toHaveCount(0)

  let fail = true
  await page.route('**/v1/matches**', (route) =>
    fail
      ? fulfillJson(route, 503, { detail: 'Provider temporarily unavailable' })
      : fulfillJson(route, 200, { items: [] })
  )
  await page.reload()
  await expect(page.getByText('Provider temporarily unavailable')).toBeVisible()
  fail = false
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('No matches recorded yet.')).toBeVisible()
})
