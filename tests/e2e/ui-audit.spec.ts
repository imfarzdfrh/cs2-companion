import { mkdir } from 'node:fs/promises'
import { test, expect, type Page } from '@playwright/test'
import { aliceProfile, fulfillJson, mockAppData, mockSessionUser, sampleStats } from './support/mocks'
import { mockMarket } from './support/market'

const widths = [320, 360, 375, 390, 414, 430, 480, 768, 1280]
const root = 'artifacts/ui-audit'

async function fixture(page: Page, level: number | null = 7) {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page, {
    stats: { ...sampleStats, level },
    notifications: [
      { id: 1, title: 'Your FACEIT sync is ready', read: false, date: '2026-12-24T12:00:00Z' },
      { id: 2, title: 'A new ELO snapshot was recorded', read: true, date: '2026-12-23T12:00:00Z' },
    ],
  })
  // The experimental Pro Max branches also request this endpoint. It is not
  // needed by main, but the same fixture makes visual comparisons reproducible.
  await page.route((url) => url.pathname === '/v1/accounts/faceit', (route) =>
    fulfillJson(route, 200, { faceitId: 'faceit-alice', nickname: 'alice_faceit' })
  )
}

async function ready(page: Page, path: string, selector: string) {
  await page.goto(path, { waitUntil: 'domcontentloaded' })
  await expect(page.locator(selector).first()).toBeVisible({ timeout: 15_000 })
  await page.evaluate(() => document.fonts.ready)
  await page.evaluate(() => Promise.all(
    [...document.images].filter((image) => image.loading !== 'lazy')
      .map((image) => image.complete ? Promise.resolve() : new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, 3000)
        image.addEventListener('load', () => { clearTimeout(timer); resolve() }, { once: true })
        image.addEventListener('error', () => { clearTimeout(timer); resolve() }, { once: true })
      }))
  ))
}

async function navigate(page: Page, path: string, selector: string) {
  if (path === '/notifications') await page.getByRole('link', { name: 'Notifications' }).click()
  else {
    const label = ({ '/': 'Home', '/profile': 'Profile', '/stats': 'Stats', '/matches': 'Matches', '/inventory': 'Inventory' } as const)[path as '/' | '/profile' | '/stats' | '/matches' | '/inventory']
    await page.getByRole('navigation').getByRole('link', { name: label }).click()
  }
  await expect(page.locator(selector).first()).toBeVisible({ timeout: 15_000 })
  await page.evaluate(() => document.fonts.ready)
}

async function refreshBadge(page: Page, path = '/') {
  await navigate(page, '/profile', '.profile-card')
  await navigate(page, path, '.rank-level strong')
}

async function capture(page: Page, path: string, fullPage = false) {
  await page.screenshot({ path, fullPage, animations: 'disabled', caret: 'hide' })
}

