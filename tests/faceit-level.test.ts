import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  FACEIT_LEVEL_UNAVAILABLE_COLOR,
  faceitLevelColor,
  normalizeFaceitLevel,
} from '../apps/mobile/app/utils/faceit-level.ts'

test('every FACEIT level maps to its tier color', () => {
  const expected: Record<number, string> = {
    1: '#E5E7EB',
    2: '#35C76B',
    3: '#35C76B',
    4: '#EAC34C',
    5: '#EAC34C',
    6: '#EAC34C',
    7: '#EAC34C',
    8: '#EF4444',
    9: '#EF4444',
    10: '#EF4444',
  }
  for (let level = 1; level <= 10; level++) {
    assert.equal(normalizeFaceitLevel(level), level)
    assert.equal(faceitLevelColor(level), expected[level])
  }
})

test('missing and invalid levels stay unavailable with a neutral color', () => {
  for (const value of [null, undefined, 0, -1, 11, 100, 2.5, NaN, Infinity, '8', {}, []]) {
    assert.equal(normalizeFaceitLevel(value), null, `level ${String(value)} must be invalid`)
    assert.equal(faceitLevelColor(value), FACEIT_LEVEL_UNAVAILABLE_COLOR)
  }
})
