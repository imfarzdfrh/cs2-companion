import { defineStore } from 'pinia'
import { ApiError, createApi } from '../../../../packages/api-client'
import type { Profile, Stats, Match, CatalogItem, Notice } from '../../../../packages/types'

export const useCompanion = defineStore('companion', () => {
  const config = useRuntimeConfig()
  const profile = ref<Profile | null>(null)
  const demo = ref(false)
  const ready = ref(false)
  const theme = ref('dark')
  const favorites = ref<string[]>([])
  const toast = ref('')
  const search = ref('')
  const connectionIssue = ref(false)
  const loggingOut = ref(false)
  // True only after a logout request whose outcome is unknown (network
  // failure / timeout / server error): the server may already have revoked
  // the session, so the UI must not claim either signed-in or signed-out.
  const sessionUncertain = ref(false)

  // Session epoch (F-01/F-02): bumped on every session-scope transition
  // (logout, 401 invalidation, demo start, Steam login start). Any async
  // work captured under an older epoch — profile refreshes, favorites
  // hydration, queued/in-flight favorite toggles — discards its result
  // instead of mutating the new session's state.
  let sessionEpoch = 0
  // In-flight server-favorites hydration for the current session, if any.
  // Toggles completing during hydration record their desired presence in
  // hydrationDeltas so the arriving server snapshot merges with them
  // (F-03) instead of discarding one side.
  let favoritesHydration: Promise<void> | null = null
  const hydrationDeltas = new Map<string, boolean>()
  let toastTimer: ReturnType<typeof setTimeout> | undefined
  const pendingFavoriteToggles = new Map<string, Promise<void>>()

  function invalidateSessionScopedWork() {
    sessionEpoch += 1
    pendingFavoriteToggles.clear()
    favoritesHydration = null
    hydrationDeltas.clear()
  }

  function invalidateSessionState() {
    invalidateSessionScopedWork()
    sessionUncertain.value = false
    profile.value = null
    favorites.value = []
    connectionIssue.value = false
    removeStorage('cs2-demo')
    removeStorage('cs2-favorites')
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

  const api = createApi(config.public.apiBase, () => profile.value?.csrf || '', 15000, handleUnauthorized)
  const bootstrapApi = createApi(config.public.apiBase, () => profile.value?.csrf || '', 4500, handleUnauthorized)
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
  }

  async function refreshProfile() {
    // F-01: capture the session epoch before awaiting. If logout, demo
    // start or another session transition happens while /v1/me is in
    // flight, the late response belongs to the old session and must not
    // resurrect its profile over the cleared/demo state.
    const epoch = sessionEpoch
    const wasDemo = demo.value
    const result = await api<Profile>('/v1/me')
    if (epoch !== sessionEpoch || wasDemo !== demo.value) return profile.value
    profile.value = result
    connectionIssue.value = false
    // A successful round-trip reconciles any uncertain sign-out state:
    // the server just confirmed this session is valid.
    sessionUncertain.value = false
    return profile.value
  }

  function init(skipSession = false): Promise<void> {
    if (ready.value) return Promise.resolve()
    if (initTask) return initTask

    initTask = (async () => {
      try {
        const savedTheme = readStorage('cs2-theme')
        theme.value = ['system', 'dark', 'light'].includes(savedTheme || '')
          ? savedTheme!
          : 'dark'
        themeMedia = window.matchMedia('(prefers-color-scheme: dark)')
        themeMedia.addEventListener('change', applyTheme)
        applyTheme()

        demo.value = readStorage('cs2-demo') === 'true'

        // Demo mode is local by design: never wait for a backend request to show sample screens.
        if (demo.value || skipSession) {
          profile.value = null
          if (demo.value) {
            restoreDemoFavorites()
          } else {
            // Keep the welcome screen instant; verify backend reachability in the background.
            // Ignore late callbacks once a session or demo has been established (F-02).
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

        try {
          const epoch = sessionEpoch
          const session = await bootstrapApi<Profile>('/v1/me')
          // F-02: a demo/session transition during bootstrap supersedes this
          // response; never install it over the newer state.
          if (epoch !== sessionEpoch || demo.value) return
          profile.value = session
          connectionIssue.value = false
          sessionUncertain.value = false
          // Favorites are secondary data; do not delay the first screen for them.
          // F-03: hydration merges the server snapshot with any local toggles
          // that completed while it was in flight (recorded as deltas), so
          // neither server-side favorites nor newer local actions are lost.
          const hydration: Promise<void> = api<string[]>('/v1/favorites')
            .then((items) => {
              if (epoch !== sessionEpoch || demo.value || !profile.value) return
              const merged = Array.from(new Set(items))
              for (const [id, present] of hydrationDeltas) {
                const index = merged.indexOf(id)
                if (present && index === -1) merged.push(id)
                if (!present && index !== -1) merged.splice(index, 1)
              }
              hydrationDeltas.clear()
              favorites.value = merged
            })
            .catch(() => {
              // A favorites failure must not block the dashboard; local
              // toggles already applied stay as they are.
              if (epoch === sessionEpoch) hydrationDeltas.clear()
            })
          favoritesHydration = hydration
          void hydration.finally(() => {
            if (favoritesHydration === hydration) favoritesHydration = null
          })
        } catch (error) {
          profile.value = null
          favorites.value = []
          favoritesHydration = null
          hydrationDeltas.clear()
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
    // F-02: leaving for Steam also isolates any older session's pending work.
    invalidateSessionScopedWork()
    sessionUncertain.value = false
    demo.value = false
    removeStorage('cs2-demo')
  }

  function startDemo() {
    // F-02: entering demo starts a new epoch; real-session requests and
    // queued favorite toggles from before the transition are discarded.
    invalidateSessionScopedWork()
    sessionUncertain.value = false
    demo.value = true
    profile.value = null
    connectionIssue.value = false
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
    try {
      await api('/v1/auth/logout', 'POST')
      // Confirmed revocation: the server deleted the session and the cookie.
      invalidateSessionState()
      demo.value = false
      message('Signed out.')
      void navigateTo('/welcome')
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        // Session was already invalid server-side; handleUnauthorized has
        // already cleared local state and redirected. Nothing to claim.
        return
      }
      if (error instanceof ApiError && error.status === 403) {
        // F-07 (known outcome): a 403 is a definitive pre-revocation
        // rejection — the server did not end the session, so it is known
        // to still be active. No uncertainty is recorded.
        sessionUncertain.value = false
        message(
          'Could not sign out: security token rejected. Your session is still active. Try again.'
        )
      } else {
        // F-07 (unknown outcome): network failure, timeout or server error
        // after the request was sent. The server may already have revoked
        // the session — claiming "still active" would be a lie, and
        // claiming "signed out" would be equally unproven. Keep local
        // state untouched, record the uncertainty (persistent inline
        // notice in the profile), and let the user retry: a confirmed
        // retry or a successful profile refresh reconciles the state.
        sessionUncertain.value = true
        message(
          'Could not confirm sign-out: the server response was unavailable. ' +
            'Your session status is unknown; you are still shown as signed in on this device. Try again.'
        )
      }
    } finally {
      loggingOut.value = false
    }
  }

  async function toggleFavorite(id: string) {
    // Serialize mutations per item within one session epoch (F-02): the
    // epoch is captured synchronously at call time, so a toggle queued or
    // in flight across a logout/demo transition can neither execute
    // against the new context nor apply its local effect there.
    const epoch = sessionEpoch
    const previous = pendingFavoriteToggles.get(id) ?? Promise.resolve()
    const task = previous
      .then(async () => {
        if (epoch !== sessionEpoch) return
        const wasDemo = demo.value
        const exists = favorites.value.includes(id)
        // Apply the DESIRED presence after the request, not a blind flip:
        // hydration may legitimately change the list underneath us (F-03).
        const desired = !exists
        if (!wasDemo) {
          await api('/v1/favorites/' + encodeURIComponent(id), exists ? 'DELETE' : 'PUT')
        }
        if (epoch !== sessionEpoch || wasDemo !== demo.value) return
        if (!wasDemo && !profile.value) return
        const current = favorites.value.includes(id)
        favorites.value = desired
          ? current
            ? favorites.value
            : [...favorites.value, id]
          : favorites.value.filter((item) => item !== id)
        if (wasDemo) {
          writeStorage('cs2-favorites', JSON.stringify(favorites.value))
        } else if (favoritesHydration) {
          // Server snapshot still in flight: remember the desired presence
          // so hydration merges this toggle with the server list (F-03).
          hydrationDeltas.set(id, desired)
        }
      })
      .catch((error) => {
        // Discarded cross-session work stays silent in the new session.
        if (epoch !== sessionEpoch) return
        // 401 was already reported by the centralized session handler.
        if (error instanceof ApiError && error.status === 401) return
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
    demo,
    ready,
    theme,
    favorites,
    toast,
    search,
    connectionIssue,
    loggingOut,
    sessionUncertain,
    api,
    message,
    init,
    refreshProfile,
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
