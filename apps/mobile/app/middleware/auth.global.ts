import { isProtectedRoutePath, isWelcomePath } from '../utils/session'

export default defineNuxtRouteMiddleware(async (to) => {
  const store = useCompanion()
  store.initTheme()

  // Public static routes and Nuxt's own fallback routes are not app pages.
  // Only known app routes (and /welcome) participate in the session gate.
  if (!isProtectedRoutePath(to.path) && !isWelcomePath(to.path)) return

  if (store.authStatus === 'checking' || !store.sessionChecked) {
    await store.ensureSession()
  }

  if (isWelcomePath(to.path)) {
    // Authenticated users go straight to Dashboard; anonymous/error stay on
    // the Steam sign-in screen without another redundant /v1/me request.
    if (store.authStatus === 'authenticated' && store.profile) {
      return navigateTo('/', { replace: true })
    }
    return
  }

  // Protected route: only a server-verified session may render the page.
  // On network/server check failure, allow the route shell to render its
  // dedicated session error + Retry screen (never fake data, never welcome).
  if (store.authStatus === 'anonymous') {
    return navigateTo('/welcome', { replace: true })
  }
})
