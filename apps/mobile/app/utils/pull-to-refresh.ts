/**
 * Pure pull-to-refresh gesture mathematics.
 *
 * The Vue component owns DOM listeners and rendering; this module owns the
 * direction lock, scroll-top rule and resistance curve so the behaviour can
 * be unit-tested without a touch screen. A gesture is only ever tracked
 * towards refreshing while the relevant vertical scroller is at its top.
 */
export const PULL_TO_REFRESH_THRESHOLD = 84
export const PULL_TO_REFRESH_SLOP = 8
export const PULL_TO_REFRESH_MAX_DISTANCE = 180

export type PullGestureStatus = 'idle' | 'tracking' | 'pulling' | 'cancelled'

export interface PullGestureSample {
  x: number
  y: number
  /** Whether the scroller under the finger is currently at its very top. */
  atTop: boolean
}

export interface PullGestureDecision {
  status: PullGestureStatus
  /** Raw finger travel in CSS pixels, clamped to a sane maximum. */
  distance: number
  /** 0..1 progress towards the refresh threshold. */
  progress: number
  armed: boolean
  /** True only once the gesture has locked vertically at the scroll top. */
  preventDefault: boolean
}

const idleDecision = (): PullGestureDecision => ({
  status: 'idle',
  distance: 0,
  progress: 0,
  armed: false,
  preventDefault: false,
})

function finite(value: number): boolean {
  return Number.isFinite(value)
}

/** Progress towards the threshold, clamped to 0..1. */
export function pullProgress(distance: number, threshold = PULL_TO_REFRESH_THRESHOLD): number {
  if (!finite(distance) || !finite(threshold) || threshold <= 0 || distance <= 0) return 0
  return Math.min(1, distance / threshold)
}

/**
 * Finger travel mapped to on-screen travel: faithful at first, then heavily
 * damped once past the threshold so the indicator reaches a firm stop
 * instead of following the finger off-screen.
 */
export function dampedPullDistance(
  distance: number,
  threshold = PULL_TO_REFRESH_THRESHOLD
): number {
  if (!finite(distance) || distance <= 0) return 0
  const firstStage = threshold * 0.7
  if (distance <= threshold) return distance * 0.7
  return Math.min(firstStage + (distance - threshold) * 0.22, 78)
}

/**
 * One touch gesture, from touchstart to touchend.
 *
 * Direction is locked by the first decisive movement: a mostly-horizontal
 * start (carousels, chip rows) cancels the gesture for its whole lifetime,
 * while a mostly-vertical start locks to pulling. Pulling only engages at
 * the scroll top, so nested scrollers keep their own overscroll behaviour.
 */
export class PullToRefreshGesture {
  readonly threshold: number
  readonly slop: number
  readonly maxDistance: number

  private startX = 0
  private startY = 0
  private status: PullGestureStatus = 'idle'
  private distance = 0

  constructor(
    threshold = PULL_TO_REFRESH_THRESHOLD,
    slop = PULL_TO_REFRESH_SLOP,
    maxDistance = PULL_TO_REFRESH_MAX_DISTANCE
  ) {
    this.threshold = threshold
    this.slop = slop
    this.maxDistance = maxDistance
  }

  begin(start: PullGestureSample): PullGestureDecision {
    this.reset()
    if (!finite(start.x) || !finite(start.y)) return idleDecision()
    this.startX = start.x
    this.startY = start.y
    this.status = 'tracking'
    return this.decision()
  }

  move(current: PullGestureSample): PullGestureDecision {
    if (this.status === 'idle' || this.status === 'cancelled') return this.decision()
    if (!finite(current.x) || !finite(current.y)) return this.cancel()

    const dx = current.x - this.startX
    const dy = current.y - this.startY
    const absX = Math.abs(dx)
    const absY = Math.abs(dy)

    if (this.status === 'tracking') {
      // Not at the scroll top yet: the scroller owns this gesture. It may
      // still become a pull later in the same touch (scroll up to the top,
      // then drag back down), which the atTop sample below allows.
      if (!current.atTop) return this.decision()
      if (absX > this.slop && absX > absY * 1.25) return this.cancel()
      if (dy > this.slop && dy > absX * 1.15) {
        this.status = 'pulling'
      } else {
        return this.decision()
      }
    }

    if (this.status === 'pulling') {
      if (!current.atTop) return this.cancel()
      this.distance = Math.min(PULL_TO_REFRESH_MAX_DISTANCE, Math.max(0, dy))
      if (!finite(this.distance)) this.distance = 0
      // Respect a custom maximum supplied to the constructor.
      this.distance = Math.min(this.maxDistance, this.distance)
    }
    return this.decision()
  }

  /** Ends the gesture. `trigger` is true only for an armed pull. */
  end(): { trigger: boolean; distance: number } {
    const result = {
      trigger: this.status === 'pulling' && this.distance >= this.threshold,
      distance: this.distance,
    }
    this.reset()
    return result
  }

  cancel(): PullGestureDecision {
    this.reset()
    this.status = 'cancelled'
    return this.decision()
  }

  reset(): void {
    this.status = 'idle'
    this.distance = 0
    this.startX = 0
    this.startY = 0
  }

  private decision(): PullGestureDecision {
    if (this.status !== 'pulling') {
      return {
        status: this.status,
        distance: 0,
        progress: 0,
        armed: false,
        preventDefault: false,
      }
    }
    return {
      status: 'pulling',
      distance: this.distance,
      progress: pullProgress(this.distance, this.threshold),
      armed: this.distance >= this.threshold,
      preventDefault: true,
    }
  }
}
