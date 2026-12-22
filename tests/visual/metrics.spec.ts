/**
 * Objective UI measurements for the redesign audit (Before/After): records the
 * numbers instead of failing, so it can also run against an older build.
 * The enforced version of these checks is tests/e2e/accessibility.spec.ts.
 *
 * Writes JSON to METRICS_OUT (default artifacts/visual/metrics.json).
 */
import AxeBuilder from '@axe-core/playwright'
import { test, type Page } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { layoutReport } from '../e2e/support/layout'
import { mockAppData, mockSessionUser } from '../e2e/support/mocks'
import * as fx from './fixtures'
import type { Profile } from '../../packages/types'

const OUT = process.env.METRICS_OUT || 'artifacts/visual/metrics.json'

const SCREENS: { name: string; path: string; user?: Profile | null; theme?: 'light' }[] = [
  { name: 'welcome', path: '/welcome', user: null },
  { name: 'home', path: '/' },
  { name: 'stats', path: '/stats' },
  { name: 'matches', path: '/matches' },
  { name: 'match-detail', path: '/matches/1-fx-mirage' },
  { name: 'profile', path: '/profile' },
  { name: 'home-light', path: '/', theme: 'light' },
  { name: 'match-detail-light', path: '/matches/1-fx-mirage', theme: 'light' },
  { name: 'profile-light', path: '/profile', theme: 'light' },
]

const results: Record<string, unknown> = {}

async function measure(page: Page) {
  const report = await layoutReport(page)
  const fold = await page.evaluate(() => {
    const nav = document.querySelector('.bottom-nav')
    const bottom = nav ? nav.getBoundingClientRect().top : window.innerHeight
    return {
      scrollHeight: document.documentElement.scrollHeight,
      matchRowsAboveNav: Array.from(document.querySelectorAll('.match-row')).filter(
        (row) => row.getBoundingClientRect().bottom <= bottom
      ).length,
    }
  })
  const { violations } = await new AxeBuilder({ page }).analyze()
  return {
    ...fold,
    horizontalOverflow: report.horizontalOverflow,
    clippedText: report.clippedText,
    targetsUnder44: report.smallTargets,
    textUnder12px: report.tinyText.length,
    axe: violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      count: v.nodes.length,
      examples: v.nodes.slice(0, 6).map((n) => n.target.join(' ')),
    })),
  }
}

for (const screen of SCREENS) {
  for (const width of [320, 360, 390] as const) {
    test(`metrics ${screen.name} @ ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: { 320: 640, 360: 780, 390: 844 }[width] })
      await page.emulateMedia({ reducedMotion: 'reduce' })
      if (screen.theme)
        await page.addInitScript((t) => localStorage.setItem('cs2-theme', t), screen.theme)
      await mockSessionUser(page, screen.user === undefined ? fx.profile : screen.user)
      await mockAppData(page, {
        stats: fx.stats,
        matches: fx.matches,
        snapshots: fx.snapshots,
        matchDetails: { '1-fx-mirage': { players: fx.detailPlayers } as never },
        faceitAccount: fx.faceitAccount,
      })
      await page.goto(screen.path)
      await page.waitForLoadState('networkidle')
      await page.evaluate(() => document.fonts.ready)
      await page.waitForTimeout(250)
      results[`${screen.name}@${width}`] = await measure(page)
    })
  }
}

test.afterAll(() => {
  mkdirSync(dirname(OUT), { recursive: true })
  writeFileSync(OUT, JSON.stringify(results, null, 2))
})
