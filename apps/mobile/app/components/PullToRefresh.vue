<script setup lang="ts">
import { ArrowDown, Check, RefreshCw, X } from 'lucide-vue-next'
import { PullToRefreshGesture, dampedPullDistance, pullProgress } from '../utils/pull-to-refresh'

type Phase = 'idle' | 'pulling' | 'refreshing' | 'success' | 'failure'

const props = withDefaults(
  defineProps<{
    /**
     * The screen's real refresh operation. Resolve with `false` (or reject)
     * to report failure; anything else is a completed refresh.
     */
    refresh: () => Promise<boolean | undefined>
    /**
     * Blocks new gestures (e.g. while the first load is still running).
     * A refresh already in flight is never cancelled by this.
     */
    disabled?: boolean
    successLabel?: string
    failureLabel?: string
    refreshingLabel?: string
  }>(),
  {
    disabled: false,
    successLabel: 'Updated',
    failureLabel: 'Couldn’t refresh',
    refreshingLabel: 'Refreshing…',
  }
)

const root = ref<HTMLElement | null>(null)
const phase = ref<Phase>('idle')
const rawDistance = ref(0)
const reducedMotion = ref(false)
const gesture = new PullToRefreshGesture()

let touchId: number | null = null
let settleTimer: ReturnType<typeof setTimeout> | undefined
let mediaQuery: MediaQueryList | null = null
let disposed = false

const progress = computed(() => pullProgress(rawDistance.value, gesture.threshold))
const displayDistance = computed(() => dampedPullDistance(rawDistance.value, gesture.threshold))
const armed = computed(() => phase.value === 'pulling' && rawDistance.value >= gesture.threshold)
const active = computed(() => phase.value !== 'idle')
const settling = computed(() => phase.value !== 'pulling')
const busy = computed(() => phase.value === 'refreshing')

const label = computed(() => {
  switch (phase.value) {
    case 'pulling':
      return armed.value ? 'Release to refresh' : 'Pull to refresh'
    case 'refreshing':
      return props.refreshingLabel
    case 'success':
      return props.successLabel
    case 'failure':
      return props.failureLabel
    default:
      return ''
  }
})

const ringCircumference = 2 * Math.PI * 11
const ringOffset = computed(() => {
  if (phase.value === 'pulling') return ringCircumference * (1 - progress.value)
  return 0
})
// While refreshing the progress arc is deliberately incomplete (72% on,
// 28% off) so its rotation is visible; a full uniform circle would spin
// without any perceivable motion.
const ringDasharray = computed(() =>
  phase.value === 'refreshing'
    ? `${ringCircumference * 0.72} ${ringCircumference * 0.28}`
    : ringCircumference
)

const indicatorStyle = computed(() => {
  const travel = reducedMotion.value
    ? 4
    : phase.value === 'pulling'
      ? Math.max(-12, -44 + displayDistance.value)
      : 4
  const opacity = phase.value === 'pulling' ? Math.min(1, Math.max(0, progress.value * 1.6)) : 1
  return {
    transform: `translate(-50%, ${travel}px)`,
    opacity: active.value ? opacity : 0,
  }
})

const contentStyle = computed(() => {
  if (reducedMotion.value || phase.value === 'idle') return {}
  const offset = phase.value === 'pulling' ? Math.min(displayDistance.value * 0.75, 48) : 44
  return { transform: `translate3d(0, ${offset}px, 0)` }
})

function clearSettle() {
  if (settleTimer) clearTimeout(settleTimer)
  settleTimer = undefined
}

function settle() {
  clearSettle()
  const hold = phase.value === 'success' ? 700 : 1150
  settleTimer = setTimeout(() => {
    if (disposed) return
    phase.value = 'idle'
    rawDistance.value = 0
    settleTimer = undefined
  }, hold)
}

async function runRefresh(): Promise<void> {
  // Exactly one refresh per gesture: the phase guard makes rapid repeat
  // pulls no-ops, and each screen's own loader coalesces underneath this.
  if (disposed || phase.value === 'refreshing') return
  clearSettle()
  phase.value = 'refreshing'
  rawDistance.value = gesture.threshold
  let succeeded: boolean
  try {
    succeeded = (await props.refresh()) !== false
  } catch {
    succeeded = false
  }
  if (disposed) return
  phase.value = succeeded ? 'success' : 'failure'
  settle()
}

/**
 * Keyboard / switch-control activation. The same phase guard as a touch
 * release makes rapid repeats harmless: while a refresh is running this is
 * a no-op, and every screen loader underneath stays coalesced as well.
 */
function onAccessibleRefresh() {
  if (props.disabled || busy.value || disposed) return
  void runRefresh()
}

function resetGesture() {
  gesture.cancel()
  touchId = null
  if (phase.value === 'pulling') {
    phase.value = 'idle'
    rawDistance.value = 0
  }
}

/** The nearest ancestor that actually scrolls vertically, if any. */
function verticalScrollerOf(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof Element)) return null
  let element: HTMLElement | null = target as HTMLElement
  while (element && element !== root.value) {
    const overflowY = window.getComputedStyle(element).overflowY
    if (
      (overflowY === 'auto' || overflowY === 'scroll' || overflowY === 'overlay') &&
      element.scrollHeight > element.clientHeight + 1
    ) {
      return element
    }
    element = element.parentElement
  }
  return null
}

function isAtScrollTop(target: EventTarget | null): boolean {
  const scroller = verticalScrollerOf(target)
  return scroller ? scroller.scrollTop <= 1 : window.scrollY <= 1
}

/**
 * Form controls, native dialogs and modal backdrops own their gestures:
 * pulling from inside them must never refresh the page behind them.
 */
function isExcludedTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return true
  return !!target.closest(
    'input, textarea, select, [contenteditable="true"], [data-pull-to-refresh="off"], dialog, [role="dialog"], .modal-backdrop'
  )
}

function touchOf(event: TouchEvent): Touch | null {
  if (touchId === null) return event.changedTouches[0] ?? null
  for (let i = 0; i < event.changedTouches.length; i++) {
    const touch = event.changedTouches[i]!
    if (touch.identifier === touchId) return touch
  }
  return null
}

function onTouchStart(event: TouchEvent) {
  if (props.disabled || disposed) return
  // A second finger means a pinch, not a pull: abandon any active gesture.
  if (event.touches.length > 1) {
    resetGesture()
    return
  }
  // Only an in-flight refresh blocks a new gesture. A completed outcome
  // that is still settling can be superseded by an explicit new pull, so
  // feedback for that pull (for example an inventory cooldown toast) is
  // never swallowed by the previous success/failure display.
  if (phase.value === 'refreshing') return
  if (phase.value === 'success' || phase.value === 'failure') {
    clearSettle()
    phase.value = 'idle'
    rawDistance.value = 0
  }
  if (isExcludedTarget(event.target)) return
  const touch = event.changedTouches[0]
  if (!touch) return
  touchId = touch.identifier
  gesture.begin({
    x: touch.clientX,
    y: touch.clientY,
    atTop: isAtScrollTop(event.target),
  })
}

function onTouchMove(event: TouchEvent) {
  if (disposed || touchId === null) return
  if (props.disabled) {
    resetGesture()
    return
  }
  const touch = touchOf(event)
  if (!touch) return
  const decision = gesture.move({
    x: touch.clientX,
    y: touch.clientY,
    atTop: isAtScrollTop(event.target),
  })
  if (decision.preventDefault) event.preventDefault()
  if (decision.status === 'cancelled') {
    touchId = null
    if (phase.value === 'pulling') {
      phase.value = 'idle'
      rawDistance.value = 0
    }
    return
  }
  if (decision.status === 'pulling') {
    phase.value = 'pulling'
    rawDistance.value = decision.distance
  }
}

function onTouchEnd(event: TouchEvent) {
  if (touchId === null) return
  if (!touchOf(event)) return
  const { trigger } = gesture.end()
  touchId = null
  if (phase.value !== 'pulling') return
  if (trigger && !props.disabled) {
    // Keep the tap that released the pull from also activating the control
    // under the finger (a link or card would otherwise navigate).
    event.preventDefault()
    void runRefresh()
  } else {
    phase.value = 'idle'
    rawDistance.value = 0
  }
}

function onTouchCancel() {
  resetGesture()
}

function onMediaChange(event: MediaQueryListEvent) {
  reducedMotion.value = event.matches
}

onMounted(() => {
  const element = root.value
  if (!element) return
  if (window.matchMedia) {
    mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    reducedMotion.value = mediaQuery.matches
    mediaQuery.addEventListener('change', onMediaChange)
  }
  // touchmove/touchend must be non-passive so an engaged pull can stop the
  // browser's own overscroll handling; touchstart never needs preventing.
  element.addEventListener('touchstart', onTouchStart, { passive: true })
  element.addEventListener('touchmove', onTouchMove, { passive: false })
  element.addEventListener('touchend', onTouchEnd, { passive: false })
  element.addEventListener('touchcancel', onTouchCancel, { passive: true })
})

onBeforeUnmount(() => {
  disposed = true
  clearSettle()
  mediaQuery?.removeEventListener('change', onMediaChange)
  const element = root.value
  if (element) {
    element.removeEventListener('touchstart', onTouchStart)
    element.removeEventListener('touchmove', onTouchMove)
    element.removeEventListener('touchend', onTouchEnd)
    element.removeEventListener('touchcancel', onTouchCancel)
  }
})
</script>

<template>
  <div ref="root" class="ptr-root" :class="{ 'is-pulling': phase === 'pulling' }">
    <!--
      Visually hidden until focused: keyboard and assistive-technology users
      get a real refresh control without the touch layout gaining a button.
    -->
    <button
      type="button"
      class="ptr-accessible-refresh"
      :aria-disabled="props.disabled || busy"
      @click="onAccessibleRefresh"
    >
      <RefreshCw :size="15" aria-hidden="true" />
      <span>Refresh</span>
    </button>
    <div
      class="ptr-indicator"
      :class="{
        'is-active': active,
        'is-settling': settling,
        'is-success': phase === 'success',
        'is-failure': phase === 'failure',
      }"
      :style="indicatorStyle"
      role="status"
      aria-live="polite"
      :aria-hidden="!active"
    >
      <span
        class="ptr-ring"
        :class="{
          'is-armed': armed,
          'is-refreshing': phase === 'refreshing',
          'is-success': phase === 'success',
          'is-failure': phase === 'failure',
        }"
        aria-hidden="true"
      >
        <svg class="ptr-ring__svg" viewBox="0 0 28 28" focusable="false">
          <circle class="ptr-track" cx="14" cy="14" r="11" />
          <circle
            class="ptr-progress"
            cx="14"
            cy="14"
            r="11"
            :stroke-dasharray="ringDasharray"
            :stroke-dashoffset="ringOffset"
          />
        </svg>
        <Check v-if="phase === 'success'" class="ptr-icon" :size="15" />
        <X v-else-if="phase === 'failure'" class="ptr-icon" :size="15" />
        <ArrowDown v-else class="ptr-icon" :size="15" />
      </span>
      <span class="ptr-label">{{ label }}</span>
    </div>
    <div class="ptr-content" :class="{ 'is-settling': settling }" :style="contentStyle">
      <slot />
    </div>
  </div>
</template>
