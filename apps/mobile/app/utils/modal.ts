/**
 * Make everything outside `element` inert: unfocusable, unclickable and hidden
 * from assistive technology. Returns a function that undoes exactly that.
 */
export function inertOutside(element: HTMLElement): () => void {
  const changed: HTMLElement[] = []
  let node: HTMLElement | null = element
  while (node && node !== document.body && node.parentElement) {
    for (const sibling of node.parentElement.children) {
      if (sibling !== node && sibling instanceof HTMLElement && !sibling.inert) {
        sibling.inert = true
        changed.push(sibling)
      }
    }
    node = node.parentElement
  }
  return () => {
    for (const restored of changed.splice(0)) restored.inert = false
  }
}

/** Keep Tab and Shift+Tab cycling inside `container`. */
export function trapTab(event: KeyboardEvent, container: HTMLElement | null | undefined) {
  if (event.key !== 'Tab' || !container) return
  const focusable = [
    ...container.querySelectorAll<HTMLElement>('button, [href], input, select, textarea'),
  ].filter((element) => !element.hasAttribute('disabled'))
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (!first || !last) return
  const active = document.activeElement
  const inside = active instanceof Node && container.contains(active)
  if (event.shiftKey && (!inside || active === first)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (!inside || active === last)) {
    event.preventDefault()
    first.focus()
  }
}
