/**
 * FACEIT returns `score` in provider order (`{ faction1, faction2 }`), so a
 * faction2 win would read "7 : 13 · Victory". Put the signed-in player's side
 * first using the result, but only when the higher number certainly belongs to
 * the winner: a completed CS2 map (13+ rounds) or a map count (3 or less).
 * Anything else (for example a forfeit at 8 : 5) keeps the provider order.
 */
export function orderedScore(
  score: string | Record<string, number> | null | undefined,
  result?: 'Victory' | 'Defeat' | null
): string {
  if (!score) return '—'
  if (typeof score === 'string') return score
  const values = Object.values(score)
  if (!values.length) return '—'
  if (values.length === 2 && result) {
    const [a, b] = values as [number, number]
    const high = Math.max(a, b)
    const low = Math.min(a, b)
    if (high >= 13 || high <= 3) {
      return result === 'Victory' ? `${high} : ${low}` : `${low} : ${high}`
    }
  }
  return values.join(' : ')
}