test('capture UI audit screenshots (fixture data only)', async ({ browser }) => {
  test.setTimeout(240_000)
  const stage = process.env.UI_AUDIT_CAPTURE || 'current'
  const selected = process.env.UI_AUDIT_WIDTHS?.split(',').map(Number) ?? widths
  const baseURL = process.env.UI_AUDIT_BASE_URL || 'http://localhost:3000'
  for (const width of selected) {
    const directory = `${root}/${stage}/${width}`
    await mkdir(directory, { recursive: true })
    const context = await browser.newContext({
      baseURL, viewport: { width, height: width >= 768 ? 900 : 844 }, deviceScaleFactor: 1,
      isMobile: width < 768, hasTouch: width < 768, reducedMotion: 'reduce',
    })
    const page = await context.newPage()
    page.setDefaultTimeout(15_000)
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(error.message))
    await fixture(page)
    await mockMarket(page)

    await ready(page, '/', '.rank-level strong')
    await expect(page.locator('.rank-level strong')).toHaveText('7')
    await expect(page.locator('.match-row').first()).toBeVisible()
    await capture(page, `${directory}/homepage.png`)
    if (width === 390) await capture(page, `${directory}/homepage-full.png`, true)
    await page.locator('.app-header').screenshot({ path: `${directory}/header.png`, animations: 'disabled' })
    await page.locator('.rank-display').screenshot({ path: `${directory}/faceit-badge.png`, animations: 'disabled' })
    await page.locator('.bottom-nav').screenshot({ path: `${directory}/navigation.png`, animations: 'disabled' })

    if (process.env.UI_AUDIT_ONLY !== 'home') {
      for (const [path, selector, name] of [
        ['/profile', '.profile-card', 'profile'],
        ['/stats', '.rank-display', 'statistics'],
        ['/matches', '.match-row', 'matches'],
        ['/inventory', '.inventory-card', 'inventory'],
        ['/notifications', '.notice', 'notifications'],
      ]) {
        await navigate(page, path!, selector!)
        await capture(page, `${directory}/${name}.png`, true)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      }
    }

    if (process.env.UI_AUDIT_ONLY !== 'home') {
      await ready(page, '/market', '.market-page')
      await expect(page.locator('.market-card')).toHaveCount(3)
      await capture(page, `${directory}/market.png`, true)
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      if (width === 390) {
        await page.locator('.market-card').first().click()
        await expect(page.getByRole('dialog', { name: /Redline/ })).toBeVisible()
        await capture(page, `${directory}/market-details.png`)
        await page.keyboard.press('Escape')
        await ready(page, '/profile', '.profile-card')
        await page.getByRole('button', { name: 'light', exact: true }).click()
        await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
        await ready(page, '/market', '.market-page')
        await capture(page, `${directory}/market-light.png`, true)
      }
    }

    if (width === 390 && process.env.UI_AUDIT_ONLY !== 'home') {
      await page.getByRole('navigation').getByRole('link', { name: 'Stats' }).click()
      await page.locator('.bottom-nav').screenshot({ path: `${directory}/navigation-stats.png`, animations: 'disabled' })
      for (const level of [1, 2, 3, 4, 7, 8, 10, null]) {
        await page.route((url) => url.pathname === '/v1/stats', (route) =>
          fulfillJson(route, 200, { ...sampleStats, level })
        )
        await refreshBadge(page)
        await expect(page.locator('.rank-level strong')).toHaveText(level === null ? '—' : String(level))
        await page.locator('.rank-display').screenshot({ path: `${directory}/badge-${level ?? 'unavailable'}.png`, animations: 'disabled' })
      }
      if (stage === 'final') {
        await page.route((url) => url.pathname === '/v1/stats', (route) =>
          fulfillJson(route, 200, { ...sampleStats, level: 7 })
        )
        await navigate(page, '/profile', '.profile-card')
        await page.getByRole('button', { name: 'light', exact: true }).click()
        await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
        await navigate(page, '/', '.rank-level strong')
        await expect(page.locator('.rank-level strong')).toHaveText('7')
        await capture(page, `${directory}/light-homepage.png`)
        await page.locator('.app-header').screenshot({ path: `${directory}/light-header.png`, animations: 'disabled' })
        await page.locator('.rank-display').screenshot({ path: `${directory}/light-faceit-badge.png`, animations: 'disabled' })
        await page.locator('.bottom-nav').screenshot({ path: `${directory}/light-navigation.png`, animations: 'disabled' })
      }
    }
    expect(errors).toEqual([])
    await context.close()
  }
})

const colors = [
  '#E5E7EB', '#35C76B', '#35C76B', '#EAC34C', '#EAC34C',
  '#EAC34C', '#EAC34C', '#EF4444', '#EF4444', '#EF4444',
]
const rgb = (hex: string) => {
  const value = parseInt(hex.slice(1), 16)
  return `rgb(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255})`
}

