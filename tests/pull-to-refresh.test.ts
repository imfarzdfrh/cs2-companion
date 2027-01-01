import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  PullToRefreshGesture,
  PULL_TO_REFRESH_THRESHOLD,
  dampedPullDistance,
  pullProgress,
} from '../apps/mobile/app/utils/pull-to-refresh.ts'

const atTop = (x: number, y: number) => ({ x, y, atTop: true })
const notAtTop = (x: number, y: number) => ({ x, y, atTop: false })

test('pull progress clamps to the 0..1 range around the threshold', () => {
  assert.equal(pullProgress(0), 0)
  assert.equal(pullProgress(-50), 0)
  assert.equal(pullProgress(PULL_TO_REFRESH_THRESHOLD / 2), 0.5)
  assert.equal(pullProgress(PULL_TO_REFRESH_THRESHOLD), 1)
  assert.equal(pullProgress(PULL_TO_REFRESH_THRESHOLD * 4), 1)
  assert.equal(pullProgress(Number.NaN), 0)
})

test('the damped distance resists harder past the threshold and saturates', () => {
  const atThreshold = dampedPullDistance(PULL_TO_REFRESH_THRESHOLD)
  assert.ok(atThreshold > 0)
  assert.ok(atThreshold < PULL_TO_REFRESH_THRESHOLD, 'on-screen travel trails the finger')
  const beyond = dampedPullDistance(PULL_TO_REFRESH_THRESHOLD + 40)
  assert.ok(beyond > atThreshold, 'still moves, but slowly')
  assert.ok(beyond - atThreshold < 40, 'post-threshold movement is heavily damped')
  const far = dampedPullDistance(1000)
  assert.equal(far, dampedPullDistance(500), 'travel saturates instead of running away')
  assert.ok(far <= 78)
  assert.equal(dampedPullDistance(0), 0)
  assert.equal(dampedPullDistance(-20), 0)
})

test('a downward pull at the scroll top arms at the threshold and triggers once', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(atTop(200, 100))
  let decision = gesture.move(atTop(200, 150))
  assert.equal(decision.status, 'pulling')
  assert.equal(decision.armed, false)
  assert.equal(decision.preventDefault, true)
  decision = gesture.move(atTop(200, 100 + PULL_TO_REFRESH_THRESHOLD))
  assert.equal(decision.armed, true)
  assert.equal(decision.progress, 1)
  assert.deepEqual(gesture.end(), {
    trigger: true,
    distance: PULL_TO_REFRESH_THRESHOLD,
  })
  // The gesture is spent: a second end cannot trigger again.
  assert.deepEqual(gesture.end(), { trigger: false, distance: 0 })
})

test('releasing before the threshold does not trigger a refresh', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(atTop(200, 100))
  gesture.move(atTop(200, 100 + PULL_TO_REFRESH_THRESHOLD - 10))
  assert.equal(gesture.end().trigger, false)
})

test('a mostly-horizontal start cancels for the whole gesture (carousels stay safe)', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(atTop(100, 100))
  const decision = gesture.move(atTop(160, 112))
  assert.equal(decision.status, 'cancelled')
  assert.equal(decision.preventDefault, false)
  // Even a later strong downward move cannot revive it.
  assert.equal(gesture.move(atTop(160, 400)).status, 'cancelled')
  assert.equal(gesture.end().trigger, false)
})

test('pulling only engages at the scroll top and disengages if the top is left', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(notAtTop(200, 300))
  // Scrolled down: the scroller owns the finger, nothing engages.
  assert.equal(gesture.move(notAtTop(200, 460)).status, 'tracking')
  assert.equal(gesture.end().trigger, false)

  gesture.begin(atTop(200, 100))
  assert.equal(gesture.move(atTop(200, 180)).status, 'pulling')
  // The content scrolled away from the top mid-gesture: cancel cleanly.
  assert.equal(gesture.move(notAtTop(200, 190)).status, 'cancelled')
  assert.equal(gesture.end().trigger, false)
})

test('scrolling to the top mid-touch still allows a later pull in the same gesture', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(notAtTop(200, 400))
  gesture.move(notAtTop(200, 250)) // scrolling up towards the top
  assert.equal(gesture.move(atTop(200, 250)).status, 'tracking')
  const decision = gesture.move(atTop(200, 400 + PULL_TO_REFRESH_THRESHOLD))
  assert.equal(decision.status, 'pulling')
  assert.equal(decision.armed, true)
  assert.equal(gesture.end().trigger, true)
})

test('upward or stationary movement never arms', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(atTop(200, 300))
  assert.equal(gesture.move(atTop(200, 300)).status, 'tracking')
  assert.equal(gesture.move(atTop(200, 180)).status, 'tracking')
  assert.equal(gesture.end().trigger, false)
})

