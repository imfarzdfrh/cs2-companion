import { test, expect } from '@playwright/test'
import { mockAppData, mockSessionUser, aliceProfile } from './support/mocks'

test('Barlow Condensed is self-hosted and drives the mobile type hierarchy', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  const fontRequests: string[] = []
  const externalFontRequests: string[] = []
  const consoleErrors: string[] = []
  page.on('request', (request) => {
    const url = request.url()
    if (request.resourceType() === 'font') fontRequests.push(url)
    if (/fonts\.googleapis\.com|fonts\.gstatic\.com|use\.typekit\.net/i.test(url)) {
      externalFontRequests.push(url)
    }
  })
  page.on('pageerror', (error) => consoleErrors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text())
  })

  await page.goto('/')
  await expect(page.locator('.rank-link')).toBeVisible()
  await expect(page.locator('.match-row').first()).toBeVisible()
  await page.evaluate(() => document.fonts.ready)

  const typography = await page.evaluate(() => {
    const weight = (selector: string) => {
      const element = document.querySelector(selector)
      return element ? getComputedStyle(element).fontWeight : null
    }
    const styles = [...document.styleSheets]
      .map((sheet) => {
        try {
          return [...sheet.cssRules].map((rule) => rule.cssText).join(' ')
        } catch {
          return ''
        }
      })
      .join(' ')
    return {
      family: getComputedStyle(document.body).fontFamily,
      pageTitle: weight('.player-identity h1'),
      stat: weight('.stat-card strong'),
      faceit: weight('.rank-level strong'),
      elo: weight('.rank-value strong'),
      score: weight('.match-result b'),
      navigation: weight('.bottom-nav a'),
      loaded:
        document.fonts.check('400 16px "Barlow Condensed"') &&
        document.fonts.check('800 48px "Barlow Condensed"'),
      noChakraPetch: !/Chakra\s*Petch/i.test(styles),
      width: document.documentElement.scrollWidth,
    }
  })

  expect(typography.family).toContain('Barlow Condensed')
  expect(typography.pageTitle).toBe('700')
  expect(typography.stat).toBe('700')
  expect(typography.faceit).toBe('800')
  expect(typography.elo).toBe('800')
  expect(typography.score).toBe('800')
  expect(typography.navigation).toBe('600')
  expect(typography.loaded).toBe(true)
  expect(typography.noChakraPetch).toBe(true)
  expect(typography.width).toBeLessThanOrEqual(390)
  expect(await page.locator('link[rel="preload"][as="font"]').count()).toBe(2)
  expect(fontRequests.length).toBeGreaterThan(0)
  expect(fontRequests.every((url) => new URL(url).origin === new URL(page.url()).origin)).toBe(true)
  expect(externalFontRequests).toEqual([])

  await page.goto('/__font-fallback-test__')
  const utilityFont = await page
    .locator('.font-sans')
    .first()
    .evaluate((element) => getComputedStyle(element).fontFamily)
  expect(utilityFont).toContain('Barlow Condensed')
  expect(consoleErrors).toEqual([])
})
