/**
 * Screenshot capture for the UI redesign Before/After comparison.
 *
 * Not part of CI: playwright.config.ts only scans tests/e2e. Run with
 *   SHOTS_DIR=artifacts/visual/after pnpm exec playwright test -c tests/visual/playwright.config.ts
 */
import { devices, test, type Page } from '@playwright/test'
import { deferred, fulfillJson, mockAppData, mockSessionUser } from '../e2e/support/mocks'
import * as fx from './fixtures'
import type { Profile } from '../../packages/types'

const OUT = process.env.SHOTS_DIR || 'artifacts/visual/current'

const VIEWPORTS = {
  320: { width: 320, height: 640 },
  360: { width: 360, height: 780 },
  390: { width: 390, height: 844 },
  430: { width: 430, height: 932 },
  844: { width: 844, height: 390 }, // phone landscape
  1280: { width: 1280, height: 800 },
} as const

type Width = keyof typeof VIEWPORTS

interface State {
  name: string
  path: string
  widths?: Width[]
  user?: Profile | null
  data?: Parameters<typeof mockAppData>[1]
  theme?: 'light'
  reducedMotion?: boolean
  /** Registers extra routes (registered last, so they win). Returns a release hook. */
  routes?: (page: Page) => Promise<void | (() => void)>
  /** Runs after navigation, before the screenshot. */
  after?: (page: Page) => Promise<void>
}

const ALL: Width[] = [320, 360, 390, 430, 1280]

const baseData = {
  stats: fx.stats,
  matches: fx.matches,
  snapshots: fx.snapshots,
  matchDetails: { '1-fx-mirage': { players: fx.detailPlayers, playerSide: 'faction1' } as never },
  faceitAccount: fx.faceitAccount,
}

const api = (path: string) => (url: URL) => url.pathname === path

function failWith(status: number, detail: string, ...paths: string[]) {
  return async (page: Page) => {
    for (const path of paths) await page.route(api(path), (r) => fulfillJson(r, status, { detail }))
  }
}

function hold(...paths: string[]) {
  return async (page: Page) => {
    const gate = deferred()
    for (const path of paths) {
      await page.route(api(path), async (r) => {
        await gate.promise
        await r.abort().catch(() => {})
      })
    }
    return () => gate.resolve()
  }
}

