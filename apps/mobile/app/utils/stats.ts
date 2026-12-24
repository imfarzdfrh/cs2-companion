// FACEIT sends metrics as strings or numbers. A blank or non-numeric value is
// "no value": it must never reach the screen as 0.

export function statNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value !== 'string' || !value.trim()) return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}
