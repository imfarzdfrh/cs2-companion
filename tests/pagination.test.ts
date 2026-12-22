import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  MATCH_MAX_OFFSET,
  MATCH_PAGE_SIZE,
  nextMatchOffset,
  appendUniqueMatches,
} from '../apps/mobile/app/utils/pagination.ts'

test('pagination mirrors the backend /v1/matches contract', () => {
  assert.equal(MATCH_PAGE_SIZE, 20)
  assert.equal(MATCH_MAX_OFFSET, 1000)
  assert.equal(nextMatchOffset(0), 20)
  assert.equal(nextMatchOffset(980), 1000)
  // The backend rejects offsets above 1000 (422); "load more" must stop there.
  assert.equal(nextMatchOffset(1000), null)
  assert.equal(nextMatchOffset(1020), null)
})

test('F-05: appendUniqueMatches deduplicates inside a batch and across pages', () => {
  const item = (id: string) => ({ id })
  // Initial load: duplicates inside the first batch collapse, first wins.
  assert.deepEqual(
    appendUniqueMatches([], [item('a'), item('a'), item('b')]).map((m) => m.id),
    ['a', 'b']
  )
  // Load more: ids already loaded and repeated batch ids are dropped,
  // order of first appearance is preserved.
  assert.deepEqual(
    appendUniqueMatches([item('a'), item('b')], [item('b'), item('c'), item('c'), item('d')]).map(
      (m) => m.id
    ),
    ['a', 'b', 'c', 'd']
  )
  // Inputs are not mutated.
  const existing = [item('a')]
  const batch = [item('a'), item('b')]
  appendUniqueMatches(existing, batch)
  assert.deepEqual(existing.map((m) => m.id), ['a'])
  assert.deepEqual(batch.map((m) => m.id), ['a', 'b'])
})
