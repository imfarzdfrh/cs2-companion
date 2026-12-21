import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  MATCH_MAX_OFFSET,
  MATCH_PAGE_SIZE,
  nextMatchOffset,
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