test('diagonal pulls lock vertical only once downward motion dominates', () => {
  const gesture = new PullToRefreshGesture()
  gesture.begin(atTop(100, 100))
  // Small diagonal drift inside the slop: still tracking, not cancelled.
  assert.equal(gesture.move(atTop(112, 111)).status, 'tracking')
  const decision = gesture.move(atTop(130, 170))
  assert.equal(decision.status, 'pulling')
})

test('custom thresholds are honoured', () => {
  const gesture = new PullToRefreshGesture(50, 4, 120)
  gesture.begin(atTop(10, 10))
  assert.equal(gesture.move(atTop(10, 59)).armed, false)
  assert.equal(gesture.move(atTop(10, 60)).armed, true)
  assert.equal(gesture.end().trigger, true)
})

const read = (path: string) => readFileSync(path, 'utf8')

test('the profile screen has no manual Steam refresh button left', () => {
  const profile = read('apps/mobile/app/pages/profile.vue')
  assert.ok(!profile.includes('Update from Steam'), 'button label must be gone')
  assert.ok(!profile.includes('profile-refresh'), 'button class must be gone')
  assert.ok(profile.includes('<PullToRefresh'), 'profile is pull-driven')
  assert.ok(profile.includes('syncProfile(true)'), 'real Steam sync is reused')
})

test('every data-driven screen opts into the shared pull-to-refresh wrapper', () => {
  for (const page of [
    'apps/mobile/app/pages/index.vue',
    'apps/mobile/app/pages/stats.vue',
    'apps/mobile/app/pages/profile.vue',
    'apps/mobile/app/pages/matches/index.vue',
    'apps/mobile/app/pages/matches/[id].vue',
    'apps/mobile/app/pages/notifications.vue',
    'apps/mobile/app/pages/inventory/index.vue',
    'apps/mobile/app/pages/inventory/catalog.vue',
  ]) {
    assert.ok(read(page).includes('<PullToRefresh'), `${page} must use PullToRefresh`)
  }
})

test('static and authentication screens stay pull-free', () => {
  for (const page of [
    'apps/mobile/app/pages/welcome.vue',
    'apps/mobile/app/pages/companion.vue',
  ]) {
    assert.ok(!read(page).includes('PullToRefresh'), `${page} must not pull to refresh`)
  }
})

test('the loading ring, state icon and segmented arc stay unambiguous', () => {
  const component = read('apps/mobile/app/components/PullToRefresh.vue')
  const css = read('apps/mobile/app/assets/pull-to-refresh.css')
  assert.ok(component.includes('class="ptr-ring__svg"'), 'ring svg has its own class')
  assert.ok(component.includes('ringCircumference * 0.72'), 'refreshing arc is segmented')
  assert.ok(
    css.includes('.ptr-ring.is-refreshing .ptr-ring__svg'),
    'spin animation targets only the ring svg'
  )
  assert.ok(!css.includes('.ptr-ring.is-refreshing svg {'), 'no bare svg descendant selector')
  assert.ok(!css.includes('.ptr-ring svg {'), 'ring sizing does not leak onto the icon')
})

test('a settling outcome never swallows the next pull, and keyboard refresh exists', () => {
  const component = read('apps/mobile/app/components/PullToRefresh.vue')
  const css = read('apps/mobile/app/assets/pull-to-refresh.css')
  assert.ok(
    component.includes("if (phase.value === 'success' || phase.value === 'failure')"),
    'a new gesture may supersede a settling success/failure'
  )
  assert.ok(component.includes('class="ptr-accessible-refresh"'), 'non-touch refresh control')
  assert.ok(component.includes('onAccessibleRefresh'), 'keyboard activation path')
  assert.ok(css.includes('.ptr-accessible-refresh:focus'), 'control reveals on focus')
})

test('page loaders fence stale answers by version, route where relevant, account and unmount', () => {
  for (const page of [
    'apps/mobile/app/pages/index.vue',
    'apps/mobile/app/pages/stats.vue',
    'apps/mobile/app/pages/matches/index.vue',
    'apps/mobile/app/pages/matches/[id].vue',
    'apps/mobile/app/pages/notifications.vue',
    'apps/mobile/app/pages/inventory/catalog.vue',
  ]) {
    const source = read(page)
    assert.ok(
      source.includes('steamId === store.profile?.steamId'),
      `${page} must drop answers for a previous account`
    )
    assert.ok(source.includes('onBeforeUnmount'), `${page} must fence responses after unmount`)
  }
  assert.ok(
    read('apps/mobile/app/pages/matches/[id].vue').includes(
      'String(route.params.id) === requestedId'
    ),
    'match detail must drop answers for a previous route param'
  )
})
