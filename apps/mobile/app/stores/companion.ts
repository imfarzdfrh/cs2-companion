import { defineStore } from 'pinia'
import { ApiError, createApi } from '../../../../packages/api-client'
import type { Profile, Stats, Match, CatalogItem, Notice } from '../../../../packages/types'
import type { AuthStatus } from '../utils/session'

export const useCompanion = defineStore('companion', () => {
  const config = useRuntimeConfig()
  const apiBase = String(config.public.apiBase)

  // Single source of truth for identity: a server-verified /v1/me response.
  // localStorage never authenticates anyone; only a theme preference is kept there.
  const authStatus = ref<AuthStatus>('checking')
  const authError = ref('')
  const sessionChecked = ref(false)
  const profile = ref<Profile | null>(null)
  const theme = ref('dark')
  const favorites = ref<string[]>([])
  const favoritesReady = ref(false)
  const toast = ref('')
  const loggingOut = ref(false)
  // True only after a logout request whose outcome is unknown (network
  // failure / timeout / server error): the server may already have revoked
  // the session, so the UI must not claim either signed-in or signed-out.
  // Cleared on any session reset and reconciled only by a validation
  // request initiated after the uncertain outcome was recorded (see
  // uncertainGeneration below).
  const sessionUncertain = ref(false)
  // Bumped every time an uncertain logout outcome is recorded. A profile
  // refresh may reconcile sessionUncertain only if the generation captured
  // when it started still matches: a refresh initiated BEFORE the logout
  // attempt cannot prove anything about a revocation that may have
  // happened server-side afterwards, however late its success arrives.
  let uncertainGeneration = 0

  // Every queued action and response belongs to the session that issued it.
  let sessionEpoch = 0
  let sessionCheckSeq = 0
  let sessionCheckTask: Promise<AuthStatus> | null = null
  let favoritesHydration: Promise<boolean> | null = null
  let toastTimer: ReturnType<typeof setTimeout> | undefined
  let themeInitialized = false
  let themeMedia: MediaQueryList | null = null
  const pendingFavoriteToggles = new Map<string, Promise<void>>()

  function clearLocalSessionData() {
    sessionEpoch += 1
    pendingFavoriteToggles.clear()
    favoritesHydration = null
    favoritesReady.value = false
    loggingOut.value = false
    sessionUncertain.value = false
    favorites.value = []
    profile.value = null
  }

  // Centralized mid-session 401 handling for authenticated data requests: an
  // expired session clears private state and returns to Welcome exactly once.
  // 403 (CSRF) never reaches this path, and startup /v1/me uses checkClient so a
  // fresh visitor's 401 is handled quietly as `anonymous` without a toast.
  function handleUnauthorized() {
    if (authStatus.value !== 'authenticated' || !profile.value) return
    clearLocalSessionData()
    authStatus.value = 'anonymous'
    authError.value = ''
    sessionChecked.value = true
    message('Your session expired. Please sign in again.')
    void navigateTo('/welcome', { replace: true })
  }

  // A 401 from an earlier session must not expire a newer one.
  function sessionApi(timeout: number) {
    const request = createApi(apiBase, () => profile.value?.csrf || '', timeout)
    return async function <T>(path: string, method = 'GET', body?: unknown): Promise<T> {
      const epoch = sessionEpoch
      try {
        return await request<T>(path, method, body)
      } catch (error) {
        if (epoch === sessionEpoch && error instanceof ApiError && error.status === 401) {
          handleUnauthorized()
        }
        throw error
      }
    }
  }

  const api = sessionApi(15000)
  const checkClient = createApi(apiBase, () => profile.value?.csrf || '', 10000)

  function isValidSessionPayload(value: unknown): value is Profile {
    if (!value || typeof value !== 'object') return false
    const candidate = value as Partial<Profile>
    return (
      typeof candidate.steamId === 'string' &&
      candidate.steamId.length > 0 &&
      typeof candidate.csrf === 'string' &&
      candidate.csrf.length > 0
    )
  }

  function setProfileSession(session: Profile) {
    const identityChanged =
      !profile.value || profile.value.steamId !== session.steamId || !sessionChecked.value
    if (identityChanged) {
      // Different (or newly confirmed) identity: fence off any previous work.
      sessionEpoch += 1
      pendingFavoriteToggles.clear()
      favoritesHydration = null
      favorites.value = []
      favoritesReady.value = false
      sessionUncertain.value = false
    }
    profile.value = session
    authStatus.value = 'authenticated'
    authError.value = ''
    sessionChecked.value = true
  }

  // Coalesced session validation against the real server. Never trusts browser storage.
  function ensureSession(force = false): Promise<AuthStatus> {
    if (!force && sessionChecked.value && authStatus.value !== 'checking') {
      return Promise.resolve(authStatus.value)
    }
    if (sessionCheckTask) return sessionCheckTask

    const epoch = sessionEpoch
    const seq = ++sessionCheckSeq
    authStatus.value = 'checking'
    authError.value = ''

    const task = (async (): Promise<AuthStatus> => {
      try {
        const session = await checkClient<Profile>('/v1/me')
        if (epoch !== sessionEpoch || seq !== sessionCheckSeq) return authStatus.value
        if (!isValidSessionPayload(session)) {
          throw new ApiError(200, 'The server returned an invalid session response')
        }
        setProfileSession(session)
        void hydrateFavorites()
        return 'authenticated'
      } catch (error) {
        if (epoch !== sessionEpoch || seq !== sessionCheckSeq) return authStatus.value
        clearLocalSessionData()
        sessionChecked.value = true
        if (error instanceof ApiError && error.status === 401) {
          authStatus.value = 'anonymous'
          authError.value = ''
          return 'anonymous'
        }
        authStatus.value = 'error'
        authError.value =
          error instanceof Error && error.message
            ? error.message
            : 'Could not reach the server. Please check your connection.'
        return 'error'
      } finally {
        if (sessionCheckSeq === seq) sessionCheckTask = null
      }
    })()

    sessionCheckTask = task
    return task
  }

  async function retrySession(): Promise<AuthStatus> {
    const result = await ensureSession(true)
    if (result === 'anonymous') {
      await navigateTo('/welcome', { replace: true })
    }
    return result
  }

  function readStorage(key: string): string | null {
    try {
      return localStorage.getItem(key)
    } catch {
      return null
    }
  }

  function writeStorage(key: string, value: string) {
    try {
      localStorage.setItem(key, value)
    } catch {
      message('Browser storage is unavailable. Some preferences may not persist.')
    }
  }

  function message(value: string) {
    toast.value = value
    // Single active timer: a newer message replaces the previous schedule so
    // overlapping toasts can never clear each other early or linger.
    if (toastTimer) clearTimeout(toastTimer)
    toastTimer = setTimeout(() => {
      if (toast.value === value) toast.value = ''
    }, 4000)
  }

  function applyTheme() {
    if (typeof document === 'undefined') return
    const prefersDark = themeMedia?.matches ?? true
    const dark = theme.value === 'dark' || (theme.value === 'system' && prefersDark)
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
  }

  function initTheme() {
    if (typeof window === 'undefined') return
    if (!themeInitialized) {
      themeInitialized = true
      const saved = readStorage('cs2-theme')
      theme.value = saved && ['system', 'dark', 'light'].includes(saved) ? saved : 'dark'
      themeMedia = window.matchMedia('(prefers-color-scheme: dark)')
      themeMedia.addEventListener('change', applyTheme)
    }
    applyTheme()
  }

  function setTheme(value: string) {
    if (!['system', 'dark', 'light'].includes(value)) return
    theme.value = value
    writeStorage('cs2-theme', value)
    applyTheme()
  }

  // Deduplicate hydration across items and never guess membership after a failed GET.
  function hydrateFavorites(): Promise<boolean> {
    if (favoritesReady.value) return Promise.resolve(true)
    if (favoritesHydration) return favoritesHydration
    if (authStatus.value !== 'authenticated' || !profile.value) return Promise.resolve(false)
    const epoch = sessionEpoch
    const task = api<string[]>('/v1/favorites')
      .then((items) => {
        if (epoch !== sessionEpoch || authStatus.value !== 'authenticated' || !profile.value) {
          return false
        }
        if (!Array.isArray(items) || !items.every((item) => typeof item === 'string')) return false
        favorites.value = Array.from(new Set(items))
        favoritesReady.value = true
        return true
      })
      .catch(() => false)
      .finally(() => {
        if (favoritesHydration === task) favoritesHydration = null
      })
    favoritesHydration = task
    return task
  }

  async function refreshProfile(): Promise<Profile | null> {
    if (authStatus.value !== 'authenticated' || !profile.value) return null
    const epoch = sessionEpoch
    const uncertainAtStart = uncertainGeneration
    const result = await api<Profile>('/v1/me')
    if (epoch !== sessionEpoch || authStatus.value !== 'authenticated' || !profile.value) {
      return null
    }
    if (result.steamId !== profile.value.steamId) {
      setProfileSession(result)
      void hydrateFavorites()
      return profile.value
    }
    profile.value = result
    // Reconcile an uncertain sign-out state only when this validation was
    // initiated AFTER that outcome was recorded (same generation). A
    // refresh started before a failed logout may succeed late with a
    // pre-revocation snapshot; clearing the uncertainty from it would
    // falsely claim the session is known-valid again.
    if (uncertainAtStart === uncertainGeneration) sessionUncertain.value = false
    return profile.value
  }

  function init(): Promise<AuthStatus> {
    initTheme()
    return ensureSession()
  }

  function beginSteamLogin() {
    // A full-page redirect to Steam is starting: fence off any queued client
    // work from an older session before the browser leaves the app.
    clearLocalSessionData()
    authStatus.value = 'anonymous'
    sessionChecked.value = true
  }

  async function logout() {
    if (loggingOut.value) return
    if (!profile.value || authStatus.value !== 'authenticated') {
      clearLocalSessionData()
      authStatus.value = 'anonymous'
      authError.value = ''
      sessionChecked.value = true
      message('Signed out.')
      void navigateTo('/welcome', { replace: true })
      return
    }
    loggingOut.value = true
    const epoch = sessionEpoch
    try {
      await api('/v1/auth/logout', 'POST')
      if (epoch !== sessionEpoch) return
      // Confirmed revocation: the server deleted the session and cleared cookie.
      clearLocalSessionData()
      authStatus.value = 'anonymous'
      authError.value = ''
      sessionChecked.value = true
      message('Signed out.')
      void navigateTo('/welcome', { replace: true })
    } catch (error) {
      if (epoch !== sessionEpoch) return
      if (error instanceof ApiError && error.status === 401) {
        // Session was already invalid server-side; handleUnauthorized cleared it.
        return
      }
      if (error instanceof ApiError && error.status === 403) {
        // Known outcome: a 403 is a definitive pre-revocation rejection,
        // so the session is known to still be active. No uncertainty.
        sessionUncertain.value = false
        message(
          'Could not confirm sign-out: the server rejected the security token. ' +
            'Revocation was not confirmed; your session is still active. Retry sign-out.'
        )
      } else {
        // Unknown outcome (network failure, timeout or server error after
        // the request was sent): the server may already have revoked the
        // session. Claiming either "still active" or "signed out" would
        // be unproven — record the uncertainty (persistent inline notice
        // in the profile) and keep local state untouched for an explicit
        // retry, which either confirms revocation or reconciles it via
        // a successful profile refresh. Bumping the generation fences off
        // any validation requested before this outcome was known.
        uncertainGeneration += 1
        sessionUncertain.value = true
        message(
          'Could not confirm sign-out because the server response was unavailable. ' +
            'Your session status is unknown; retry sign-out.'
        )
      }
    } finally {
      if (epoch === sessionEpoch) loggingOut.value = false
    }
  }

  async function toggleFavorite(id: string) {
    // Capture identity at enqueue time, not when a previous mutation finishes.
    const generation = sessionEpoch
    const isCurrent = () =>
      generation === sessionEpoch && authStatus.value === 'authenticated' && !!profile.value
    if (!isCurrent() || loggingOut.value) return
    const previous = pendingFavoriteToggles.get(id) ?? Promise.resolve()
    const task = previous
      .then(async () => {
        if (!isCurrent() || loggingOut.value) return
        const hydrated = await hydrateFavorites()
        if (!isCurrent() || loggingOut.value) return
        if (!hydrated) {
          message('Could not load favorites. Try again before changing a favorite.')
          return
        }
        const exists = favorites.value.includes(id)
        await api('/v1/favorites/' + encodeURIComponent(id), exists ? 'DELETE' : 'PUT')
        if (!isCurrent()) return
        favorites.value = exists
          ? favorites.value.filter((item) => item !== id)
          : [...favorites.value, id]
      })
      .catch((error) => {
        if (!isCurrent() || (error instanceof ApiError && error.status === 401)) return
        message((error as Error).message || 'Could not update favorite')
      })
    pendingFavoriteToggles.set(id, task)
    await task
    if (pendingFavoriteToggles.get(id) === task) pendingFavoriteToggles.delete(id)
  }

  async function stats(): Promise<Stats> {
    return api<Stats>('/v1/stats')
  }

  async function matches(offset = 0): Promise<Match[]> {
    const response = await api<{ items: Match[] }>('/v1/matches?offset=' + offset)
    return Array.isArray(response?.items) ? response.items : []
  }

  async function catalog(): Promise<CatalogItem[]> {
    const response = await api<{ items: CatalogItem[] }>('/v1/catalog')
    return Array.isArray(response?.items) ? response.items : []
  }

  async function notifications(): Promise<Notice[]> {
    return api<Notice[]>('/v1/notifications')
  }

  /**
   * Toast a failed request. An expired session is skipped: `api` has already
   * said so and left the page, and that message must not be replaced.
   */
  function messageError(error: unknown, fallback: string) {
    if (error instanceof ApiError && error.status === 401) return
    message((error as Error)?.message || fallback)
  }

  // FACEIT unlink lives here, not in the Profile page, so a request that is
  // still in flight survives leaving the page and cannot be sent twice.
  const unlinkingSteamId = ref('')
  let unlinkTask: { epoch: number; done: Promise<boolean> } | null = null
  // Keyed by account, so it never disables another account's controls.
  const faceitUnlinking = computed(
    () => !!unlinkingSteamId.value && unlinkingSteamId.value === profile.value?.steamId
  )

  /**
   * Resolves true once the server confirmed the unlink for the session that
   * asked, and false when that session ended or changed first (an expired
   * session is handled by `api`). Rejects when the request itself fails.
   */
  function unlinkFaceit(): Promise<boolean> {
    if (authStatus.value !== 'authenticated' || !profile.value) return Promise.resolve(false)
    const epoch = sessionEpoch
    if (unlinkTask?.epoch === epoch) return unlinkTask.done
    unlinkingSteamId.value = profile.value.steamId
    const done = (async () => {
      try {
        await api('/v1/accounts/faceit', 'DELETE')
        if (epoch !== sessionEpoch || !profile.value) return false
        // Confirmed by the server: show it even if revalidation fails.
        profile.value = { ...profile.value, faceitId: null }
        // Revalidate before Connect is enabled again, so this older response
        // cannot arrive after a newer link and overwrite it.
        await refreshProfile().catch(() => null)
        return epoch === sessionEpoch
      } catch (error) {
        const expired = error instanceof ApiError && error.status === 401
        if (expired || epoch !== sessionEpoch) return false
        throw error
      } finally {
        if (unlinkTask?.epoch === epoch) {
          unlinkTask = null
          unlinkingSteamId.value = ''
        }
      }
    })()
    unlinkTask = { epoch, done }
    return done
  }

  return {
    authStatus,
    authError,
    sessionChecked,
    profile,
    theme,
    favorites,
    favoritesReady,
    toast,
    loggingOut,
    sessionUncertain,
    api,
    message,
    initTheme,
    init,
    ensureSession,
    retrySession,
    refreshProfile,
    setTheme,
    beginSteamLogin,
    logout,
    toggleFavorite,
    stats,
    matches,
    catalog,
    notifications,
    faceitUnlinking,
    unlinkFaceit,
    messageError,
  }
})