async function assertBadge(page: Page, level: number | null) {
  const number = page.locator('.rank-level strong')
  await expect(number).toHaveText(level === null ? '—' : String(level))
  await expect(number).toBeVisible()
  await expect(page.locator('.rank-level small, .rank-level > span')).toHaveCount(0)
  await expect(page.locator('.rank-level')).toHaveAttribute('role', 'img')
  await expect(page.locator('.rank-level')).toHaveAttribute('aria-label', level === null ? 'FACEIT level unavailable' : `FACEIT level ${level}`)
  await expect(number).toHaveCSS('color', rgb(level === null ? '#94A3B8' : colors[level - 1]!))
  await expect(page.locator('.rank-ring')).toHaveCSS('animation-name', 'none')
  const geometry = await page.evaluate(() => {
    const emblem = document.querySelector('.rank-emblem')!.getBoundingClientRect()
    const number = document.querySelector('.rank-level strong')!.getBoundingClientRect()
    return {
      dx: Math.abs(number.x + number.width / 2 - (emblem.x + emblem.width / 2)),
      dy: Math.abs(number.y + number.height / 2 - (emblem.y + emblem.height / 2)),
      fits: number.width <= emblem.width - 8 && number.height <= emblem.height - 8,
      overflow: document.documentElement.scrollWidth > innerWidth,
    }
  })
  expect(geometry.dx).toBeLessThan(1)
  expect(geometry.dy).toBeLessThan(1)
  expect(geometry.fits).toBe(true)
  expect(geometry.overflow).toBe(false)
  await expect(page.locator('.rank-scale-labels b')).toHaveText(level === null ? 'LEVEL UNAVAILABLE' : `LEVEL ${level} / 10`)
  await expect(page.locator('.rank-segments .filled')).toHaveCount(level ?? 0)
  if (level === null) await expect(page.locator('.rank-emblem')).toHaveClass(/rank-unavailable/)
  else await expect(page.locator('.rank-emblem')).not.toHaveClass(/rank-unavailable/)
}

test('FACEIT badge uses real tiers, centers 1–10 and never fabricates unavailable levels', async ({ page }) => {
  test.setTimeout(120_000)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await fixture(page)
  let current: unknown = 1
  await page.route((url) => url.pathname === '/v1/stats', (route) => fulfillJson(route, 200, { ...sampleStats, level: current }))
  await page.setViewportSize({ width: 390, height: 844 })
  await ready(page, '/', '.rank-level strong')
  for (let level = 1; level <= 10; level++) {
    current = level
    if (level !== 1) await refreshBadge(page)
    await assertBadge(page, level)
  }
  for (const width of widths) {
    await page.setViewportSize({ width, height: 844 })
    current = 10
    await refreshBadge(page)
    await assertBadge(page, 10)
    current = null
    await refreshBadge(page, '/stats')
    await assertBadge(page, null)
  }
  for (const invalid of [0, -1, 11, 2.5, '8']) {
    current = invalid
    await refreshBadge(page)
    await assertBadge(page, null)
  }
})

