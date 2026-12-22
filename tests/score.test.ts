import { test } from 'node:test'
import assert from 'node:assert/strict'
import { scoreDisplay } from '../apps/mobile/app/utils/score.ts'

const text = (...args: Parameters<typeof scoreDisplay>) => scoreDisplay(...args).text

test('the side from the API is shown first, for either faction', () => {
  const score = { faction1: 13, faction2: 7 }
  assert.deepEqual(scoreDisplay(score, 'faction1'), { text: '13 : 7', order: 'player' })
  assert.deepEqual(scoreDisplay(score, 'faction2'), { text: '7 : 13', order: 'player' })
})

test('ownership never depends on which number looks like a winner', () => {
  // Overtime, a series map count, and forfeits won with fewer rounds.
  assert.equal(text({ faction1: 16, faction2: 19 }, 'faction1'), '16 : 19')
  assert.equal(text({ faction1: 2, faction2: 1 }, 'faction2'), '1 : 2')
  assert.equal(text({ faction1: 8, faction2: 5 }, 'faction2'), '5 : 8')
  assert.equal(text({ faction1: 0, faction2: 1 }, 'faction1'), '0 : 1')
})

test('without a side the provider order is kept and marked unknown', () => {
  for (const side of [null, undefined, 'team-a' as never]) {
    assert.deepEqual(scoreDisplay({ faction1: 7, faction2: 13 }, side), {
      text: '7 : 13',
      order: 'unknown',
    })
  }
  // Provider order means faction1 first, whatever order the keys arrived in.
  assert.equal(text({ faction2: 13, faction1: 7 }, null), '7 : 13')
  assert.equal(scoreDisplay('13 : 7', 'faction2').order, 'unknown')
  assert.equal(text('13 : 7', 'faction2'), '13 : 7')
})

test('missing scores never become numbers', () => {
  for (const score of [null, undefined, {}, '', '  ']) {
    assert.deepEqual(scoreDisplay(score, 'faction1'), { text: '—', order: 'none' })
  }
  assert.equal(scoreDisplay({ faction1: '' as never, faction2: null as never }, null).text, '—')
  assert.equal(text({ faction1: 13 }, 'faction1'), '13 : —')
  assert.equal(text({ faction1: 13 }, 'faction2'), '— : 13')
})
