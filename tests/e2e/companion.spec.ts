import { test, expect } from '@playwright/test'
import {
  aliceProfile,
  deferred,
  expectNoDemoText,
  fulfillJson,
  mockAppData,
  mockSessionUser,
  sampleStats,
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

test('FACEIT level badge shows only a centered level number with dynamic tier colors', async ({ page }) => {
  test.setTimeout(120_000)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  let currentLevel: unknown = 1
  await page.route('**/v1/stats', (route) => fulfillJson(route, 200, { ...sampleStats, level: currentLevel }))

  const expectedColors: Record<number, string> = {
    1: '#E5E7EB',
    2: '#35C76B',
    3: '#35C76B',
    4: '#EAC34C',
    5: '#EAC34C',
    6: '#EAC34C',
    7: '#EAC34C',
    8: '#EF4444',
    9: '#EF4444',
    10: '#EF4444',
  }
  const toRgb = (hex: string) => {
    const n = parseInt(hex.slice(1), 16)
    return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`
  }
  const badge = page.locator('.rank-display')
  const emblem = page.locator('.rank-emblem')
  const number = page.locator('.rank-level strong')

  const assertBadge = async (label: string, expectedText: string, hex: string) => {
    await expect(number).toHaveText(expectedText)
    await expect(page.locator('.rank-level small')).toHaveCount(0)
    await expect(page.locator('.rank-level > span')).toHaveCount(0)
    await expect(number).toHaveCSS('color', toRgb(hex))
    await expect(badge).toHaveCSS('--rank-level-color', hex)
    await expect(page.locator('.rank-ring')).toHaveCSS('animation-name', 'none')
    const geometry = await page.evaluate(() => {
      const rect = (selector: string) => document.querySelector(selector)!.getBoundingClientRect()
      const e = rect('.rank-emblem')
      const n = rect('.rank-level strong')
      return {
        dx: Math.abs(n.x + n.width / 2 - (e.x + e.width / 2)),
        dy: Math.abs(n.y + n.height / 2 - (e.y + e.height / 2)),
        fits: n.width <= e.width - 8 && n.height <= e.height - 8,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      }
    })
    expect(geometry.dx, `${label} horizontal centering`).toBeLessThan(1)
    expect(geometry.dy, `${label} vertical centering`).toBeLessThan(1)
    expect(geometry.fits, `${label} number fits inside emblem`).toBe(true)
    expect(geometry.overflow, `${label} no horizontal overflow`).toBe(false)
  }

  for (let level = 1; level <= 10; level++) {
    currentLevel = level
    await page.goto('/')
    await assertBadge(`level ${level}`, String(level), expectedColors[level]!)
    await expect(page.locator('.rank-scale-labels b')).toHaveText(`LEVEL ${level} / 10`)
    await expect(page.locator('.rank-segments .filled')).toHaveCount(level)
  }

  currentLevel = 10
  for (const width of [320, 375, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    await assertBadge(`level 10 at ${width}px`, '10', expectedColors[10]!)
  }

  for (const invalid of [null, 0, 11, -1, 2.5, '8']) {
    currentLevel = invalid
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/')
    await assertBadge(`invalid level ${String(invalid)}`, '—', '#94A3B8')
    await expect(page.locator('.rank-scale-labels b')).toHaveText('LEVEL UNAVAILABLE')
    await expect(emblem).toHaveClass(/rank-unavailable/)
  }
})

test('top header contains only the brand and notification bell across viewports', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {
    notifications: [
      { id: 'n1', title: 'FACEIT sync complete', date: '2026-12-22T10:00:00Z', read: false },
      { id: 'n2', title: 'Match recorded', date: '2026-12-21T10:00:00Z', read: true },
    ],
  })

  for (const width of [320, 375, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    const header = page.locator('.app-header')
    const bell = header.getByRole('link', { name: 'Notifications' })
    await expect(header.locator('.header-identity, .header-avatar, .header-name, .header-actions')).toHaveCount(0)
    await expect(header.locator('a')).toHaveCount(2)
    await expect(bell).toBeVisible()
    // Profile identity remains on the dashboard, outside the header.
    await expect(page.locator('.player-intro .avatar')).toBeVisible()
    await expect(page.locator('.player-identity h1')).toHaveText('Alice Steam')
    const geometry = await page.evaluate(() => {
      const h = document.querySelector('.app-header')!.getBoundingClientRect()
      const b = document.querySelector('.app-header a[aria-label="Notifications"]')!.getBoundingClientRect()
      const transition = getComputedStyle(
        document.querySelector('.app-header a[aria-label="Notifications"]')!
      ).transition
      return {
        rightGap: +(h.right - b.right).toFixed(1),
        size: [+b.width.toFixed(1), +b.height.toFixed(1)],
        transition,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      }
    })
    expect(geometry.rightGap).toBeGreaterThan(0)
    expect(geometry.rightGap).toBeLessThanOrEqual(22)
    expect(geometry.size).toEqual([44, 44])
    expect(geometry.transition).toContain('background-color')
    expect(geometry.overflow).toBe(false)
  }

  await page.route('**/v1/notifications/*/read', (route) => fulfillJson(route, 200, { ok: true }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.locator('.app-header').getByRole('link', { name: 'Notifications' }).click()
  await expect(page.getByRole('heading', { name: 'Notifications' })).toBeVisible()
  await expect(page.locator('.notice.unread')).toHaveCount(1)
  await page.locator('.notice.unread').first().click()
  await expect(page.locator('.notice.unread')).toHaveCount(0)

  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await expect(page.locator('.profile-card h2')).toHaveText('Alice Steam')
  await expect(page.locator('.profile-card .avatar')).toBeVisible()

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.app-header').getByRole('link', { name: 'Notifications' })).toHaveCSS(
    'transition-property',
    'none'
  )
})

test('Pro Max bottom navigation design, active states and animations', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  const tabs = ['Home', 'Stats', 'Matches', 'Inventory', 'Profile']

  for (const width of [320, 375, 390, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    const nav = page.locator('.bottom-nav')
    await expect(nav.locator('a')).toHaveCount(5)
    await expect(nav.locator('a .nav-label')).toHaveText(tabs)
    const styles = await page.evaluate(() => {
      const el = document.querySelector('.bottom-nav')!
      const cs = getComputedStyle(el)
      const indicator = document.querySelector('.nav-indicator')!
      const ics = getComputedStyle(indicator)
      const after = getComputedStyle(indicator, '::after')
      const active = document.querySelector('.bottom-nav a.selected')!
      const inactive = document.querySelector('.bottom-nav a:not(.selected)')!
      const icon = document.querySelector('.bottom-nav a .nav-icon')!
      return {
        bottom: cs.bottom,
        padding: cs.padding,
        borderRadius: cs.borderRadius,
        border: cs.border,
        containerType: cs.containerType,
        indicatorRadius: ics.borderRadius,
        indicatorTransition: ics.transition,
        topBar: [after.width, after.height, after.backgroundColor, after.borderRadius],
        activeColor: getComputedStyle(active).color,
        inactiveColor: getComputedStyle(inactive).color,
        fontFamily: getComputedStyle(active).fontFamily.split(',')[0],
        fontSize: getComputedStyle(active).fontSize,
        iconSize: [getComputedStyle(icon).width, getComputedStyle(icon).height],
        iconTransition: getComputedStyle(icon).transition,
        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      }
    })
    expect(styles.bottom).toBe('8px')
    expect(styles.padding).toBe('4px')
    expect(styles.borderRadius).toBe('14px')
    expect(styles.border).toBe('1px solid rgb(61, 74, 99)')
    expect(styles.containerType).toBe('inline-size')
    expect(styles.indicatorRadius).toBe('10px')
    expect(styles.indicatorTransition).toContain('0.18s cubic-bezier(0.2, 0.7, 0.2, 1)')
    expect(styles.topBar).toEqual(['28px', '3px', 'rgb(242, 179, 93)', '0px 0px 3px 3px'])
    expect(styles.activeColor).toBe('rgb(242, 179, 93)')
    expect(styles.inactiveColor).toBe('rgb(150, 163, 184)')
    expect(styles.fontFamily).toBe('"Barlow Condensed"')
    expect(styles.fontSize).toBe('12px')
    expect(styles.iconSize).toEqual(['28px', '24px'])
    expect(styles.iconTransition).toContain('0.1s cubic-bezier(0.2, 0.7, 0.2, 1)')
    expect(styles.overflow).toBe(false)
  }

  await page.setViewportSize({ width: 390, height: 844 })
  for (const [index, label] of tabs.entries()) {
    await page.locator('.bottom-nav').getByRole('link', { name: label }).click()
    await expect(page.locator('.bottom-nav a.selected')).toHaveText(label)
    await expect(page.locator('.bottom-nav a.selected')).toHaveAttribute('aria-current', 'page')
    await expect.poll(() =>
      page.locator('.nav-indicator').evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).m41)
    ).toBeCloseTo(72.8 * index, 0)
  }

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.nav-indicator')).toHaveCSS('transition-property', 'none')
  await expect(page.locator('.nav-icon').first()).toHaveCSS('transition-property', 'none')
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
  // The Home heading does not leak into the Match History page, which now
  // carries its own Pro Max cards (verified in the dedicated test below).
  await expect(page.locator('.recent-matches-heading')).toHaveCount(0)
  await expect(page.locator('.match-history')).toBeVisible()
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

test('Match History uses the Pro Max search, filters, record bar and cards', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  // Offset-aware mock: MATCH_PAGE_SIZE items on the first page, one more behind
  // "Load more", so pagination and the full first page both exercise real code.
  const batch = [
    { id: 'm-mirage-1', map: 'de_mirage', result: 'Victory', score: { faction1: 13, faction2: 9 }, date: 1735689600 },
    { id: 'm-inferno-2', map: 'de_inferno', result: 'Victory', score: { faction1: 13, faction2: 7 }, date: 1735693200 },
    { id: 'm-nuke-3', map: 'de_nuke', result: 'Defeat', score: { faction1: 11, faction2: 13 }, date: 1735696800 },
    { id: 'm-ancient-4', map: 'de_ancient', result: 'Victory', score: { faction1: 13, faction2: 4 }, date: 1735700400 },
    { id: 'm-dust2-5', map: 'de_dust2', result: 'Defeat', score: { faction1: 10, faction2: 13 }, date: 1735704000 },
    { id: 'm-anubis-6', map: 'de_anubis', result: 'Victory', score: { faction1: 13, faction2: 11 }, date: 1735707600 },
    { id: 'm-train-7', map: 'de_train', result: 'Defeat', score: { faction1: 6, faction2: 13 }, date: 1735711200 },
    { id: 'm-unknown-8', map: '', result: null, score: null, date: 1735714800 },
    { id: 'm-overpass-9', map: 'de_overpass', result: 'Defeat', score: { faction1: 9, faction2: 13 }, date: 1735718400 },
    { id: 'm-vertigo-10', map: 'de_vertigo', result: 'Victory', score: { faction1: 13, faction2: 10 }, date: 1735722000 },
    // Fillers complete the 20-item page (MATCH_PAGE_SIZE) so a real "Load more"
    // follows: all victories, distinct ids/maps, oldest last.
    ...Array.from({ length: 10 }, (_, i) => ({
      id: `m-filler-${11 + i}`,
      map: 'de_mirage',
      result: 'Victory',
      score: { faction1: 13, faction2: 6 },
      date: 1735725600 - i * 3600,
    })),
  ]
  const extra = [
    { id: 'm-cache-11', map: 'de_cache', result: 'Victory', score: { faction1: 13, faction2: 5 }, date: 1735725600 },
  ]
  await page.route('**/v1/matches**', (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get('offset') ?? 0)
    return fulfillJson(route, 200, { items: offset === 0 ? batch : extra })
  })
  await page.goto('/matches')

  const history = page.locator('.match-history')
  await expect(history.locator('h1')).toHaveText('Match history')
  await expect(history.locator('.search')).toBeVisible()
  await expect(history.locator('.search svg')).toBeVisible()
  await expect(history.locator('.search input')).toHaveAttribute(
    'placeholder',
    'Search map or match ID'
  )

  const segmented = history.locator('.segmented')
  await expect(segmented.getByRole('button', { name: 'All' })).toHaveText('All')
  await expect(segmented.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
  const activeBg = await segmented
    .getByRole('button', { name: 'All' })
    .evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(activeBg).toBe('rgb(242, 179, 93)')

  // Record strip: counters and proportional bar from the loaded matches only
  // (15 W / 4 L among the 20 loaded; the cancelled match counts as neither).
  const record = history.locator('.record-strip')
  await expect(record.locator('b.win')).toHaveText('15 W')
  await expect(record.locator('b.loss')).toHaveText('4 L')
  await expect(record.locator('b.win')).toHaveCSS('color', 'rgb(82, 201, 158)')
  await expect(record.locator('b.loss')).toHaveCSS('color', 'rgb(244, 130, 122)')
  await expect(record.getByText('Results in loaded matches')).toBeVisible()
  const bar = await record.locator('.record-bar').evaluate((el) => {
    const [win, loss] = [...el.querySelectorAll('i')].map((i) => {
      const cs = getComputedStyle(i)
      return cs.backgroundColor
    })
    return { win, loss, width: el.getBoundingClientRect().width }
  })
  expect(bar.win).toBe('rgb(82, 201, 158)')
  expect(bar.loss).toBe('rgb(244, 130, 122)')
  expect(bar.width).toBeGreaterThan(0)

  const section = history.locator('.section-title')
  await expect(section.locator('h2')).toHaveText('FACEIT MATCHES')
  await expect(section.locator('small')).toHaveText('20 of 20 loaded')
  const slash = await section.locator('h2').evaluate((el) => {
    const cs = getComputedStyle(el, '::before')
    return [cs.width, cs.height, cs.backgroundColor, cs.transform]
  })
  expect(slash).toEqual(['3px', '14px', 'rgb(242, 179, 93)', 'matrix(1, 0, -0.249328, 1, 0, 0)'])

  const cards = history.locator('.pro-match-list .match-card')
  await expect(cards).toHaveCount(20)
  const first = cards.first()
  await expect(first).toHaveAttribute('data-result', 'win')
  await expect(first.locator('.result-badge')).toHaveText('W')
  await expect(first.locator('.map-icon img')).toHaveAttribute('src', '/banners/mirage.webp')
  await expect(first.locator('.match-name strong')).toHaveText('Mirage')
  await expect(first.locator('.match-result b')).toHaveText('13 : 9')
  await expect(first.locator('.match-result small.win')).toHaveText('Victory')
  await expect(first.locator('.match-result .side-unknown')).toHaveText('Side unknown')
  const unknown = cards.nth(7)
  // Source MatchRow leaves data-result unset for unknown outcomes.
  await expect(unknown).not.toHaveAttribute('data-result', /./)
  await expect(unknown.locator('.result-badge')).toHaveText('–')
  await expect(unknown.locator('.map-icon')).toHaveText('M')
  await expect(unknown.locator('.match-name strong')).toHaveText('Map unavailable')

  // Result filter narrows to loaded defeats only.
  await segmented.getByRole('button', { name: 'Defeat' }).click()
  await expect(segmented.getByRole('button', { name: 'Defeat' })).toHaveAttribute('aria-pressed', 'true')
  await expect(section.locator('small')).toHaveText('4 of 20 loaded')
  await expect(cards).toHaveCount(4)
  await expect(history.locator('.fine-print')).toContainText('not your entire')
  await expect(history.locator('.fine-print')).toContainText('20 matches loaded so far')

  // Search narrows by map name or match ID, within the loaded set.
  await segmented.getByRole('button', { name: 'All' }).click()
  await history.locator('.search input').fill('m-nuke-3')
  await expect(cards).toHaveCount(1)
  await expect(cards.first().locator('.match-name strong')).toHaveText('Nuke')

  // No match at all: honest empty state plus a working clear action.
  await history.locator('.search input').fill('no such map')
  await expect(cards).toHaveCount(0)
  await expect(history.getByText('No loaded matches match your search or filter.')).toBeVisible()
  await history.getByRole('button', { name: 'Clear search and filters' }).click()
  await expect(history.locator('.search input')).toHaveValue('')
  await expect(segmented.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
  await expect(cards).toHaveCount(20)

  // Pagination appends the next batch and keeps the counters loaded-only.
  await history.getByRole('button', { name: 'Load more' }).click()
  await expect(cards).toHaveCount(21)
  await expect(section.locator('small')).toHaveText('21 of 21 loaded')
  await expect(record.locator('b.win')).toHaveText('16 W')
  await expect(history.getByRole('button', { name: 'Load more' })).toHaveCount(0)

  // Card navigation still opens match detail.
  await cards.first().click()
  await expect(page).toHaveURL(/\/matches\/m-mirage-1$/)
})

test('Match History keeps loading, empty and error states intact', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, { matches: [] })
  await page.goto('/matches')
  const history = page.locator('.match-history')
  await expect(history.getByText('No matches found. Try another search.')).toBeVisible()
  await expect(history.locator('.record-strip')).toHaveCount(0)
  await expect(history.locator('.section-title small')).toHaveText('0 of 0 loaded')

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
  await expect(history.getByText('No matches found. Try another search.')).toBeVisible()
})

test('Profile page uses the Pro Max identity, accounts, appearance and preferences design', async ({
  page,
}) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {})
  let savedSettings: Record<string, unknown> | null = null
  await page.route((url) => url.pathname === '/v1/accounts/faceit', (route) => {
    if (route.request().method() === 'GET') {
      return fulfillJson(route, 200, { faceitId: 'faceit-alice', nickname: 'alice_faceit' })
    }
    return fulfillJson(route, 200, { ok: true })
  })
  await page.route((url) => url.pathname === '/v1/settings', (route) => {
    savedSettings = route.request().postDataJSON() as Record<string, unknown>
    return fulfillJson(route, 200, { ok: true })
  })
  await page.goto('/profile')

  const profilePage = page.locator('.profile-page')
  await expect(profilePage.locator('> h1')).toHaveText('Your profile')
  await expect(page.getByText('MAKE IT YOURS')).toHaveCount(0)

  // Identity card: left-aligned flex row with the amber top border.
  const identity = profilePage.locator('.profile-card.identity')
  await expect(identity).toBeVisible()
  const identityStyle = await identity.evaluate((el) => {
    const cs = getComputedStyle(el)
    return {
      display: cs.display,
      gap: cs.gap,
      padding: cs.padding,
      borderTop: cs.borderTop,
      background: cs.backgroundColor,
    }
  })
  expect(identityStyle.display).toBe('flex')
  expect(identityStyle.gap).toBe('14px')
  expect(identityStyle.padding).toBe('14px 16px')
  expect(identityStyle.borderTop).toBe('2px solid rgb(242, 179, 93)')
  expect(identityStyle.background).toBe('rgb(22, 29, 41)')
  const avatar = identity.locator('.avatar.large')
  await expect(avatar).toHaveText('A')
  const avatarStyle = await avatar.evaluate((el) => {
    const cs = getComputedStyle(el)
    const r = el.getBoundingClientRect()
    return { w: r.width, h: r.height, radius: cs.borderRadius, border: cs.border, bg: cs.backgroundColor, color: cs.color }
  })
  expect(avatarStyle).toMatchObject({
    w: 64,
    h: 64,
    radius: '6px',
    border: '1px solid rgb(61, 74, 99)',
    bg: 'rgb(30, 39, 55)',
    color: 'rgb(242, 179, 93)',
  })
  await expect(identity.locator('h2')).toHaveText('Alice Steam')
  await expect(identity.locator('h2')).toHaveCSS('font-size', '22px')
  await expect(identity.locator('.steam-id')).toHaveText('SteamID 76561198000000001')
  await expect(identity.locator('.pill')).toHaveText('STEAM VERIFIED')
  await expect(identity.locator('.pill')).toHaveCSS('border-radius', '4px')
  await expect(identity.getByRole('button', { name: 'Update from Steam' })).toBeVisible()

  // Connected accounts: slash heading, gold shield, orange F mark, linked name.
  const accountsTitle = profilePage.locator('.section-title').first().locator('h2')
  await expect(accountsTitle).toHaveText('Connected accounts')
  await expect(accountsTitle).toHaveCSS('text-transform', 'uppercase')
  const slash = await accountsTitle.evaluate((el) => {
    const cs = getComputedStyle(el, '::before')
    return [cs.width, cs.height, cs.backgroundColor, cs.transform]
  })
  expect(slash).toEqual(['3px', '14px', 'rgb(242, 179, 93)', 'matrix(1, 0, -0.249328, 1, 0, 0)'])
  const accounts = profilePage.locator('.accounts')
  await expect(accounts.locator('.settings-row').first()).toContainText('Connected securely')
  const shieldColor = await accounts
    .locator('.settings-row > svg')
    .first()
    .evaluate((el) => getComputedStyle(el).color)
  expect(shieldColor).toBe('rgb(242, 179, 93)')
  const mark = accounts.locator('.faceit-mark')
  await expect(mark).toHaveText('F')
  await expect(mark).toHaveCSS('background-color', 'rgb(255, 106, 19)')
  const unlink = accounts.getByRole('button', { name: 'Unlink', exact: true })
  await expect(unlink).toHaveCSS('min-width', '88px')
  await expect(unlink).toHaveCSS('min-height', '44px')
  await expect(unlink).toHaveCSS('background-color', 'rgb(30, 39, 55)')
  const faceitIdentity = accounts.locator('.faceit-identity')
  await expect(faceitIdentity).toContainText('Linked account')
  await expect(faceitIdentity.locator('strong')).toHaveText('alice_faceit')
  const viewLink = faceitIdentity.getByRole('link', { name: /View on FACEIT/ })
  await expect(viewLink).toHaveAttribute('href', 'https://www.faceit.com/en/players/alice_faceit')
  await expect(viewLink).toHaveAttribute('target', '_blank')
  await expect(profilePage.locator('.account-hint')).toContainText('public data lookup')

  // Appearance: amber selected theme, persisted.
  const themed = profilePage.getByRole('group', { name: 'Theme' })
  await expect(themed.getByRole('button', { name: 'dark', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  await themed.getByRole('button', { name: 'light', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(themed.getByRole('button', { name: 'light', exact: true })).toHaveCSS(
    'background-color',
    'rgb(242, 179, 93)'
  )
  expect(await page.evaluate(() => localStorage.getItem('cs2-theme'))).toBe('light')
  await themed.getByRole('button', { name: 'system', exact: true }).click()
  await expect(themed.getByRole('button', { name: 'system', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true'
  )
  await themed.getByRole('button', { name: 'dark', exact: true }).click()

  // Notification preferences: slashed panel heading, real checkboxes, real save.
  await expect(profilePage.locator('.panel-heading h2')).toHaveText('Notification preferences')
  const sound = profilePage.locator('label.settings-row').filter({ hasText: 'Sound' }).locator('input')
  const vibration = profilePage
    .locator('label.settings-row')
    .filter({ hasText: 'Vibration' })
    .locator('input')
  await expect(sound).toBeChecked()
  await expect(vibration).toBeChecked()
  await expect(sound).toHaveCSS('accent-color', 'rgb(242, 166, 51)')
  await sound.click()
  await profilePage.getByRole('button', { name: 'Save preferences' }).click()
  await expect(page.locator('.toast')).toHaveText('Preferences saved')
  expect(savedSettings).toMatchObject({ sound: false, vibration: true, sync_alerts: true, theme: 'dark' })

  // Companion link card, full-width sign out and the version footer.
  const companionLink = profilePage.locator('.link-list a')
  await expect(companionLink).toHaveAttribute('href', '/companion')
  await expect(companionLink).toContainText('Match companion capabilities')
  const signOut = profilePage.getByRole('button', { name: 'Sign out' })
  await expect(signOut).toHaveClass(/secondary sign-out/)
  await expect(signOut).toHaveCSS('min-height', '48px')
  await expect(profilePage.getByText('CS2 COMPANION · FOUNDATION 0.1.0')).toBeVisible()
})

test('Profile FACEIT unlink is a two-step confirmation that cannot be sent twice', async ({
  page,
}) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {})
  // Stateful session: /v1/me follows the link state the test drives.
  let linked = true
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) => fulfillJson(route, 200, { ...aliceProfile, faceitId: linked ? 'faceit-alice' : null })
  )
  await page.route(
    (url) => url.pathname === '/v1/me/profile/refresh',
    (route) =>
      fulfillJson(route, 200, {
        ...aliceProfile,
        faceitId: linked ? 'faceit-alice' : null,
        profileAvailable: true,
        profileSyncedAt: new Date().toISOString(),
      })
  )
  const deleteGate = deferred()
  let deletes = 0
  let posts = 0
  await page.route((url) => url.pathname === '/v1/accounts/faceit', async (route) => {
    const method = route.request().method()
    if (method === 'GET') {
      return fulfillJson(route, 200, { faceitId: 'faceit-alice', nickname: 'alice_faceit' })
    }
    if (method === 'DELETE') {
      deletes += 1
      await deleteGate.promise
      linked = false
      return fulfillJson(route, 200, { ok: true })
    }
    posts += 1
    linked = true
    return fulfillJson(route, 200, { ok: true })
  })
  await page.goto('/profile')
  const accounts = page.locator('.accounts')
  const unlink = accounts.getByRole('button', { name: 'Unlink', exact: true })
  await expect(unlink).toBeVisible()

  // First tap only asks; cancelling sends nothing and returns focus.
  await unlink.click()
  const confirm = accounts.locator('.confirm-unlink')
  await expect(confirm).toBeVisible()
  await expect(confirm).toContainText('Unlink FACEIT? Your stats and match history stay hidden')
  await expect(accounts.getByRole('button', { name: 'Unlink', exact: true })).toHaveCount(0)
  const danger = confirm.locator('.button.danger')
  await expect(danger).toHaveCSS('border-top-color', 'rgb(244, 130, 122)')
  await expect(confirm.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toHaveCount(0)
  await expect(unlink).toBeFocused()
  expect(deletes).toBe(0)

  // Second tap sends exactly one DELETE even if pressed again in flight.
  await unlink.click()
  await danger.click()
  await expect(danger).toHaveText('Unlinking…')
  await expect(danger).toHaveAttribute('aria-disabled', 'true')
  await expect(confirm.getByRole('button', { name: 'Cancel' })).toBeDisabled()
  await danger.click({ force: true }).catch(() => undefined)
  expect(deletes).toBe(1)
  deleteGate.resolve()
  await expect(page.locator('.toast')).toHaveText('FACEIT unlinked')
  await expect(confirm).toHaveCount(0)
  await expect(accounts.locator('.faceit-identity')).toHaveCount(0)
  const connect = accounts.getByRole('button', { name: 'Connect', exact: true })
  await expect(connect).toBeVisible()
  await expect(connect).toBeFocused()
  await expect(connect).toHaveCSS('background-color', 'rgb(242, 179, 93)')
  await expect(accounts).toContainText('Connect using your SteamID')

  // Linking again works through the same amber Connect button.
  await connect.click()
  await expect(accounts.getByRole('button', { name: 'Unlink', exact: true })).toBeVisible()
  expect(posts).toBe(1)
  expect(deletes).toBe(1)
})

test('Profile linked FACEIT name falls back honestly when the lookup fails', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {})
  await page.route((url) => url.pathname === '/v1/accounts/faceit', (route) =>
    fulfillJson(route, 404, { detail: 'Not found' })
  )
  await page.goto('/profile')
  const identity = page.locator('.faceit-identity')
  await expect(identity).toBeVisible()
  await expect(identity.locator('strong')).toHaveText('Name unavailable')
  await expect(identity.getByRole('link', { name: /View on FACEIT/ })).toHaveCount(0)
  await expect(page.locator('.accounts')).toContainText('Public account associated')
})
