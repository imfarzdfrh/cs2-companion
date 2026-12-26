import type { Match } from '../../../../packages/types'
import { statNumber } from './stats.ts'

export interface ScoreDisplay {
  /** "13 : 7", or "—" when there is no score. */
  text: string
  /**
   * `player`: the first number is the signed-in player's side.
   * `unknown`: provider order; neither number is attributed to the player.
   * `none`: there is no score to attribute.
   */
  order: 'player' | 'unknown' | 'none'
}

const NO_SCORE: ScoreDisplay = { text: '—', order: 'none' }

const side = (value: unknown) => String(statNumber(value) ?? '—')

/**
 * FACEIT keys `score` by `faction1` / `faction2`, and only the API's
 * `playerSide` says which of them is the signed-in player's. The numbers and
 * the result are never used to decide that: a forfeit can be won with fewer
 * rounds. Without `playerSide` the provider order is kept and marked unknown.
 */
export function scoreDisplay(
  score: Match['score'] | undefined,
  playerSide?: 'faction1' | 'faction2' | null
): ScoreDisplay {
  // Preformatted text cannot be reordered or attributed.
  if (typeof score === 'string') {
    return score.trim() ? { text: score, order: 'unknown' } : NO_SCORE
  }
  if (!score) return NO_SCORE
  const { faction1, faction2 } = score
  if (faction1 === undefined && faction2 === undefined) {
    const values = Object.values(score)
    return values.some((value) => statNumber(value) !== null)
      ? { text: values.map(side).join(' : '), order: 'unknown' }
      : NO_SCORE
  }
  if (statNumber(faction1) === null && statNumber(faction2) === null) return NO_SCORE
  const known = playerSide === 'faction1' || playerSide === 'faction2'
  const ordered = playerSide === 'faction2' ? [faction2, faction1] : [faction1, faction2]
  return { text: ordered.map(side).join(' : '), order: known ? 'player' : 'unknown' }
}
