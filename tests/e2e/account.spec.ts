/** Linked-account actions on Profile: one request at a time, honest messages. */
import { expect, test, type Page, type Route } from '@playwright/test'
import { aliceProfile, deferred, fulfillJson, mockAppData, mockSessionUser } from './support/mocks'
import type { Profile } from '../../packages/types'

const unlinked: Profile = { ...aliceProfile, faceitId: null }

/**
 * A server for `/v1/me` and `/v1/accounts/faceit`: DELETE waits for `gate`,
 * then either succeeds (and `/v1/me` reports unlinked) or fails.
 */
async function profilePage(page: Page, options: { deleteStatus?: number } = {}) {
  const gate = deferred()
  const calls = { get: 0, delete: 0, stats: 0 }
  let linked = true
  let meStatus = 200
  await mockSessionUser(page, aliceProfile)
  await mockAppData(page)
  await page.route(
    (url) => url.pathname === '/v1/me',
    (route) =>
      meStatus === 200
        ? fulfillJson(route, 200, linked ? aliceProfile : unlinked)
        : fulfillJson(route, meStatus, { detail: 'Server error' })
  )
  await page.route(
    (url) => url.pathname === '/v1/accounts/faceit',
    async (route: Route) => {
      if (route.request().method() === 'GET') {
        calls.get += 1
        return fulfillJson(route, 200, {
          faceitId: aliceProfile.faceitId,
          nickname: 'alice_faceit',
        })
      }
      calls.delete += 1
      await gate.promise
      const status = options.deleteStatus ?? 200
      if (status === 200) linked = false
      return fulfillJson(route, status, status === 200 ? { ok: true } : { detail: 'Unavailable' })
    }
  )
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/v1/stats') calls.stats += 1
  })
  await page.goto('/profile')
  await expect(page.getByText('alice_faceit')).toBeVisible()
  return {
    calls,
    gate,
    failProfileRefresh: () => {
      meStatus = 500
    },
  }
}

const confirm = (page: Page) => page.getByRole('group', { name: 'Confirm unlinking FACEIT' })
const ask = (page: Page) => page.getByRole('button', { name: 'Unlink', exact: true })

test('the nickname comes from the account lookup, not from /v1/stats', async ({ page }) => {
  const { calls } = await profilePage(page)
  await page.waitForLoadState('networkidle')
  expect(calls).toEqual({ get: 1, delete: 0, stats: 0 })
})

test('an unlink in flight cannot be repeated or cancelled', async ({ page }) => {
  const { calls, gate } = await profilePage(page)
  await ask(page).click()
  const pressed = confirm(page).locator('.button.danger')
  await pressed.click()

  await expect(pressed).toHaveText('Unlinking…')
  await expect(pressed).toHaveAttribute('aria-disabled', 'true')
  await expect(pressed).toBeFocused()
  await expect(confirm(page).getByRole('button', { name: 'Cancel' })).toBeDisabled()
  // Extra presses and Escape change nothing.
  await pressed.press('Enter')
  await pressed.click({ force: true })
  await page.keyboard.press('Escape')
  await expect(confirm(page)).toBeVisible()
  expect(calls.delete).toBe(1)

  gate.resolve()
  await expect(page.getByRole('status').filter({ hasText: 'FACEIT unlinked' })).toBeVisible()
  await expect(confirm(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Connect', exact: true })).toBeFocused()
  expect(calls.delete).toBe(1)
})

test('leaving Profile during an unlink cannot start a second one', async ({ page }) => {
  const { calls, gate } = await profilePage(page)
  await ask(page).click()
  await confirm(page).getByRole('button', { name: 'Unlink FACEIT' }).click()

  const nav = page.getByRole('navigation', { name: 'Main navigation' })
  await nav.getByRole('link', { name: 'Home' }).click()
  await nav.getByRole('link', { name: 'Profile' }).click()
  await expect(page.locator('.row-action')).toHaveText('Unlinking…')
  await expect(page.locator('.row-action')).toBeDisabled()
  expect(calls.delete).toBe(1)

  gate.resolve()
  await expect(page.getByRole('button', { name: 'Connect', exact: true })).toBeEnabled()
  expect(calls.delete).toBe(1)
})

test('a confirmed unlink shows even when the profile refresh fails', async ({ page }) => {
  const server = await profilePage(page)
  server.failProfileRefresh()
  server.gate.resolve()
  await ask(page).click()
  await confirm(page).getByRole('button', { name: 'Unlink FACEIT' }).click()
  await expect(page.getByRole('button', { name: 'Connect', exact: true })).toBeVisible()
  await expect(page.getByText('alice_faceit')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'FACEIT unlinked' })).toBeVisible()
})

test('a failed unlink keeps the account and can be retried', async ({ page }) => {
  const { calls, gate } = await profilePage(page, { deleteStatus: 503 })
  gate.resolve()
  await ask(page).click()
  const retry = confirm(page).getByRole('button', { name: 'Unlink FACEIT' })
  await retry.click()
  await expect(page.getByRole('status').filter({ hasText: 'Unavailable' })).toBeVisible()
  await expect(retry).toBeFocused()
  await expect(page.getByText('alice_faceit')).toBeVisible()
  await retry.click()
  await expect.poll(() => calls.delete).toBe(2)
})

const expired = (page: Page) =>
  page.getByRole('status').filter({ hasText: 'Your session expired. Please sign in again.' })

for (const action of [
  { name: 'unlinking', path: '/v1/accounts/faceit', user: aliceProfile },
  { name: 'connecting', path: '/v1/accounts/faceit', user: unlinked },
  { name: 'saving preferences', path: '/v1/settings', user: aliceProfile },
]) {
  test(`an expired session while ${action.name} keeps its own message`, async ({ page }) => {
    await mockSessionUser(page, action.user)
    await mockAppData(page)
    await page.route(
      (url) => url.pathname === action.path,
      (route) =>
        route.request().method() === 'GET'
          ? route.fallback()
          : fulfillJson(route, 401, { detail: 'Sign in with Steam' })
    )
    await page.goto('/profile')
    if (action.name === 'unlinking') {
      await ask(page).click()
      await confirm(page).getByRole('button', { name: 'Unlink FACEIT' }).click()
    } else {
      const name = action.name === 'connecting' ? 'Connect' : 'Save preferences'
      await page.getByRole('button', { name, exact: true }).click()
    }
    await expect(page).toHaveURL(/\/welcome$/)
    await expect(expired(page)).toBeVisible()
    // The action's own error handling has run by now; the message stands.
    await page.waitForLoadState('networkidle')
    await expect(expired(page)).toBeVisible()
  })
}