test('header has only the brand/back action and working bell; profile remains elsewhere', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await fixture(page)
  for (const width of widths) {
    await page.setViewportSize({ width, height: 844 })
    await ready(page, '/', '.rank-level strong')
    const header = page.locator('.app-header')
    await expect(header.locator('a')).toHaveCount(2)
    await expect(header.getByRole('link', { name: 'CS2 Companion home' })).toBeVisible()
    await expect(header.getByRole('link', { name: 'Notifications' })).toBeVisible()
    await expect(header.locator('.header-actions, .header-identity, .header-avatar, .header-name, .avatar')).toHaveCount(0)
    await expect(header).not.toContainText(aliceProfile.nickname)
    const bell = await header.getByRole('link', { name: 'Notifications' }).boundingBox()
    expect(bell!.width).toBeGreaterThanOrEqual(44)
    expect(bell!.height).toBeGreaterThanOrEqual(44)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  await page.getByRole('navigation').getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText(aliceProfile.nickname)
  await page.getByRole('navigation').getByRole('link', { name: 'Home' }).click()
  await expect(page.locator('.player-identity h1')).toHaveText(aliceProfile.nickname)
  await page.locator('.match-row').first().click()
  await expect(page.locator('.app-header').getByRole('link', { name: 'Back to matches' })).toBeVisible()
  await expect(page.locator('.app-header').getByRole('link', { name: 'Notifications' })).toBeVisible()
  await page.getByRole('link', { name: 'Notifications' }).click()
  await expect(page.getByRole('heading', { name: 'Notifications' })).toBeVisible()
  await expect(page.locator('.notice')).toHaveCount(2)
  await page.route((url) => url.pathname === '/v1/notifications/1/read', (route) => route.fulfill({ status: 204 }))
  await page.getByRole('button', { name: /Your FACEIT sync is ready/ }).click()
  await expect(page.getByRole('button', { name: /Your FACEIT sync is ready/ })).toContainText('Read')
  await expect(page.getByRole('navigation').getByRole('link', { name: 'Home' })).toBeVisible()
})

test('Pro Max mobile navigation preserves routes, indicator, targets and accessible labels', async ({ page }) => {
  await fixture(page)
  const tabs = ['Home', 'Stats', 'Matches', 'Inventory', 'Profile']
  for (const width of widths) {
    await page.setViewportSize({ width, height: 844 })
    await ready(page, '/', '.rank-level strong')
    const nav = page.locator('.bottom-nav')
    await expect(nav.getByRole('link')).toHaveCount(5)
    await expect(nav.locator('.nav-label')).toHaveText(tabs)
    const result = await nav.evaluate((el) => {
      const links = [...el.querySelectorAll('a')]
      const style = getComputedStyle(el)
      const indicator = el.querySelector('.nav-indicator')!
      const indicatorStyle = getComputedStyle(indicator)
      const tick = getComputedStyle(indicator, '::after')
      const icon = el.querySelector('.nav-icon')!
      return {
        bottom: style.bottom,
        padding: style.padding,
        radius: style.borderRadius,
        border: style.border,
        container: style.containerType,
        indicatorRadius: indicatorStyle.borderRadius,
        indicatorTransition: indicatorStyle.transition,
        top: [tick.width, tick.height, tick.backgroundColor, tick.borderRadius],
        active: getComputedStyle(el.querySelector('a.selected')!).color,
        inactive: getComputedStyle(el.querySelector('a:not(.selected)')!).color,
        font: getComputedStyle(links[0]!).fontFamily.split(',')[0],
        fontSize: getComputedStyle(links[0]!).fontSize,
        icon: [getComputedStyle(icon).width, getComputedStyle(icon).height],
        iconTransition: getComputedStyle(icon).transition,
        targets: links.map((link) => ({ width: link.getBoundingClientRect().width, height: link.getBoundingClientRect().height })),
        overflow: document.documentElement.scrollWidth > innerWidth,
      }
    })
    expect(result.bottom).toBe('8px')
    expect(result.padding).toBe('4px')
    expect(result.radius).toBe('14px')
    expect(result.border).toBe('1px solid rgb(61, 74, 99)')
    expect(result.container).toBe('inline-size')
    expect(result.indicatorRadius).toBe('10px')
    expect(result.indicatorTransition).toContain('0.18s cubic-bezier(0.2, 0.7, 0.2, 1)')
    expect(result.top).toEqual(['28px', '3px', 'rgb(242, 179, 93)', '0px 0px 3px 3px'])
    expect(result.active).toBe('rgb(242, 179, 93)')
    expect(result.inactive).toBe('rgb(150, 163, 184)')
    expect(result.font).toBe('"Barlow Condensed"')
    expect(result.fontSize).toBe('12px')
    expect(result.icon).toEqual(['28px', '24px'])
    expect(result.iconTransition).toContain('0.1s cubic-bezier(0.2, 0.7, 0.2, 1)')
    expect(result.targets.every((target) => target.width >= 44 && target.height >= 44)).toBe(true)
    expect(result.overflow).toBe(false)
  }
  await page.setViewportSize({ width: 390, height: 844 })
  const nav = page.locator('.bottom-nav')
  for (const [index, label] of tabs.entries()) {
    await nav.getByRole('link', { name: label }).click()
    await expect(nav.locator('a.selected')).toHaveText(label)
    await expect(nav.locator('a.selected')).toHaveAttribute('aria-current', 'page')
    await expect.poll(() => page.locator('.nav-indicator').evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).m41)).toBeCloseTo(72.8 * index, 0)
  }
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.nav-indicator')).toHaveCSS('transition-property', 'none')
  await expect(page.locator('.nav-icon').first()).toHaveCSS('transition-property', 'none')
  await page.locator('.bottom-nav').evaluate((el) => { (el as HTMLElement).style.fontSize = '32px' })
  const hiddenLabels = await nav.locator('.nav-label').evaluateAll((labels) => labels.every((el) => getComputedStyle(el).position === 'absolute' && getComputedStyle(el).clipPath === 'inset(50%)'))
  expect(hiddenLabels).toBe(true)
  for (const label of tabs) await expect(nav.getByRole('link', { name: label })).toBeVisible()
})

