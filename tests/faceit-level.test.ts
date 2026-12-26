import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  FACEIT_LEVEL_UNAVAILABLE_COLOR,
  faceitLevelColor,
  normalizeFaceitLevel,
} from '../apps/mobile/app/utils/faceit-level.ts'

test('FACEIT levels 1–10 map to their real tier colors', () => {
  const expected = [
    '#E5E7EB', '#35C76B', '#35C76B', '#EAC34C', '#EAC34C',
    '#EAC34C', '#EAC34C', '#EF4444', '#EF4444', '#EF4444',
  ]
  expected.forEach((color, index) => {
    const level = index + 1
    assert.equal(normalizeFaceitLevel(level), level)
    assert.equal(faceitLevelColor(level), color)
  })
})

test('missing and invalid FACEIT levels stay unavailable with a neutral color', () => {
  for (const value of [null, undefined, 0, -1, 11, 100, 2.5, NaN, Infinity, '8', {}, []]) {
    assert.equal(normalizeFaceitLevel(value), null, `invalid value: ${String(value)}`)
    assert.equal(faceitLevelColor(value), FACEIT_LEVEL_UNAVAILABLE_COLOR)
  }
})
