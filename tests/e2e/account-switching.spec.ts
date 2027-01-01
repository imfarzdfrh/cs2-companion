import { test, expect, type Page } from '@playwright/test'
import type { InventoryItem, Profile } from '../../packages/types'
import { fulfillJson } from './support/mocks'
import { inventoryBody, inventoryItem } from './support/inventory'

/**
 * Phase 02 multi-account isolation with two mocked verified Steam identities.
 *
 * Every account-dependent surface (identity, inventory, stats, matches,
 * notifications) serves different data per identity from a shared mutable
 * `current` fixture. The switch endpoint flips it like the real backend
 * rotates the session, so any leak of the previous account's data into the
 * next account's screens fails these tests.
 */

const ALICE: Profile = {
  id: 1,
  nickname: 'Alice Prime',
  avatar: '',
  steamId: '76561198000000001',
  faceitId: 'faceit-alice',
  csrf: 'csrf-alice',
  settings: { theme: 'dark' },
  profileAvailable: true,
  profileSyncedAt: new Date().toISOString(),
}
const BOB: Profile = {
  ...ALICE,
  id: 2,
  nickname: 'Bob Second',
  steamId: '76561198000000002',
  faceitId: null,
  csrf: 'csrf-bob',
}

const ALICE_ITEM = inventoryItem(101, {
  name: 'AK-47 | Alice Redline',
  marketHashName: 'AK-47 | Alice Redline (Field-Tested)',
})
const BOB_ITEM = inventoryItem(202, {
  name: 'AWP | Bob Asiimov',
  marketHashName: 'AWP | Bob Asiimov (Battle-Scarred)',
  weaponType: 'AWP',
  itemType: 'Covert Sniper Rifle',
  classId: '2002',
})

function itemsFor(profile: Profile): InventoryItem[] {
  return profile.steamId === BOB.steamId ? [BOB_ITEM] : [ALICE_ITEM]
}

interface SwitchState {
  current: Profile
  accounts: Profile[]
  expired: boolean
  removed: string[]
  switches: string[]
}

async function routeAccounts(page: Page, state: SwitchState) {
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) =>
      state.expired
        ? fulfillJson(route, 401, { detail: 'Sign in with Steam' })
        : fulfillJson(route, 200, state.current)
  )
  await page.route(
    (url) => url.pathname === '/v1/me/profile/refresh',
    (route) => fulfillJson(route, 200, state.current)
  )
  await page.route(
    (url) => url.pathname === '/v1/favorites',
    (route) => fulfillJson(route, 200, [])
  )
  await page.route(
    (url) => url.pathname === '/v1/accounts/steam',
    (route) =>
      fulfillJson(route, 200, {
        accounts: state.accounts.map((row) => ({
          steamId: row.steamId,
          nickname: row.nickname,
          avatar: row.avatar,
        })),
        maxAccounts: 5,
      })
  )
  await page.route(
    (url) => url.pathname === '/v1/accounts/steam/add',
    (route) => {
      expect(route.request().headers()['x-csrf-token']).toBe(state.current.csrf)
      return fulfillJson(route, 200, {
        url: 'https://steamcommunity.com/openid/login?mock=add',
      })
    }
  )
  await page.route(
    (url) => /^\/v1\/accounts\/steam\/[^/]+\/switch$/.test(url.pathname),
    (route) => {
      expect(route.request().headers()['x-csrf-token']).toBe(state.current.csrf)
      const id = decodeURIComponent(
        new URL(route.request().url()).pathname.split('/')[4]!
      )
      const target = state.accounts.find((row) => row.steamId === id)
      if (!target) return fulfillJson(route, 404, { detail: 'Account unavailable' })
      state.current = target
      state.switches.push(id)
      return fulfillJson(route, 200, { ok: true })
    }
  )
  await page.route(
    (url) =>
      /^\/v1\/accounts\/steam\/[^/]+$/.test(url.pathname) &&
      url.pathname !== '/v1/accounts/steam/add',
    (route) => {
      expect(route.request().headers()['x-csrf-token']).toBe(state.current.csrf)
      const id = decodeURIComponent(
        new URL(route.request().url()).pathname.split('/')[4]!
      )
      state.removed.push(id)
      state.accounts = state.accounts.filter((row) => row.steamId !== id)
      return fulfillJson(route, 200, {
        ok: true,
        loggedOut: false,
        activeSteamId: state.current.steamId,
      })
    }
  )
  await page.route(
    (url) => url.pathname === '/v1/me/inventory',
    (route) =>
      fulfillJson(
        route,
        200,
        inventoryBody(itemsFor(state.current), { steamId: state.current.steamId })
      )
  )
  await page.route(
    (url) => url.pathname === '/v1/stats',
    (route) =>
      fulfillJson(
        route,
        200,
        state.current.steamId === BOB.steamId
          ? { source: 'faceit', kd: '0.87', winRate: '41', hs: '33', elo: 987, level: 4 }
          : { source: 'faceit', kd: '1.31', winRate: '61', hs: '52', elo: 1733, level: 7 }
      )
  )
  await page.route(
    (url) => url.pathname === '/v1/snapshots',
    (route) => fulfillJson(route, 200, [])
  )
  await page.route(
    (url) => url.pathname === '/v1/matches',
    (route) =>
      fulfillJson(route, 200, {
        items:
          state.current.steamId === BOB.steamId
            ? [
                {
                  id: 'bob-nuke',
                  map: 'de_nuke',
                  result: 'Defeat',
                  score: '9 : 13',
                  date: 1735689600,
                },
              ]
            : [
                {
                  id: 'alice-mirage',
                  map: 'de_mirage',
                  result: 'Victory',
                  score: '13 : 7',
                  date: 1735689600,
                },
              ],
      })
  )
  await page.route(
    (url) => url.pathname === '/v1/notifications',
    (route) =>
      fulfillJson(route, 200, [
        {
          id: state.current.steamId === BOB.steamId ? 'bob-note' : 'alice-note',
          title:
            state.current.steamId === BOB.steamId
              ? 'Bob only notice'
              : 'Alice only notice',
          message: 'mocked',
          read: false,
          createdAt: '2026-12-01T00:00:00Z',
          type: 'match',
          matchId: null,
        },
      ])
  )
  await page.route(
    (url) => url.pathname === '/v1/accounts/faceit',
    (route) => fulfillJson(route, 404, { detail: 'Not linked' })
  )
  await page.route('https://steamcommunity.com/**', (route) =>
    route.fulfill({ body: 'Steam mock' })
  )
}

