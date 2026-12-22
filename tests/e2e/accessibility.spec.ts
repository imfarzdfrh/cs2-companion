/**
 * Every screen at the narrowest supported width (320px), in both themes:
 * no axe violations, and nothing lost at normal or 200% text.
 */
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { catalogItems, mockAppData, mockSessionUser } from './support/mocks'
import { layoutReport, scaleText } from './support/layout'
import * as fx from '../visual/fixtures'

test.use({ viewport: { width: 320, height: 640 }, contextOptions: { reducedMotion: 'reduce' } })

// One series with the same map twice, so the scoreboards are exercised too.
const players = [1, 2].flatMap((mapNumber) =>
  fx.detailPlayers.map((player) => ({ ...player, mapNumber }))
)

async function open(page: Page, path: string, theme: 'dark' | 'light') {
  await page.addInitScript((value) => localStorage.setItem('cs2-theme', value), theme)
  await mockSessionUser(page, path === '/welcome' ? null : fx.longNameProfile)
  await mockAppData(page, {
    stats: fx.stats,
    matches: fx.matches,
    snapshots: fx.snapshots,
    catalog: catalogItems,
    faceitAccount: fx.faceitAccount,
    notifications: [
      {
        id: 1,
        title: 'Fixture notice',
        date: '2026-12-01T00:00:00Z',
        read: false,
      },
    ],
    matchDetails: { '1-fx-mirage': { players, playerSide: 'faction1' } as never },
  })
  await page.goto(path)
  await page.waitForLoadState('networkidle')
  await page.evaluate(() => document.fonts.ready)
}

const SCREENS = [
  '/welcome',
  '/',
  '/stats',
  '/matches',
  '/matches/1-fx-mirage',
  '/profile',
  '/inventory',
  '/notifications',
  '/companion',
]

for (const path of SCREENS) {
  for (const theme of ['dark', 'light'] as const) {
    test(`${path} (${theme}) is accessible and reflows at 320px`, async ({ page }) => {
      await open(page, path, theme)
      // The unlink confirmation is part of Profile's layout.
      if (path === '/profile') await page.getByRole('button', { name: 'Unlink' }).click()

      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([])
      expect(await layoutReport(page)).toEqual({
        horizontalOverflow: false,
        clippedText: [],
        smallTargets: [],
        tinyText: [],
      })

      await scaleText(page, 2)
      const enlarged = await layoutReport(page)
      expect(enlarged.horizontalOverflow).toBe(false)
      expect(enlarged.clippedText).toEqual([])
    })
  }
}

test('navigation links keep their names when large text hides the labels', async ({ page }) => {
  await open(page, '/', 'dark')
  const nav = page.getByRole('navigation', { name: 'Main navigation' })
  await expect(nav.getByText('Inventory')).toBeInViewport({ ratio: 1 })
  await scaleText(page, 2)
  // Visually hidden (1px), still each link's accessible name.
  expect((await nav.getByText('Inventory').boundingBox())!.width).toBeLessThan(2)
  await expect(nav.getByRole('link', { name: 'Inventory' })).toBeVisible()
})

const inertCount = (page: Page) => page.locator('[inert]').count()
const behindDialog = (page: Page, selector: string) =>
  page.locator(selector).evaluate((element) => !!element.closest('[inert]'))

test('the skin preview dialog holds focus and returns it', async ({ page }) => {
  await open(page, '/inventory', 'dark')
  const opener = page.getByRole('button', { name: 'View skin render' })
  const dialog = page.getByRole('dialog')
  const close = dialog.getByRole('button', { name: 'Close preview' })
  const done = dialog.getByRole('button', { name: 'Done' })

  await opener.click()
  await expect(close).toBeFocused()
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  expect(await behindDialog(page, '.bottom-nav')).toBe(true)
  expect(await behindDialog(page, '.app-header')).toBe(true)
  expect(await behindDialog(page, '.skin-showcase')).toBe(true)

  await page.keyboard.press('Tab')
  await expect(done).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(done).toBeFocused()

  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(opener).toBeFocused()
  expect(await inertCount(page)).toBe(0)

  await opener.click()
  await done.click()
  await expect(opener).toBeFocused()
  expect(await inertCount(page)).toBe(0)
})

test('leaving Inventory with the dialog open leaves the app usable', async ({ page }) => {
  await open(page, '/', 'dark')
  await page.getByRole('navigation').getByRole('link', { name: 'Inventory' }).click()
  await page.getByRole('button', { name: 'View skin render' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.goBack()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(await inertCount(page)).toBe(0)
  expect(await page.evaluate(() => document.body.style.overflow)).toBe('')
})
