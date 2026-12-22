import { defineStore } from 'pinia'
import { ApiError, createApi } from '../../../../packages/api-client'
import type { Profile, Stats, Match, CatalogItem, Notice } from '../../../../packages/types'
import {
  PROFILE_RETRY_BACKOFF_MS,
  PROFILE_SYNC_INTERVAL_MS,
  normalizeDisplayName,
  profileSyncDue,
} from '../utils/profile'

export const useCompanion = defineStore('companion', () => {
  const config = useRuntimeConfig()
  // Single shared source of authenticated identity (Steam persona name,
  // avatar, SteamID64) for every screen: Dashboard, Header, Profile, ...
  const profile = ref<Profile | null>(null)
  const demo = ref(false)
  const ready = ref(false)
  const theme = ref('dark')
  const favorites = ref<string[]>([])
  const toast = ref('')
  const search = ref('')
  const connectionIssue = ref(false)
  const loggingOut = ref(false)
  const favoritesReady = ref(false)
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
  // Steam profile synchronization state. The stored profile name is kept
  // visible while a refresh runs or fails; a missing name shows a skeleton
  // while syncing and an explicit error with retry when it cannot be loaded.
  const profileSyncing = ref(false)
  const profileError = ref('')
  let lastProfileSync = 0
  // Last automatic attempt that FAILED. Automatic syncs respect a short
  // backoff so repeated focus/visibility events cannot hammer the Steam API;
  // the explicit retry action always bypasses it (force=true).
  let lastProfileFailure = 0

  // Every queued action and response belongs to the session that issued it.
  let sessionEpoch = 0
  let favoritesHydration: Promise<boolean> | null = null
  let profileSyncTask: Promise<Profile | null> | null = null
  let toastTimer: ReturnType<typeof setTimeout> | undefined
  const pendingFavoriteToggles = new Map<string, Promise<void>>()

  function resetSession() {
    sessionEpoch += 1
    pendingFavoriteToggles.clear()
    favoritesHydration = null
    profileSyncTask = null
    favoritesReady.value = false
    loggingOut.value = false
    sessionUncertain.value = false
    profile.value = null
    profileSyncing.value = false
    profileError.value = ''
    lastProfileSync = 0
    lastProfileFailure = 0
    favorites.value = []
    connectionIssue.value = false
  }

  function invalidateSessionState() {
    resetSession()
    removeStorage('cs2-demo')
    removeStorage('cs2-favorites')
    // Identity lives only in memory: after sign-out the previous account's
    // name/avatar/SteamID are gone and the next account starts from scratch.
  }

  // Centralized 401 handling for authenticated requests: an expired session
  // must clear private state and return to Welcome exactly once. 403 never
  // reaches this path, demo mode is never enabled here, and the guard on
  // profile.value prevents redirect loops from repeated 401s.
  function handleUnauthorized() {
    if (demo.value || !profile.value) return
    invalidateSessionState()
    message('Your session expired. Please sign in again.')
    void navigateTo('/welcome', { replace: true })
  }

  // A 401 from an earlier session must not expire a later one.
  function sessionApi(timeout: number) {
    const request = createApi(config.public.apiBase, () => profile.value?.csrf || '', timeout)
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
  const bootstrapApi = sessionApi(4500)
  // Steam profile refreshes may wait on the backend's 10s provider timeout.
  const profileApi = sessionApi(16000)
  let initTask: Promise<void> | null = null
  let themeMedia: MediaQueryList | null = null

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

  function removeStorage(key: string) {
    try {
      localStorage.removeItem(key)
    } catch {
      // Continue signing out locally even when browser storage is restricted.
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

  function setTheme(value: string) {
    if (!['system', 'dark', 'light'].includes(value)) return
    theme.value = value
    writeStorage('cs2-theme', value)
    applyTheme()
  }

  function restoreDemoFavorites() {
    try {
      const saved: unknown = JSON.parse(readStorage('cs2-favorites') || '[]')
      favorites.value = Array.isArray(saved)
        ? saved.filter((item): item is string => typeof item === 'string')
        : []
    } catch {
      favorites.value = []
    }
    favoritesReady.value = true
  }

  // Deduplicate hydration across items and never guess membership after a failed GET.
  function hydrateFavorites(): Promise<boolean> {
    if (favoritesReady.value) return Promise.resolve(true)
    if (favoritesHydration) return favoritesHydration
    if (demo.value || !profile.value) return Promise.resolve(false)
    const epoch = sessionEpoch
    const task = api<string[]>('/v1/favorites')
      .then((items) => {
        if (epoch !== sessionEpoch || demo.value || !profile.value) return false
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

  // Real Steam persona name of the authenticated account ('' when unknown).
  // Never a fabricated placeholder and never a demo identity: every screen
  // reads this one shared source.
  const displayName = computed(() => normalizeDisplayName(profile.value?.nickname))

  // No stored name yet and a Steam refresh is pending / possible.
  const profileNameFailed = computed(
    () => !!profile.value && !displayName.value && !profileSyncing.value && !!profileError.value
  )
  const profileNameLoading = computed(
    () => !!profile.value && !displayName.value && !profileNameFailed.value
  )

  // Whether the stored profile has a real Steam persona name.
  const profileAvailable = computed(
    () => !!profile.value && (profile.value.profileAvailable ?? !!displayName.value)
  )

  async function refreshProfile() {
    if (demo.value || !profile.value) return null
    const epoch = sessionEpoch
    const uncertainAtStart = uncertainGeneration
    const result = await api<Profile>('/v1/me')
    if (epoch !== sessionEpoch || !profile.value) return null
    // Never overwrite the visible identity with a response for another
    // Steam account (e.g. an account switch committed between requests).
    if (result.steamId && profile.value.steamId && result.steamId !== profile.value.steamId) {
      return null
    }
    profile.value = {
      ...result,
      profileAvailable: result.profileAvailable ?? !!normalizeDisplayName(result.nickname),
    }
    if (normalizeDisplayName(result.nickname)) profileError.value = ''
    connectionIssue.value = false
    // Reconcile an uncertain sign-out state only when this validation was
    // initiated AFTER that outcome was recorded (same generation). A
    // refresh started before a failed logout may succeed late with a
    // pre-revocation snapshot; clearing the uncertainty from it would
    // falsely claim the session is known-valid again.
    if (uncertainAtStart === uncertainGeneration) sessionUncertain.value = false
    return profile.value
  }

  /**
   * Synchronize the Steam persona name/avatar for the verified SteamID64.
   *
   * Called on session restore, app focus and explicit retry. A fresh
   * profile is skipped unless `force` is set. On success the shared profile
   * updates (so a Steam name change appears everywhere); on failure the last
   * valid profile is kept and `profileError` exposes the retry state.
   */
  async function syncProfile(force = false): Promise<Profile | null> {
    if (!profile.value) return null
    const current = profile.value
    const available =
      current.profileAvailable ?? !!normalizeDisplayName(current.nickname)
    const due =
      force ||
      !available ||
      profileSyncDue(
        current.profileSyncedAt ?? null,
        lastProfileSync,
        Date.now(),
        PROFILE_SYNC_INTERVAL_MS
      )
    if (!due) return profile.value
    if (profileSyncTask) return profileSyncTask
    // Back off automatic retries after a failure; explicit retries pass force.
    if (!force && lastProfileFailure && Date.now() - lastProfileFailure < PROFILE_RETRY_BACKOFF_MS) {
      return profile.value
    }
    const epoch = sessionEpoch
    const steamIdAtStart = current.steamId
    profileSyncing.value = true
    profileError.value = ''
    const task = (async (): Promise<Profile | null> => {
      try {
        const result = await profileApi<Profile>('/v1/me/profile/refresh', 'POST')
        if (epoch !== sessionEpoch || !profile.value) return null
        // A response for a different SteamID64 must never replace the current
        // identity (account switch race); keep the current profile instead.
        if (steamIdAtStart && result.steamId && result.steamId !== steamIdAtStart) return null
        profile.value = {
          ...result,
          profileAvailable: result.profileAvailable ?? !!normalizeDisplayName(result.nickname),
        }
        lastProfileSync = Date.now()
        lastProfileFailure = 0
        profileError.value = ''
        return profile.value
      } catch (error) {
        if (epoch !== sessionEpoch || !profile.value) return null
        // 401 is handled once by sessionApi (clears state, returns to welcome).
        if (error instanceof ApiError && error.status === 401) return null
        lastProfileFailure = Date.now()
        profileError.value =
          error instanceof ApiError && error.status !== 0
            ? 'Could not refresh your Steam profile. Try again.'
            : 'Steam profile unavailable. Check your connection and try again.'
        return null
      } finally {
        if (epoch === sessionEpoch) profileSyncing.value = false
      }
    })()
    profileSyncTask = task
    try {
      return await task
    } finally {
      if (profileSyncTask === task) profileSyncTask = null
    }
  }

  function init(skipSession = false): Promise<void> {
    if (ready.value) return Promise.resolve()
    if (initTask) return initTask

    initTask = (async () => {
      try {
        const savedTheme = readStorage('cs2-theme')
        theme.value = ['system', 'dark', 'light'].includes(savedTheme || '') ? savedTheme! : 'dark'
        themeMedia = window.matchMedia('(prefers-color-scheme: dark)')
        themeMedia.addEventListener('change', applyTheme)
        applyTheme()
        // Returning to the app re-checks the Steam profile if it is stale.
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible') void syncProfile()
        })

        demo.value = readStorage('cs2-demo') === 'true'

        // Demo mode is local by design: never wait for a backend request to show sample screens.
        if (demo.value || skipSession) {
          profile.value = null
          if (demo.value) {
            restoreDemoFavorites()
          } else {
            // Keep the welcome screen instant; verify backend reachability in the background.
            // Ignore late callbacks once a session or demo has been established.
            const epoch = sessionEpoch
            void bootstrapApi<{ status: string }>('/health')
              .then(() => {
                if (epoch === sessionEpoch && !profile.value && !demo.value)
                  connectionIssue.value = false
              })
              .catch(() => {
                if (epoch === sessionEpoch && !profile.value && !demo.value)
                  connectionIssue.value = true
              })
          }
          return
        }

        const epoch = sessionEpoch
        try {
          const session = await bootstrapApi<Profile>('/v1/me')
          if (epoch !== sessionEpoch || demo.value) return
          profile.value = {
            ...session,
            profileAvailable:
              session.profileAvailable ?? !!normalizeDisplayName(session.nickname),
          }
          connectionIssue.value = false
          // Favorites and the Steam name sync are secondary work; the stored
          // real name renders immediately and is refreshed only when needed.
          void hydrateFavorites()
          void syncProfile()
        } catch (error) {
          if (epoch !== sessionEpoch || demo.value) return
          profile.value = null
          favorites.value = []
          connectionIssue.value = !(error instanceof ApiError && error.status === 401)
        }
      } finally {
        ready.value = true
      }
    })()

    return initTask
  }

  function beginSteamLogin() {
    // A successful full-page Steam redirect must restore the real session, not a saved demo.
    resetSession()
    demo.value = false
    removeStorage('cs2-demo')
  }

  function startDemo() {
    resetSession()
    demo.value = true
    restoreDemoFavorites()
    writeStorage('cs2-demo', 'true')
    ready.value = true
    void navigateTo('/')
  }

  async function logout() {
    if (loggingOut.value) return
    if (demo.value || !profile.value) {
      // Demo or already-cleared state: local cleanup only, no server claim.
      invalidateSessionState()
      demo.value = false
      message('Signed out.')
      void navigateTo('/welcome')
      return
    }
    loggingOut.value = true
    const epoch = sessionEpoch
    try {
      await api('/v1/auth/logout', 'POST')
      if (epoch !== sessionEpoch) return
      // Confirmed revocation: the server deleted the session and the cookie.
      invalidateSessionState()
      demo.value = false
      message('Signed out.')
      void navigateTo('/welcome')
    } catch (error) {
      if (epoch !== sessionEpoch) return
      if (error instanceof ApiError && error.status === 401) {
        // Session was already invalid server-side; handleUnauthorized has
        // already cleared local state and redirected. Nothing to claim.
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
    const inDemo = demo.value
    const isCurrent = () =>
      generation === sessionEpoch && inDemo === demo.value && (inDemo || !!profile.value)
    if (!isCurrent() || loggingOut.value) return
    const previous = pendingFavoriteToggles.get(id) ?? Promise.resolve()
    const task = previous
      .then(async () => {
        if (!isCurrent() || loggingOut.value) return
        if (!inDemo) {
          const hydrated = await hydrateFavorites()
          if (!isCurrent() || loggingOut.value) return
          if (!hydrated) {
            message('Could not load favorites. Try again before changing a favorite.')
            return
          }
        }
        const exists = favorites.value.includes(id)
        if (!inDemo) {
          await api('/v1/favorites/' + encodeURIComponent(id), exists ? 'DELETE' : 'PUT')
        }
        if (!isCurrent()) return
        favorites.value = exists
          ? favorites.value.filter((item) => item !== id)
          : [...favorites.value, id]
        if (inDemo) writeStorage('cs2-favorites', JSON.stringify(favorites.value))
      })
      .catch((error) => {
        if (!isCurrent() || (error instanceof ApiError && error.status === 401)) return
        message((error as Error).message || 'Could not update favorite')
      })
    pendingFavoriteToggles.set(id, task)
    await task
    if (pendingFavoriteToggles.get(id) === task) pendingFavoriteToggles.delete(id)
  }

  const demoMatches: Match[] = [
    { id: 'demo-1', map: 'Dust II', result: 'Victory', score: '13 : 9', date: 1792317600 },
    { id: 'demo-2', map: 'Mirage', result: 'Defeat', score: '8 : 13', date: 1792231200 },
    { id: 'demo-3', map: 'Inferno', result: 'Victory', score: '13 : 11', date: 1792144800 },
    { id: 'demo-4', map: 'Ancient', result: 'Victory', score: '13 : 7', date: 1792058400 },
  ]

  const demoCatalog: CatalogItem[] = [
    {
      id: 'ak47-redline',
      name: 'AK-47 | Redline',
      weapon: 'Rifle',
      rarity: 'Skin',
      exterior: 'Not specified',
      image: '/skins/ak47-redline.png',
      owned: false,
      price: null,
    },
    {
      id: 'awp-asiimov',
      name: 'AWP | Asiimov',
      weapon: 'Sniper',
      rarity: 'Skin',
      exterior: 'Not specified',
      image: '/skins/awp-asiimov.png',
      owned: false,
      price: null,
    },
    {
      id: 'm4a1s-printstream',
      name: 'M4A1-S | Printstream',
      weapon: 'Rifle',
      rarity: 'Skin',
      exterior: 'Not specified',
      image: '/skins/m4a1s-printstream.png',
      owned: false,
      price: null,
    },
  ]

  async function stats(): Promise<Stats> {
    return demo.value
      ? {
          source: 'demo',
          kd: '1.24',
          winRate: '56',
          hs: '48',
          elo: 1842,
          level: 8,
          matches: '248',
          streak: '3',
        }
      : api<Stats>('/v1/stats')
  }

  async function matches(offset = 0): Promise<Match[]> {
    return demo.value
      ? offset
        ? []
        : demoMatches
      : (await api<{ items: Match[] }>('/v1/matches?offset=' + offset)).items
  }

  async function catalog() {
    return demo.value ? demoCatalog : (await api<{ items: CatalogItem[] }>('/v1/catalog')).items
  }

  async function notifications(): Promise<Notice[]> {
    return demo.value
      ? [
          {
            id: 1,
            title: 'Welcome to demo mode. These are sample notifications.',
            read: false,
            date: '2026-10-18T12:00:00Z',
          },
        ]
      : api<Notice[]>('/v1/notifications')
  }

  return {
    profile,
    profileSyncing,
    profileError,
    profileNameLoading,
    profileNameFailed,
    profileAvailable,
    displayName,
    demo,
    ready,
    theme,
    favorites,
    favoritesReady,
    toast,
    search,
    connectionIssue,
    loggingOut,
    sessionUncertain,
    api,
    message,
    init,
    refreshProfile,
    syncProfile,
    setTheme,
    startDemo,
    beginSteamLogin,
    logout,
    toggleFavorite,
    stats,
    matches,
    catalog,
    notifications,
    demoMatches,
  }
})
