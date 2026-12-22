/**
 * Objective UI measurements for the redesign audit (Before/After).
 *
 * Optional accessibility scan: set AXE_PATH to a local axe-core/axe.min.js
 * (axe-core is deliberately not a repository dependency).
 * Writes JSON to METRICS_OUT (default artifacts/visual/metrics.json).
 */
import { test, type Page } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { mockAppData, mockSessionUser } from '../e2e/support/mocks'
import * as fx from './fixtures'
import type { Profile } from '../../packages/types'

const OUT = process.env.METRICS_OUT || 'artifacts/visual/metrics.json'
const AXE = process.env.AXE_PATH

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
  return page.evaluate(() => {
    const visible = (el: Element) => {
      const style = getComputedStyle(el)
      const box = el.getBoundingClientRect()
      return (
        style.visibility !== 'hidden' && style.display !== 'none' && box.width > 0 && box.height > 0
      )
    }
    const label = (el: Element) =>
      (
        el.getAttribute('aria-label') ||
        (el as HTMLElement).innerText ||
        el.getAttribute('placeholder') ||
        el.tagName
      )
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 40)
    // A checkbox inside a <label> is targeted through the whole label.
    const targets = Array.from(
      document.querySelectorAll(
        'a[href], button, select, input:not([type=checkbox]), label:has(input[type=checkbox]), summary'
      )
    ).filter(visible)
    const small = targets
      .map((el) => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.width < 43.5 || box.height < 43.5)
      .map(({ el, box }) => `${label(el)} (${Math.round(box.width)}x${Math.round(box.height)})`)
    const textElements = Array.from(document.querySelectorAll('body *')).filter(
      (el) =>
        visible(el) &&
        Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent!.trim())
    )
    const tiny = textElements.filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12)
    const nav = document.querySelector('.bottom-nav')
    const fold = nav ? nav.getBoundingClientRect().top : window.innerHeight
    const rows = Array.from(document.querySelectorAll('.match-row'))
    return {
      scrollHeight: document.documentElement.scrollHeight,
      horizontalOverflow:
        document.documentElement.scrollWidth > document.documentElement.clientWidth,
      interactiveTargets: targets.length,
      targetsUnder44: small,
      textUnder12px: tiny.length,
      matchRowsAboveNav: rows.filter((r) => r.getBoundingClientRect().bottom <= fold).length,
    }
  })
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
      })
      await page.goto(screen.path)
      await page.waitForLoadState('networkidle')
      await page.evaluate(() => document.fonts.ready)
      await page.waitForTimeout(250)
      const data: Record<string, unknown> = await measure(page)
      if (AXE) {
        await page.addScriptTag({ path: AXE })
        data.axe = await page.evaluate(async () => {
          // @ts-expect-error injected global
          const report = await window.axe.run(document, { resultTypes: ['violations'] })
          return report.violations.map(
            (v: { id: string; impact: string; nodes: { target: string[] }[] }) => ({
              id: v.id,
              impact: v.impact,
              count: v.nodes.length,
              examples: v.nodes.slice(0, 6).map((n) => n.target.join(' ')),
            })
          )
        })
      }
      results[`${screen.name}@${width}`] = data
    })
  }
}

test.afterAll(() => {
  mkdirSync(dirname(OUT), { recursive: true })
  writeFileSync(OUT, JSON.stringify(results, null, 2))
})
