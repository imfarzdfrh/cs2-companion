/**
 * Layout measurements shared by the accessibility specs (which fail on them)
 * and the visual metrics harness (which also records them).
 */
import type { Page } from '@playwright/test'

export interface LayoutReport {
  /** The page scrolls sideways. */
  horizontalOverflow: boolean
  /** Text cut off by the viewport or by an ancestor that hides overflow. */
  clippedText: string[]
  /** Controls smaller than 44×44 CSS px. */
  smallTargets: string[]
  /** Text rendered below 12px. */
  tinyText: string[]
}

export function layoutReport(page: Page): Promise<LayoutReport> {
  return page.evaluate(() => {
    const visible = (el: Element) => {
      const style = getComputedStyle(el)
      const box = el.getBoundingClientRect()
      return (
        style.visibility !== 'hidden' && style.display !== 'none' && box.width > 1 && box.height > 1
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
    const controls = Array.from(
      document.querySelectorAll(
        'a[href], button, select, input:not([type=checkbox]), label:has(input[type=checkbox]), summary'
      )
    ).filter((el) => visible(el) && !el.closest('[inert]'))
    const textElements = Array.from(document.querySelectorAll('body *')).filter(
      (el) =>
        visible(el) &&
        !el.closest('.sr-only, [inert], option') &&
        Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent!.trim())
    )
    const clipped = textElements.filter((el) => {
      // Deliberate one-line truncation is not an accident.
      if (getComputedStyle(el).textOverflow === 'ellipsis') return false
      const range = document.createRange()
      const rects = Array.from(el.childNodes)
        .filter((n) => n.nodeType === 3 && n.textContent!.trim())
        .flatMap((node) => {
          range.selectNodeContents(node)
          return Array.from(range.getClientRects())
        })
      let left = 0
      let right = document.documentElement.clientWidth
      for (let box: Element | null = el; box && box !== document.body; box = box.parentElement) {
        if (getComputedStyle(box).overflowX !== 'visible') {
          const bounds = box.getBoundingClientRect()
          left = Math.max(left, bounds.left)
          right = Math.min(right, bounds.right)
        }
      }
      return rects.some((rect) => rect.left < left - 1 || rect.right > right + 1)
    })
    return {
      horizontalOverflow:
        document.documentElement.scrollWidth > document.documentElement.clientWidth,
      clippedText: clipped.map(label),
      smallTargets: controls
        .map((el) => ({ el, box: el.getBoundingClientRect() }))
        .filter(({ box }) => box.width < 43.5 || box.height < 43.5)
        .map(({ el, box }) => `${label(el)} (${Math.round(box.width)}x${Math.round(box.height)})`),
      tinyText: textElements
        .filter((el) => parseFloat(getComputedStyle(el).fontSize) < 12)
        .map(label),
    }
  })
}

/**
 * Multiply every rendered font size, as Android's WebView text zoom does for
 * the system font-size setting: text grows, the layout width does not.
 */
export async function scaleText(page: Page, factor: number) {
  await page.evaluate((factor) => {
    const elements = [...document.querySelectorAll<HTMLElement>('body, body *')]
    const sizes = elements.map((el) => parseFloat(getComputedStyle(el).fontSize))
    elements.forEach((el, index) =>
      el.style?.setProperty('font-size', sizes[index]! * factor + 'px', 'important')
    )
  }, factor)
}
