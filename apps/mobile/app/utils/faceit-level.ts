/** FACEIT levels are real integers from 1 to 10; never infer a missing level. */
export const FACEIT_LEVEL_UNAVAILABLE_COLOR = '#94A3B8'

const LEVEL_COLORS: Record<number, string> = {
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

export function normalizeFaceitLevel(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= 10
    ? value
    : null
}

export function faceitLevelColor(value: unknown): string {
  const level = normalizeFaceitLevel(value)
  return level === null ? FACEIT_LEVEL_UNAVAILABLE_COLOR : LEVEL_COLORS[level]!
}
