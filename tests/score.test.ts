import { test } from 'node:test'
import assert from 'node:assert/strict'
import { orderedScore } from '../apps/mobile/app/utils/score.ts'

test('a faction2 win shows the winning side first', () => {
  assert.equal(orderedScore({ faction1: 7, faction2: 13 }, 'Victory'), '13 : 7')
})

test('a defeat shows the losing side first', () => {
  assert.equal(orderedScore({ faction1: 13, faction2: 11 }, 'Defeat'), '11 : 13')
})

test('overtime scores and map counts are ordered too', () => {
  assert.equal(orderedScore({ faction1: 16, faction2: 19 }, 'Victory'), '19 : 16')
  assert.equal(orderedScore({ faction1: 1, faction2: 0 }, 'Defeat'), '0 : 1')
})

test('ambiguous scores and unknown results keep the provider order', () => {
  assert.equal(orderedScore({ faction1: 5, faction2: 8 }, 'Victory'), '5 : 8')
  assert.equal(orderedScore({ faction1: 7, faction2: 13 }, null), '7 : 13')
})

test('missing scores never become numbers', () => {
  assert.equal(orderedScore(null, 'Victory'), '—')
  assert.equal(orderedScore({}, 'Victory'), '—')
  assert.equal(orderedScore('13 : 7', 'Victory'), '13 : 7')
})