async function switchTo(
  page: Page,
  state: SwitchState,
  name: string,
  steamId: string
) {
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText(state.current.nickname)
  await page.getByRole('button', { name: 'Switch account' }).click()
  await page.getByRole('button', { name: new RegExp(`${name}.*Switch`) }).click()
  await expect(page.locator('.profile-card h2')).toHaveText(name)
  await expect(page.locator('.profile-card')).toContainText(steamId)
  expect(state.switches).toContain(steamId)
}

test('A → B → A switching never leaks identity, inventory, stats, matches or notifications', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Alice Prime')

  // Alice's world first.
  await page.goto('/inventory')
  await expect(page.getByText('AK-47 | Alice Redline')).toBeVisible()
  await expect(page.getByText('AWP | Bob Asiimov')).toHaveCount(0)
  await page.goto('/notifications')
  await expect(page.getByText('Alice only notice')).toBeVisible()
  await expect(page.getByText('Bob only notice')).toHaveCount(0)

  // Switch to Bob: every surface must now be Bob's and only Bob's.
  await switchTo(page, state, 'Bob Second', BOB.steamId)
  await expect(page.locator('.identity')).not.toContainText('Alice Prime')
  await page.goto('/inventory')
  await expect(page.getByText('AWP | Bob Asiimov')).toBeVisible()
  await expect(page.getByText('AK-47 | Alice Redline')).toHaveCount(0)
  await page.goto('/stats')
  await expect(page.locator('.lifetime-grid')).toContainText('0.87')
  await expect(page.locator('.lifetime-grid')).not.toContainText('1.31')
  await page.goto('/matches')
  await expect(page.getByText(/de_nuke|Nuke/i).first()).toBeVisible()
  await expect(page.getByText(/de_mirage|Mirage/i)).toHaveCount(0)
  await page.goto('/notifications')
  await expect(page.getByText('Bob only notice')).toBeVisible()
  await expect(page.getByText('Alice only notice')).toHaveCount(0)

  // And back to Alice, still with no cross-account residue.
  await switchTo(page, state, 'Alice Prime', ALICE.steamId)
  await page.goto('/inventory')
  await expect(page.getByText('AK-47 | Alice Redline')).toBeVisible()
  await expect(page.getByText('AWP | Bob Asiimov')).toHaveCount(0)
  await page.goto('/stats')
  await expect(page.locator('.lifetime-grid')).toContainText('1.31')
  await expect(page.locator('.lifetime-grid')).not.toContainText('0.87')
  await page.goto('/notifications')
  await expect(page.getByText('Alice only notice')).toBeVisible()
  await expect(page.getByText('Bob only notice')).toHaveCount(0)
})

