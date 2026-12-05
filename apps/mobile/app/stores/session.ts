import { defineStore } from 'pinia'
import { Capacitor } from '@capacitor/core'
import { ApiError, createApi } from '../../../../packages/api-client'
import type { Preferences, Profile, Theme } from '../../../../packages/types'

type State = 'booting' | 'guest' | 'demo' | 'live' | 'offline'
function read(key: string) { try { return localStorage.getItem(key) } catch { return null } }
function write(key: string, value: string) { try { localStorage.setItem(key, value) } catch { /* optional demo persistence */ } }
function remove(key: string) { try { localStorage.removeItem(key) } catch { /* optional demo persistence */ } }

export const useSession = defineStore('session', () => {
  const state = ref<State>('booting')
  const profile = ref<Profile | null>(null)
  const issue = ref('')
  const theme = ref<Theme>('system')
  const native = Capacitor.isNativePlatform()
  let generation = 0

  const api = createApi('/api/v2', () => profile.value?.csrf ?? '', () => {
    if (state.value === 'live') {
      profile.value = null
      state.value = 'guest'
      issue.value = 'Your session expired. Sign in again.'
    }
  })
  function applyTheme() {
    if (typeof document === 'undefined') return
    const dark = theme.value === 'dark' || (theme.value === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  }
  function setTheme(value: Theme) {
    theme.value = value
    write('cs2-v2-theme', value)
    applyTheme()
  }
  function acceptProfile(value: Profile) {
    profile.value = value
    state.value = 'live'
    remove('cs2-v2-demo')
    setTheme(value.settings.theme)
  }
  async function bootstrap(forceLive = false) {
    const current = ++generation
    state.value = 'booting'
    issue.value = ''
    profile.value = null
    if (!forceLive && read('cs2-v2-demo') === 'true') {
      state.value = 'demo'
      return
    }
    if (native) {
      state.value = 'guest'
      return
    }
    try {
      const result = await api<{ user: Profile | null }>('/session', { timeoutMs: 5000 })
      if (current !== generation) return
      if (result.user) acceptProfile(result.user)
      else state.value = 'guest'
    } catch (error) {
      if (current !== generation) return
      state.value = 'offline'
      issue.value = (error as Error).message
    }
  }
  function startDemo() {
    generation++
    profile.value = null
    state.value = 'demo'
    issue.value = ''
    write('cs2-v2-demo', 'true')
  }
  function beginLogin() {
    if (native) return
    generation++
    remove('cs2-v2-demo')
    window.location.assign('/api/v2/auth/steam')
  }
  async function logout() {
    if (state.value === 'live') {
      try { await api('/auth/logout', { method: 'POST' }) }
      catch (error) {
        if (!(error instanceof ApiError && error.status === 401)) throw error
      }
    }
    generation++
    remove('cs2-v2-demo')
    profile.value = null
    state.value = 'guest'
    issue.value = ''
  }
  async function deleteAccount() {
    if (state.value !== 'live') throw new Error('Sign in first')
    await api('/account', { method: 'DELETE', body: { confirmation: 'DELETE' } })
    generation++
    profile.value = null
    state.value = 'guest'
    issue.value = ''
    remove('cs2-v2-demo')
  }
  async function savePreferences(value: Preferences) {
    if (state.value === 'live' && profile.value) {
      const settings = await api<Preferences>('/account/preferences', { method: 'PUT', body: value })
      if (profile.value) profile.value.settings = settings
    } else write('cs2-v2-preferences', JSON.stringify(value))
    setTheme(value.theme)
  }
  async function linkFaceit(link: boolean) {
    const result = await api<Profile>('/account/faceit', { method: link ? 'PUT' : 'DELETE' })
    if (state.value === 'live') acceptProfile(result)
  }
  function initTheme() {
    const saved = read('cs2-v2-theme')
    if (saved === 'system' || saved === 'light' || saved === 'dark') theme.value = saved
    applyTheme()
  }
  return { state, profile, issue, theme, native, api, bootstrap, startDemo, beginLogin, logout, deleteAccount, savePreferences, linkFaceit, initTheme, applyTheme }
})
