import { defineStore } from 'pinia'
import { ApiError } from '../../../../packages/api-client'
import type { Inventory } from '../../../../packages/types'
import { describeFailure, type InventoryFailure } from '../utils/inventory'

// Matches the backend's default cache lifetime.
const STALE_AFTER_MS = 15 * 60_000
const SLOW_AFTER_MS = 6000

/**
 * The signed-in account's Steam inventory, held in memory only.
 *
 * Everything is dropped the moment the account changes or signs out, and an
 * answer that belongs to an earlier session is ignored.
 */
export const useInventory = defineStore('inventory', () => {
  const session = useCompanion()
  const data = shallowRef<Inventory | null>(null)
  const loading = ref(false)
  const slow = ref(false)
  const failure = ref<InventoryFailure | null>(null)
  // Epoch milliseconds before which the server would refuse a refresh.
  const refreshAt = ref(0)
  let generation = 0
  let task: Promise<boolean> | null = null
  let slowTimer: ReturnType<typeof setTimeout> | undefined

  function reset() {
    generation += 1
    task = null
    clearTimeout(slowTimer)
    data.value = null
    loading.value = false
    slow.value = false
    failure.value = null
    refreshAt.value = 0
  }
  watch(() => session.profile?.steamId, reset, { flush: 'sync' })

  function waitFor(seconds: number | null | undefined) {
    refreshAt.value = seconds ? Date.now() + seconds * 1000 : 0
  }

  /**
   * One inventory request. Resolves true only when this generation's fresh
   * answer was applied without a failure attached, so callers (pull-to-
   * refresh) can tell a real update from a cooldown refusal or a stale
   * failure kept on screen.
   */
  async function request(method: 'GET' | 'POST'): Promise<boolean> {
    const own = generation
    const isCurrent = () => own === generation
    loading.value = true
    slowTimer = setTimeout(() => (slow.value = true), SLOW_AFTER_MS)
    try {
      const path = '/v1/me/inventory' + (method === 'POST' ? '/refresh' : '')
      const result = await session.inventoryApi<Inventory>(path, method)
      if (!isCurrent()) return false
      if (result?.steamId !== session.profile?.steamId || !Array.isArray(result?.items)) {
        failure.value = describeFailure('unknown')
        return false
      }
      data.value = result
      failure.value = result.lastError ? describeFailure(result.lastError.code) : null
      waitFor(result.refreshAvailableIn)
      return !result.lastError
    } catch (error) {
      if (!isCurrent()) return false
      const known = error instanceof ApiError && error.status !== 0
      if (known) waitFor(error.retryAfter)
      // Not a problem worth a warning while there is data to look at, but
      // the refresh was refused: report it as not updated.
      if (known && error.code === 'refresh_cooldown' && data.value) return false
      failure.value = describeFailure(known ? error.code || 'unknown' : 'network')
      return false
    } finally {
      if (isCurrent()) {
        clearTimeout(slowTimer)
        loading.value = false
        slow.value = false
      }
    }
  }

  function run(work: () => Promise<boolean>): Promise<boolean> {
    if (task) return task
    const own = work().finally(() => {
      if (task === own) task = null
    })
    task = own
    return own
  }

  /** First load, or a background refresh when the shown data has aged. */
  function open(): Promise<boolean> {
    if (!session.profile) return Promise.resolve(false)
    return run(async () => {
      const own = generation
      let updated = true
      if (!data.value) updated = await request('GET')
      if (own !== generation || !data.value || Date.now() < refreshAt.value) return updated
      const age = Date.now() - Date.parse(data.value.syncedAt)
      if (data.value.stale || age > STALE_AFTER_MS) return request('POST')
      return updated
    })
  }

  /**
   * Explicit refresh (pull-to-refresh): joins any request already running,
   * refuses early during the server cooldown, and reports whether fresh
   * data actually landed.
   */
  function refresh(): Promise<boolean> {
    if (!session.profile || Date.now() < refreshAt.value) return Promise.resolve(false)
    return run(() => request(data.value ? 'POST' : 'GET'))
  }

  return { data, loading, slow, failure, refreshAt, open, refresh }
})
