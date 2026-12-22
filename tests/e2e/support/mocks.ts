import { expect, type Page, type Route } from '@playwright/test'
import type { CatalogItem, Match, Notice, Profile, Stats } from '../../../packages/types'
import { inventoryBody, inventoryItem, mockSteamImages } from './inventory'

export const aliceProfile: Profile = {
  id: 1,
  nickname: 'Alice Steam',
  avatar: '',
  steamId: '76561198000000001',
  faceitId: 'faceit-alice',
  csrf: 'csrf-alice',
  settings: { theme: 'dark', sound: true },
}

export const bobProfile: Profile = {
  id: 2,
  nickname: 'Bob Steam',
  avatar: '',
  steamId: '76561198000000002',
  faceitId: null,
  csrf: 'csrf-bob',
  settings: { sound: false },
}

export const sampleStats: Stats = {
  source: 'faceit',
  kd: '1.31',
  winRate: '61',
  hs: '52',
  elo: 1733,
  level: 7,
  matches: '128',
  streak: '4',
}

export const sampleMatches: Match[] = [
  { id: 'm-mirage-1', map: 'de_mirage', result: 'Victory', score: '13 : 7', date: 1735689600 },
  { id: 'm-dust2-2', map: 'de_dust2', result: 'Victory', score: '13 : 9', date: 1735693200 },
  { id: 'm-inferno-3', map: 'de_inferno', result: 'Defeat', score: '9 : 13', date: 1735696800 },
]

export const catalogItems: CatalogItem[] = [
  {
    id: 'ak47-redline',
    name: 'AK-47 | Redline',
    weapon: 'Rifle',
    rarity: 'Skin',
    exterior: 'Field-Tested',
    image: '/skins/ak47-redline.png',
    owned: false,
    price: null,
  },
  {
    id: 'awp-asiimov',
    name: 'AWP | Asiimov',
    weapon: 'Sniper',
    rarity: 'Skin',
    exterior: 'Field-Tested',
    image: '/skins/awp-asiimov.png',
    owned: false,
    price: null,
  },
  {
    id: 'm4a1s-printstream',
    name: 'M4A1-S | Printstream',
    weapon: 'Rifle',
    rarity: 'Skin',
    exterior: 'Minimal Wear',
    image: '/skins/m4a1s-printstream.png',
    owned: false,
    price: null,
  },
]

export function deferred<T = void>() {
  let resolve!: (value: T | PromiseLike<T>) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

export function jsonBody(status: number, body: unknown) {
  return {
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  }
}

export function fulfillJson(route: Route, status: number, body: unknown) {
  return route.fulfill(jsonBody(status, body))
}

/** Register default authenticated API data mocks. Specific overrides added
 * afterwards win because Playwright matches routes last-registered first. */
export async function mockAppData(page: Page, options: {
  favorites?: string[]
  stats?: Stats
  matches?: Match[]
  matchDetails?: Record<string, Partial<Match>>
  snapshots?: { elo: number; date: string }[]
  catalog?: CatalogItem[]
  notifications?: Notice[]
  settingsStatus?: number
  steamId?: string
} = {}) {
  const state = {
    favorites: [...(options.favorites ?? [])],
    stats: options.stats ?? sampleStats,
    matches: options.matches ?? sampleMatches,
    snapshots:
      options.snapshots ??
      ([
        { elo: 1690, date: '2026-12-01T00:00:00Z' },
        { elo: 1710, date: '2026-12-08T00:00:00Z' },
        { elo: 1733, date: '2026-12-15T00:00:00Z' },
      ] as { elo: number; date: string }[]),
    catalog: options.catalog ?? catalogItems,
    notifications: options.notifications ?? [],
  }

  await page.route(
    (url) => url.pathname === '/v1/favorites' || url.pathname.startsWith('/v1/favorites/'),
    async (route) => {
      const req = route.request()
      const path = new URL(req.url()).pathname
      if (path === '/v1/favorites' && req.method() === 'GET') {
        return fulfillJson(route, 200, state.favorites)
      }
      if (path.startsWith('/v1/favorites/')) {
        const id = decodeURIComponent(path.slice('/v1/favorites/'.length))
        if (req.method() === 'PUT' && !state.favorites.includes(id)) state.favorites.push(id)
        if (req.method() === 'DELETE') state.favorites = state.favorites.filter((f) => f !== id)
        return route.fulfill({ status: 204 })
      }
      return route.fallback()
    }
  )

  await page.route(
    (url) => url.pathname === '/v1/stats',
    (route) => fulfillJson(route, 200, state.stats)
  )
  await page.route(
    (url) => url.pathname === '/v1/snapshots',
    (route) => fulfillJson(route, 200, state.snapshots)
  )
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) => fulfillJson(route, 200, { items: state.matches })
  )
  await page.route(
    (url) => /^\/v1\/matches\/[^/]+$/.test(url.pathname),
    (route) => {
      const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop()!)
      const base = state.matches.find((m) => m.id === id) ?? options.matches?.find((m) => m.id === id)
      const match = base ?? sampleMatches.find((m) => m.id === id) ?? sampleMatches[0]!
      return fulfillJson(route, 200, {
        ...match,
        id: base ? match.id : id,
        players: [],
        eloChange: null,
        timeline: null,
        ...options.matchDetails?.[id],
      })
    }
  )
  await page.route(
    (url) => url.pathname === '/v1/catalog',
    (route) => fulfillJson(route, 200, { items: state.catalog })
  )
  await mockSteamImages(page)
  await page.route(
    (url) => url.pathname === '/v1/me/inventory',
    (route) =>
      fulfillJson(
        route,
        200,
        inventoryBody([inventoryItem(1)], { steamId: options.steamId ?? aliceProfile.steamId })
      )
  )
  await page.route(
    (url) => url.pathname === '/v1/notifications',
    (route) => fulfillJson(route, 200, state.notifications)
  )
  await page.route(
    (url) => url.pathname === '/v1/settings',
    (route) =>
      fulfillJson(route, options.settingsStatus ?? 200, { ok: true })
  )
  return state
}

export async function mockSessionUser(page: Page, user: Profile | null) {
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) => (user ? fulfillJson(route, 200, user) : fulfillJson(route, 401, { detail: 'Unauthorized' }))
  )
  // The store re-reads the Steam persona name on session restore; keep the
  // suite hermetic by answering with the same account fixture (a real
  // backend would return the account's Steam persona name here).
  await page.route(
    (url) => url.pathname === '/v1/me/profile/refresh',
    (route) =>
      user
        ? fulfillJson(route, 200, {
            ...user,
            profileAvailable: true,
            profileSyncedAt: new Date().toISOString(),
          })
        : fulfillJson(route, 401, { detail: 'Unauthorized' })
  )
}

export async function expectNoDemoText(page: Page) {
  await expect(page.getByText(/demo mode|explore demo|sample data|demo player/i)).toHaveCount(0)
}
