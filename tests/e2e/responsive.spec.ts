import { test, expect } from '@playwright/test'
import { mockAppData, mockSessionUser, aliceProfile, fulfillJson, deferred } from './support/mocks'

// Matrix cells that the existing suite does not cover: the width sweep
// 320–430px exists for the dark theme only, and reduced motion, long
// content, orientation and keyboard viewports had no regression tests.

const WIDTHS = [320, 360, 390, 412, 430]

test('light theme stays within the viewport at 320–430px', async ({ page }) => {
  test.setTimeout(120_000)
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.goto('/profile')
  await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
  await page.getByRole('button', { name: 'light', exact: true }).click()
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 844 })
    for (const route of ['', 'matches', 'inventory', 'profile']) {
      await page.goto('/' + route)
      // Generous readiness budget: this matrix loop makes 20 navigations and
      // the SPA route chunks may compile lazily on a cold dev server.
      await expect(page.locator('main h1').first()).toBeVisible({ timeout: 15_000 })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
      ).toBe(true)
    }
  }
})

test('reduced motion disables entrance, tactical and navigation animations', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  // Gate the stats response so the loading skeleton stays on screen while its
  // computed animation is inspected.
  const statsGate = deferred()
  await page.route(
    (url) => url.pathname === '/v1/stats',
    async (route) => {
      await statsGate.promise
      await fulfillJson(route, 200, {
        source: 'faceit',
        kd: '1.24',
        winRate: '56',
        hs: '48',
        elo: 1842,
        level: 8,
        matches: '248',
        streak: '3',
      })
    }
  )
  await page.goto('/')
  // The dashboard can show more than one skeleton section at once (stats and
  // matches load independently): pin the first one explicitly.
  await expect(page.locator('.skeleton[role="status"]').first()).toBeVisible()
  const skeletonAnim = await page
    .locator('.skeleton')
    .first()
    .evaluate((el) => getComputedStyle(el).animationName)
  expect(skeletonAnim).toBe('none')
  statsGate.resolve()
  await expect(page.locator('.rank-link')).toBeVisible()
  await page.waitForTimeout(350)
  const styles = await page.evaluate(() => {
    const animation = (selector: string) => {
      const el = document.querySelector(selector)
      return el ? getComputedStyle(el).animationName : 'missing'
    }
    const transition = (selector: string) => {
      const el = document.querySelector(selector)
      return el ? getComputedStyle(el).transitionProperty : 'missing'
    }
    return {
      rankRing: animation('.rank-ring'),
      rankLevel: animation('.rank-level'),
      rankValue: animation('.rank-value strong'),
      rankFill: animation('.rank-segments i.filled'),
      page: animation('.page'),
      statCard: animation('.stat-card'),
      matchRow: animation('.match-row'),
      navIndicator: transition('.bottom-nav .nav-indicator'),
      navIcon: transition('.nav-icon'),
    }
  })
  expect(styles.rankRing).toBe('none')
  expect(styles.rankLevel).toBe('none')
  expect(styles.rankValue).toBe('none')
  expect(styles.rankFill).toBe('none')
  expect(styles.page).toBe('none')
  expect(styles.statCard).toBe('none')
  expect(styles.matchRow).toBe('none')
  expect(styles.navIndicator).toBe('none')
  expect(styles.navIcon).toBe('none')
})

test('very long player name wraps without horizontal overflow', async ({ page }) => {
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) =>
      fulfillJson(route, 200, {
        ...aliceProfile,
        nickname: 'VeryLongPlayerNameWithoutSpacesThatMustWrapGracefullyAcrossLines1234567890',
      })
  )
  await mockAppData(page)
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/')
    await expect(page.locator('.player-identity h1')).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    ).toBe(true)
    await page.goto('/profile')
    await expect(page.locator('.profile-card h2')).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    ).toBe(true)
  }
})

test('landscape orientation keeps the shell usable', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.setViewportSize({ width: 844, height: 390 })
  for (const route of ['', 'inventory', 'matches']) {
    await page.goto('/' + route)
    await expect(page.locator('main h1').first()).toBeVisible({ timeout: 15_000 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    ).toBe(true)
    await expect(page.locator('.bottom-nav')).toHaveCSS('position', 'fixed')
  }
})

test('keyboard-height viewport keeps the focused control visible', async ({ page }) => {
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.setViewportSize({ width: 390, height: 420 })
  await page.goto('/matches')
  const search = page.getByLabel('Search matches')
  await search.click()
  await expect(search).toBeFocused()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
  ).toBe(true)
  const box = await search.boundingBox()
  expect(box).not.toBeNull()
  expect(box!.y + box!.height).toBeLessThanOrEqual(421)
})