test('removing an inactive account needs confirmation, keeps 44px targets and fits 320px', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 740 })
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await page.goto('/profile')
  const trigger = page.getByRole('button', { name: 'Switch account' })
  await trigger.click()
  await expect(page.getByText('2 of 5 accounts saved')).toBeVisible()

  const remove = page.getByRole('button', { name: 'Remove Bob Second' })
  await expect(remove).toBeVisible()
  const removeBox = await remove.boundingBox()
  expect(removeBox?.width).toBeGreaterThanOrEqual(44)
  expect(removeBox?.height).toBeGreaterThanOrEqual(44)
  const triggerBox = await trigger.boundingBox()
  expect(triggerBox?.height).toBeGreaterThanOrEqual(44)
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
  ).toBe(true)

  // First tap only asks; Cancel backs out without any request.
  await remove.click()
  await expect(page.getByText(/Remove Bob Second from this session/)).toBeVisible()
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(page.getByText(/from this session\? You can add it again/)).toHaveCount(0)
  expect(state.removed).toEqual([])

  // Confirming removes Bob; the reloaded list shows only Alice (Active).
  await remove.click()
  await page.getByRole('button', { name: 'Remove account' }).click()
  await expect(page.locator('.profile-card h2')).toHaveText('Alice Prime')
  await page.getByRole('button', { name: 'Switch account' }).click()
  await expect(page.getByRole('button', { name: /Bob Second/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Alice Prime.*Active/ })).toBeDisabled()
  expect(state.removed).toEqual([BOB.steamId])
})

test('switcher is keyboard operable and Escape collapses it with focus restored', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await page.goto('/profile')
  const trigger = page.getByRole('button', { name: 'Switch account' })
  await trigger.focus()
  await page.keyboard.press('Enter')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByRole('button', { name: /Bob Second.*Switch/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByRole('button', { name: /Bob Second.*Switch/ })).toBeHidden()
  await expect(trigger).toBeFocused()
})

test('another tab reloads into the switched account from the storage signal', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  const other = await page.context().newPage()
  await routeAccounts(other, state)
  await page.goto('/profile')
  await other.goto('/profile')
  await expect(other.locator('.profile-card h2')).toHaveText('Alice Prime')

  await page.getByRole('button', { name: 'Switch account' }).click()
  await page.getByRole('button', { name: /Bob Second.*Switch/ }).click()
  await expect(page.locator('.profile-card h2')).toHaveText('Bob Second')
  // The untouched tab follows without any manual reload or click.
  await expect(other.locator('.profile-card h2')).toHaveText('Bob Second')
  await expect(other.locator('.identity')).not.toContainText('Alice Prime')
})

test('an expired session after switching clears the new identity to Welcome', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await switchTo(page, state, 'Bob Second', BOB.steamId)
  state.expired = true
  await page.goto('/inventory')
  await expect(page).toHaveURL(/\/welcome/)
  await expect(page.getByText('Bob Second')).toHaveCount(0)
  await expect(page.getByText('AWP | Bob Asiimov')).toHaveCount(0)
})

test('returning with account=limit explains the bound and opens the saved list', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await page.goto('/profile?account=limit')
  await expect(page.getByText(/maximum number of accounts/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Switch account' })).toHaveAttribute(
    'aria-expanded',
    'true'
  )
  await expect(page.getByRole('button', { name: /Bob Second.*Switch/ })).toBeVisible()
  await expect(page.getByText('2 of 5 accounts saved')).toBeVisible()
  // The outcome query is cleaned from the URL after handling.
  await expect(page).toHaveURL(/\/profile$/)
})

test('a logout answered 409 (session consumed by another tab) clears deterministically', async ({
  page,
}) => {
  const state: SwitchState = {
    current: ALICE,
    accounts: [ALICE, BOB],
    expired: false,
    removed: [],
    switches: [],
  }
  await routeAccounts(page, state)
  await page.route('**/v1/auth/logout', (route) =>
    fulfillJson(route, 409, { detail: 'Session changed' })
  )
  await page.goto('/profile')
  await expect(page.locator('.profile-card h2')).toHaveText('Alice Prime')
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/welcome/)
  await expect(page.locator('.profile-card h2')).toHaveCount(0)
  await expect(page.getByText('Alice Prime')).toHaveCount(0)
  // 409 is a known outcome — never the "unconfirmed" uncertainty notice.
  await expect(page.getByText(/Sign-out status unconfirmed/)).toHaveCount(0)
  await expect(page.getByText(/Session changed in another tab/)).toBeVisible()
})
