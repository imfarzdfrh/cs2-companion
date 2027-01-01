// Share only an invalidation signal. Each tab restores identity from /v1/me.
// The value carries no credential and no identity: it is a timestamp plus a
// per-call random suffix, so two changes inside the same millisecond still
// produce different values (a storage write of an identical value would not
// fire the other tabs' `storage` event). Nothing sensitive is ever stored.
let sequence = 0

export function sessionChangeValue(now: number = Date.now()): string {
  sequence += 1
  const random =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : String(Math.random()).slice(2)
  return `${now}.${sequence}.${random}`
}

export function notifySessionChange() {
  try {
    localStorage.setItem('cs2:session-change', sessionChangeValue())
  } catch {
    // Storage may be disabled in private browsing.
  }
}
