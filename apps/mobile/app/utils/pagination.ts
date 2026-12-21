/**
 * Mirror of the backend `GET /v1/matches` pagination contract
 * (backend/app/main.py: offset ge=0 le=1000, limit default 20 max 100).
 * Keeping the limits in one tested helper prevents requests the API must
 * reject with 422 and keeps "load more" behaviour deterministic.
 */
export const MATCH_PAGE_SIZE = 20
export const MATCH_MAX_OFFSET = 1000

/** Offset for the next page, or null when it would exceed the backend maximum. */
export function nextMatchOffset(offset: number): number | null {
  const next = offset + MATCH_PAGE_SIZE
  return next <= MATCH_MAX_OFFSET ? next : null
}

/**
 * Append a freshly fetched batch to the already-loaded items, dropping
 * every id that is already present (F-05). Deduplication applies both
 * across pages (a retried/overlapping offset) and inside the batch
 * itself (a duplicated id within one response); the first occurrence
 * wins and existing order is preserved.
 */
export function appendUniqueMatches<T extends { id: string }>(
  existing: readonly T[],
  batch: readonly T[]
): T[] {
  const seen = new Set(existing.map((item) => item.id))
  const merged = [...existing]
  for (const item of batch) {
    if (seen.has(item.id)) continue
    seen.add(item.id)
    merged.push(item)
  }
  return merged
}
