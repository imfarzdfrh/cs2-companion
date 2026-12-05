export class ApiError extends Error {
  constructor(publicStatus: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = publicStatus
  }
  readonly status: number
}

export interface Options {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
  timeoutMs?: number
}

export function createApi(base = '/api/v2', csrf: () => string = () => '', unauthorized: () => void = () => {}) {
  return async function request<T>(path: string, options: Options = {}): Promise<T> {
    if (!path.startsWith('/') || path.startsWith('//')) throw new Error('Invalid API path')
    const method = options.method ?? 'GET'
    const token = csrf()
    const controller = new AbortController()
    let timedOut = false
    const cancel = () => controller.abort()
    if (options.signal?.aborted) cancel()
    else options.signal?.addEventListener('abort', cancel, { once: true })
    const timer = setTimeout(() => { timedOut = true; controller.abort() }, options.timeoutMs ?? 25000)
    const headers = new Headers({ Accept: 'application/json' })
    if (options.body !== undefined) headers.set('Content-Type', 'application/json')
    if (method !== 'GET' && token) headers.set('X-CSRF-Token', token)
    try {
      const response = await fetch(base.replace(/\/$/, '') + path, {
        method, headers, credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
      })
      const raw = await response.text()
      let data: unknown
      try { data = raw ? JSON.parse(raw) : null } catch {
        if (response.ok) throw new ApiError(response.status, 'Invalid server response')
      }
      if (!response.ok) {
        // An older request must not invalidate a newly authenticated session.
        if (response.status === 401 && !controller.signal.aborted && token === csrf()) unauthorized()
        const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : null
        throw new ApiError(response.status, typeof detail === 'string' ? detail : 'Request failed (' + response.status + ')')
      }
      if (data === undefined) throw new ApiError(response.status, 'Invalid server response')
      return data as T
    } catch (error) {
      if (error instanceof ApiError || options.signal?.aborted) throw error
      throw new ApiError(0, timedOut ? 'Request timed out. Please retry.' : 'Cannot reach the server. Check your connection.')
    } finally {
      clearTimeout(timer)
      options.signal?.removeEventListener('abort', cancel)
    }
  }
}
