// Each reload owns its AbortController. Older responses can never overwrite newer data.
export function useResource<T>(loader: (signal: AbortSignal) => Promise<T>) {
  const data = shallowRef<T | null>(null)
  const pending = ref(true)
  const error = ref('')
  let generation = 0
  let controller: AbortController | undefined
  async function reload() {
    const current = ++generation
    controller?.abort()
    const active = new AbortController()
    controller = active
    pending.value = true
    error.value = ''
    try {
      const result = await loader(active.signal)
      if (current === generation) data.value = result
    } catch (cause) {
      if (current === generation && !active.signal.aborted) error.value = (cause as Error).message
    } finally {
      if (current === generation) pending.value = false
    }
  }
  onMounted(reload)
  onUnmounted(() => { generation++; controller?.abort() })
  return { data, pending, error, reload }
}
