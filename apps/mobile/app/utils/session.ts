export type AuthStatus = 'checking' | 'authenticated' | 'anonymous' | 'error'

export const PROTECTED_PATHS: readonly string[] = [
  '/',
  '/stats',
  '/matches',
  '/inventory',
  '/inventory/catalog',
  '/market',
  '/profile',
  '/notifications',
  '/companion',
]

export function normalizeRoutePath(path: string): string {
  const clean = (path || '/').split('?')[0]?.split('#')[0] || '/'
  return clean.replace(/\/+$/, '') || '/'
}

export function isWelcomePath(path: string): boolean {
  return normalizeRoutePath(path) === '/welcome'
}

export function isProtectedRoutePath(path: string): boolean {
  const normalized = normalizeRoutePath(path)
  if (PROTECTED_PATHS.includes(normalized)) return true
  return /^\/matches\/[^/]+$/.test(normalized)
}

export function isSessionRoute(path: string): boolean {
  return isProtectedRoutePath(path) || isWelcomePath(path)
}

// Allowlisted messages for Steam OpenID callback failures. Only fixed reason
// codes are accepted; arbitrary query strings are never rendered into the DOM.
export const STEAM_LOGIN_ERRORS: Readonly<Record<string, string>> = Object.freeze({
  cancelled: 'Steam sign-in was cancelled. You can start again whenever you’re ready.',
  expired: 'Your Steam sign-in link expired before it completed. Please sign in again.',
  unavailable: 'Steam sign-in is temporarily unavailable. Please try again in a moment.',
  failed: 'Steam could not verify your sign-in. Please try again.',
  invalid: 'We could not verify that Steam sign-in attempt. Please try again.',
})

export function steamLoginErrorMessage(code: unknown): string | null {
  if (typeof code !== 'string' || !code) return null
  return Object.prototype.hasOwnProperty.call(STEAM_LOGIN_ERRORS, code)
    ? (STEAM_LOGIN_ERRORS[code] as string)
    : null
}

export function isFaceitUnlinkedError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    (error as { status?: unknown }).status === 409
  )
}
