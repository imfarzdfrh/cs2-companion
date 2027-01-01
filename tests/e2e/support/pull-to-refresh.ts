import { expect, type Page } from '@playwright/test'

export interface PullOptions {
  /** Total vertical travel in CSS pixels (the threshold is 84). */
  distance?: number
  /** Drag sideways instead of down (a carousel-style gesture). */
  horizontal?: boolean
  /** Explicit touch start point; defaults to the middle of the page top. */
  start?: { x: number; y: number }
  /** Keep the current scroll position instead of returning to the top. */
  keepScroll?: boolean
}

/**
 * Performs a real touch drag through CDP (Playwright's touchscreen API only
 * taps). Starts near the top of the first `.ptr-root`, i.e. in the first
 * viewport of content below the sticky app header, and releases after the
 * requested travel so threshold behaviour is exercised end to end.
 */
export async function pullDown(page: Page, options: PullOptions = {}): Promise<void> {
  const distance = options.distance ?? 160
  if (!options.keepScroll) await page.evaluate(() => window.scrollTo(0, 0))
  let startX: number
  let startY: number
  if (options.start) {
    startX = options.start.x
    startY = options.start.y
  } else {
    const root = page.locator('.ptr-root').first()
    await expect(root).toBeVisible()
    // Right after a navigation the leaving page's root can still be the
    // first match while it collapses (width 0); poll until the settled
    // page's root has a real box instead of sampling that one frame.
    let box = { x: 0, y: 0, width: 0, height: 0 }
    await expect
      .poll(async () => {
        box = await root.evaluate((element) => {
          const rect = element.getBoundingClientRect()
          return { x: rect.x, y: rect.y, width: rect.width, height: rect.height }
        })
        return box.width
      })
      .toBeGreaterThan(0)
    startX = box.x + box.width / 2
    // When the page is scrolled, the root's box starts above the viewport:
    // begin at a visible point of the scrolled content instead.
    startY = box.y < 0 ? 180 : box.y + 40
  }
  const dx = options.horizontal ? distance : 0
  const dy = options.horizontal ? 24 : distance
  const client = await page.context().newCDPSession(page)
  try {
    const steps = 12
    await client.send('Input.dispatchTouchEvent', {
      type: 'touchStart',
      touchPoints: [{ x: startX, y: startY, id: 1 }],
    })
    for (let step = 1; step <= steps; step++) {
      await client.send('Input.dispatchTouchEvent', {
        type: 'touchMove',
        touchPoints: [
          {
            x: startX + (dx * step) / steps,
            y: startY + (dy * step) / steps,
            id: 1,
          },
        ],
      })
    }
    await client.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  } finally {
    await client.detach().catch(() => undefined)
  }
}

/** The visible pull-to-refresh status pill (Refreshing…/Updated/…). */
export const ptrIndicator = (page: Page) => page.locator('.ptr-indicator')

/**
 * The circular progress ring's svg. Scoped to its dedicated class so it can
 * never be confused with the Lucide state icon (a sibling svg) — a bare
 * `svg` descendant selector matches both and trips strict-mode checks.
 */
export const ptrRingSvg = (page: Page) => page.locator('.ptr-ring__svg')

/** The Lucide state icon (arrow/check/cross) centred inside the ring. */
export const ptrIcon = (page: Page) => page.locator('.ptr-ring .ptr-icon')

/** The focus-revealed keyboard/assistive-technology refresh control. */
export const ptrAccessibleRefresh = (page: Page) =>
  page.getByRole('button', { name: 'Refresh', exact: true })

/** Counts requests whose URL pathname matches, from registration onwards. */
export function trackRequests(page: Page, pathname: string): string[] {
  const hits: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname === pathname) hits.push(`${request.method()} ${url.pathname}${url.search}`)
  })
  return hits
}