test('approved navigation honors light theme and mobile safe-area insets', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await fixture(page)
  await ready(page, '/', '.rank-level strong')
  const nav = page.locator('.bottom-nav')
  await expect(nav).toHaveCSS('bottom', '8px')
  await expect(page.locator('.page')).toHaveCSS('padding-bottom', '112px')
  await expect(page.locator('.app-header')).toHaveCSS('padding-top', '6px')

  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { top: 24, bottom: 34 } })
  await expect(nav).toHaveCSS('bottom', '42px')
  await expect(page.locator('.page')).toHaveCSS('padding-bottom', '146px')
  await expect(page.locator('.app-header')).toHaveCSS('padding-top', '30px')
  const bounds = await nav.boundingBox()
  expect(844 - bounds!.y - bounds!.height).toBeCloseTo(42, 0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)

  await navigate(page, '/profile', '.profile-card')
  await page.getByRole('button', { name: 'light', exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await navigate(page, '/', '.rank-level strong')
  await expect(nav).toHaveCSS('bottom', '42px')
  await expect(nav).toHaveCSS('--nav-surface', /^#fff(?:fff)?$/i)
  await expect(nav).toHaveCSS('border-color', 'rgb(182, 191, 206)')
  await expect(nav.locator('a.selected')).toHaveCSS('color', 'rgb(133, 80, 0)')
  await expect(nav.locator('a.selected .nav-label')).toHaveCSS('color', 'rgb(133, 80, 0)')
  await expect(nav.locator('a.selected .nav-icon')).toHaveCSS('color', 'rgb(133, 80, 0)')
  expect(await nav.locator('.nav-indicator').evaluate((el) => getComputedStyle(el, '::after').backgroundColor)).toBe('rgb(133, 80, 0)')
  await expect(nav.locator('a:not(.selected)').first()).toHaveCSS('color', 'rgb(85, 97, 120)')
  await expect(page.locator('.rank-level strong')).toHaveCSS('color', 'rgb(234, 195, 76)')
  await expect(page.locator('.app-header').getByRole('link', { name: 'Notifications' })).toBeVisible()
  await expect(page.locator('.app-header .header-identity, .app-header .header-avatar, .app-header .header-name')).toHaveCount(0)
  await mockMarket(page)
  await ready(page, '/market', '.market-page')
  await expect(page.locator('.app-header')).toHaveCSS('padding-top', '30px')
  await expect(page.locator('.market-page')).toHaveCSS('padding-bottom', '146px')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: {} })
})