const STATES: State[] = [
  { name: 'welcome', path: '/welcome', user: null, widths: [...ALL, 844] },
  { name: 'welcome-error', path: '/welcome?auth_error=cancelled', user: null },
  { name: 'home', path: '/', widths: [...ALL, 844] },
  { name: 'home-loading', path: '/', routes: hold('/v1/stats', '/v1/matches') },
  {
    name: 'home-loading-reduced-motion',
    path: '/',
    reducedMotion: true,
    routes: hold('/v1/stats', '/v1/matches'),
  },
  {
    name: 'home-errors',
    path: '/',
    routes: failWith(
      503,
      'FACEIT temporarily unavailable; retry later',
      '/v1/stats',
      '/v1/matches'
    ),
  },
  {
    name: 'home-offline',
    path: '/',
    routes: async (page) => {
      for (const p of ['/v1/stats', '/v1/matches'])
        await page.route(api(p), (r) => r.abort('internetdisconnected'))
    },
  },
  {
    name: 'home-unlinked',
    path: '/',
    user: fx.unlinkedProfile,
    routes: failWith(409, 'Connect FACEIT in Profile', '/v1/stats', '/v1/matches'),
  },
  {
    name: 'home-long-name',
    path: '/',
    widths: [360, 390],
    user: fx.longNameProfile,
    data: { ...baseData, stats: fx.bigStats },
  },
  {
    name: 'home-empty',
    path: '/',
    data: { ...baseData, stats: fx.emptyStats, matches: [], snapshots: [] },
  },
  { name: 'home-light', path: '/', theme: 'light' },
  { name: 'stats', path: '/stats', widths: ALL },
  { name: 'stats-loading', path: '/stats', routes: hold('/v1/stats', '/v1/snapshots') },
  { name: 'stats-history-loading', path: '/stats', routes: hold('/v1/snapshots') },
  {
    name: 'stats-history-error',
    path: '/stats',
    routes: failWith(503, 'FACEIT temporarily unavailable; retry later', '/v1/snapshots'),
  },
  { name: 'stats-light', path: '/stats', theme: 'light' },
  {
    name: 'stats-empty',
    path: '/stats',
    data: { ...baseData, stats: fx.emptyStats, snapshots: [] },
  },
  {
    name: 'stats-history-empty',
    path: '/stats',
    data: { ...baseData, snapshots: [] },
  },
  {
    name: 'stats-error',
    path: '/stats',
    routes: failWith(502, 'FACEIT is unreachable', '/v1/stats'),
  },
  { name: 'matches', path: '/matches', widths: ALL },
  { name: 'matches-light', path: '/matches', theme: 'light' },
  { name: 'matches-loading', path: '/matches', routes: hold('/v1/matches') },
  { name: 'matches-empty', path: '/matches', data: { ...baseData, matches: [] } },
  {
    name: 'matches-filtered-empty',
    path: '/matches',
    after: async (page) => {
      await page.getByLabel('Search matches').fill('no such map')
    },
  },
  {
    name: 'matches-more-error',
    path: '/matches',
    data: { ...baseData, matches: fx.fullPage },
    routes: async (page) => {
      await page.route(api('/v1/matches'), (r) =>
        new URL(r.request().url()).searchParams.get('offset') === '20'
          ? fulfillJson(r, 503, { detail: 'FACEIT temporarily unavailable; retry later' })
          : fulfillJson(r, 200, { items: fx.fullPage })
      )
    },
    after: async (page) => {
      await page.getByRole('button', { name: /load more/i }).click()
      await page.getByRole('alert').waitFor()
    },
  },
  { name: 'match-detail', path: '/matches/1-fx-mirage', widths: ALL },
  { name: 'match-detail-light', path: '/matches/1-fx-mirage', theme: 'light' },
  { name: 'match-detail-no-stats', path: '/matches/1-fx-inferno' },
  { name: 'profile', path: '/profile', widths: ALL },
  { name: 'profile-unlinked', path: '/profile', user: fx.unlinkedProfile },
  { name: 'profile-light', path: '/profile', theme: 'light' },
  {
    name: 'profile-unlink-confirm',
    path: '/profile',
    after: async (page) => {
      await page.getByRole('button', { name: 'Unlink', exact: true }).click()
    },
  },
  {
    name: 'session-error',
    path: '/',
    user: null,
    routes: failWith(500, 'Internal Server Error', '/v1/me'),
  },
  {
    name: 'session-expired',
    path: '/',
    after: async (page) => {
      await page.route(api('/v1/stats'), (r) => fulfillJson(r, 401, { detail: 'Unauthorized' }))
      await page.getByRole('navigation').getByRole('link', { name: 'Stats' }).click()
      await page.getByText('Your session expired. Please sign in again.').waitFor()
    },
  },
  { name: 'inventory', path: '/inventory' },
  { name: 'notifications', path: '/notifications' },
  { name: 'companion', path: '/companion' },
]

async function settle(page: Page) {
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.evaluate(async () => {
    await document.fonts.ready
    await Promise.all(
      Array.from(document.images)
        .filter((img) => !img.complete)
        .map((img) => new Promise((done) => img.addEventListener('load', done, { once: true })))
    )
  })
  await page.waitForTimeout(250)
}

function capture(state: State, width: Width) {
  test(`${state.name} @ ${width}`, async ({ page }) => {
    await page.setViewportSize(VIEWPORTS[width])
    if (state.reducedMotion) await page.emulateMedia({ reducedMotion: 'reduce' })
    if (state.theme)
      await page.addInitScript((t) => localStorage.setItem('cs2-theme', t), state.theme)
    await mockSessionUser(page, state.user === undefined ? fx.profile : state.user)
    await mockAppData(page, state.data ?? baseData)
    const release = await state.routes?.(page)
    await page.goto(state.path)
    if (release) await page.waitForTimeout(900)
    else await settle(page)
    await state.after?.(page)
    if (state.after) await settle(page)
    const base = `${OUT}/${width}-${state.name}`
    // "fold" = what the user sees first. "full" = whole document with the fixed
    // bottom navigation at the end (Playwright's fullPage would paint it mid-page).
    await page.screenshot({ path: `${base}.fold.png`, animations: 'disabled' })
    const height = await page.evaluate(() => document.documentElement.scrollHeight)
    if (height > VIEWPORTS[width].height) {
      await page.setViewportSize({ width, height })
      await page.waitForTimeout(150)
    }
    await page.screenshot({ path: `${base}.png`, fullPage: true, animations: 'disabled' })
    release?.()
  })
}

const each = (width: Width) => STATES.filter((s) => (s.widths ?? [390]).includes(width))

test.describe('mobile', () => {
  for (const width of [320, 360, 390, 430, 844] as const)
    each(width).forEach((s) => capture(s, width))
})

test.describe('desktop', () => {
  test.use({ isMobile: false, hasTouch: false, userAgent: devices['Desktop Chrome'].userAgent })
  each(1280).forEach((s) => capture(s, 1280))
})
