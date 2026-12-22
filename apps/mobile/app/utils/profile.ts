/**
 * Shared profile display helpers.
 *
 * The app never invents a display name: a real Steam `personaname` is shown
 * verbatim (Unicode, emoji and symbols preserved), and missing data is
 * rendered as a loading or explicit error state by the UI instead of a
 * fabricated placeholder.
 */

/** How long a synced Steam persona name is considered fresh. */
export const PROFILE_SYNC_INTERVAL_MS = 5 * 60 * 1000

/**
 * Minimum wait before an AUTOMATIC retry after a failed Steam profile sync.
 * Prevents repeated focus/visibility events from re-querying Steam on every
 * switch; the explicit "Try again" action ignores this backoff.
 */
export const PROFILE_RETRY_BACKOFF_MS = 30 * 1000

/** Normalize a Steam persona name received from the backend. */
export function normalizeDisplayName(value: unknown): string {
  if (typeof value !== 'string') return ''
  return value.trim()
}

/** First visible character (grapheme) of a name, uppercased for avatar fallbacks. */
export function avatarInitial(name: string): string {
  const trimmed = normalizeDisplayName(name)
  if (!trimmed) return ''
  const Segmenter = (Intl as { Segmenter?: typeof Intl.Segmenter }).Segmenter
  if (typeof Segmenter === 'function') {
    try {
      const segments = new Segmenter(undefined, { granularity: 'grapheme' }).segment(trimmed)
      const first = segments[Symbol.iterator]().next().value
      if (first && typeof first.segment === 'string' && first.segment) {
        return Array.from(first.segment.toUpperCase())[0] || ''
      }
    } catch {
      // Fall through to the code-point fallback below.
    }
  }
  return Array.from(trimmed)[0]!.toUpperCase()
}

/**
 * Whether the stored Steam profile should be re-fetched.
 *
 * Returns true when no valid name is stored, when the backend has never
 * recorded a successful sync, or when the last sync is older than the
 * freshness window. When the app already refreshed in this session, the
 * in-memory timestamp counts as well.
 */
export function profileSyncDue(
  profileSyncedAt: string | null | undefined,
  lastSyncAt: number,
  now: number,
  intervalMs: number
): boolean {
  const serverSynced = typeof profileSyncedAt === 'string' ? Date.parse(profileSyncedAt) : NaN
  const latest = Math.max(Number.isFinite(serverSynced) ? serverSynced : 0, lastSyncAt || 0)
  if (!latest) return true
  return now - latest >= intervalMs
}
