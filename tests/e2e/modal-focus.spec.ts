import { test, expect, type Page } from '@playwright/test'
import { mockAppData, mockSessionUser, aliceProfile } from './support/mocks'

async function openModal(page: Page) {
  await page.goto('/inventory')
  const trigger = page.getByRole('button', { name: 'View skin render' })
  await expect(trigger).toBeVisible()
  await trigger.click()
  await expect(page.locator('.modal')).toBeVisible()
  return trigger
}

test.describe('inventory render modal focus management', () => {
  test('focus starts on the close button and Tab cycles inside the modal', async ({ page }) => {
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    await openModal(page)

    const close = page.getByRole('button', { name: 'Close preview' })
    const done = page.getByRole('button', { name: 'Done' })
    await expect(close).toBeFocused()

    await page.keyboard.press('Tab')
    await expect(done).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(close).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(done).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await expect(close).toBeFocused()

    // Containment burst: focus never lands outside the open modal.
    for (let i = 0; i < 12; i += 1) {
      await page.keyboard.press(i % 3 === 2 ? 'Shift+Tab' : 'Tab')
      const inside = await page.evaluate(() =>
        !!document.querySelector('.modal')?.contains(document.activeElement)
      )
      expect(inside).toBe(true)
    }
    await expect(page.locator('.modal')).toBeVisible()
  })

  test('hidden, inert, disabled and unfocusable candidates are skipped', async ({ page }) => {
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    await openModal(page)

    await page.locator('.modal').evaluate((modal) => {
      const make = (attrs: Record<string, string>, text: string) => {
        const el = document.createElement('button')
        for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value)
        el.textContent = text
        modal.appendChild(el)
      }
      make({ hidden: '' }, 'HiddenBtn')
      make({ disabled: '' }, 'DisabledBtn')
      make({ tabindex: '-1' }, 'NoTabBtn')
      const inertWrap = document.createElement('div')
      inertWrap.setAttribute('inert', '')
      const inertBtn = document.createElement('button')
      inertBtn.textContent = 'InertBtn'
      inertWrap.appendChild(inertBtn)
      modal.appendChild(inertWrap)
      const ariaWrap = document.createElement('div')
      ariaWrap.setAttribute('aria-hidden', 'true')
      const ariaBtn = document.createElement('button')
      ariaBtn.textContent = 'AriaHiddenBtn'
      ariaWrap.appendChild(ariaBtn)
      modal.appendChild(ariaWrap)
      const goneWrap = document.createElement('div')
      goneWrap.style.display = 'none'
      const goneBtn = document.createElement('button')
      goneBtn.textContent = 'DisplayNoneBtn'
      goneWrap.appendChild(goneBtn)
      modal.appendChild(goneWrap)
    })

    const close = page.getByRole('button', { name: 'Close preview' })
    await expect(close).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('button', { name: 'Done' })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(close).toBeFocused()
  })

  test('Escape closes, restores trigger focus and cleans up body scroll', async ({ page }) => {
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    const trigger = await openModal(page)

    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('hidden')
    await page.keyboard.press('Escape')
    await expect(page.locator('.modal')).toHaveCount(0)
    await expect(trigger).toBeFocused()
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')

    // Closing via the Done button restores focus the same way.
    await trigger.click()
    await expect(page.locator('.modal')).toBeVisible()
    await page.getByRole('button', { name: 'Done' }).click()
    await expect(page.locator('.modal')).toHaveCount(0)
    await expect(trigger).toBeFocused()
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')
  })

  test('rapid open/close sequences never leak focus or the scroll lock', async ({ page }) => {
    const errors: string[] = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(error.message))
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    await page.goto('/inventory')
    const trigger = page.getByRole('button', { name: 'View skin render' })
    await expect(trigger).toBeVisible()

    for (let i = 0; i < 3; i += 1) {
      await trigger.click()
      await expect(page.locator('.modal')).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(page.locator('.modal')).toHaveCount(0)
    }

    // Escape racing the pending initial focus must not corrupt the next open.
    await trigger.click()
    await page.keyboard.press('Escape')
    await expect(page.locator('.modal')).toHaveCount(0)
    await trigger.click()
    await expect(page.getByRole('button', { name: 'Close preview' })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(trigger).toBeFocused()
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')
    expect(errors).toEqual([])
  })

  test('focus moves outside the open modal is pulled back inside', async ({ page }) => {
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    await openModal(page)

    await page.evaluate(() => {
      const outside = document.querySelector<HTMLElement>('.app-header .icon-button')
      outside?.focus()
    })
    await expect(page.getByRole('button', { name: 'Close preview' })).toBeFocused()
  })

  test('unmounting the page with the modal open cleans up the scroll lock', async ({ page }) => {
    await mockSessionUser(page, aliceProfile)
    await mockAppData(page)
    await openModal(page)
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('hidden')

    // Programmatic link click bypasses the backdrop and forces a real SPA
    // route change with the modal still open: onUnmounted must clean up.
    await page.evaluate(() => {
      const link = [...document.querySelectorAll('.bottom-nav a')].find(
        (a) => a.getAttribute('href') === '/profile'
      )
      ;(link as HTMLElement | undefined)?.click()
    })
    await expect(page.getByRole('heading', { name: 'Your profile' })).toBeVisible()
    await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe('')
  })
})
