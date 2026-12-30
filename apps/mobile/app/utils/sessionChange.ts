// Share only an invalidation signal. Each tab restores identity from /v1/me.
export function notifySessionChange() {
  try {
    localStorage.setItem('cs2:session-change', String(Date.now()))
  } catch {
    // Storage may be disabled in private browsing.
  }
}
