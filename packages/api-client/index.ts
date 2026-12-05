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
}

export function createApi(base = '/api/v2', csrf: () => string = () => '', unauthorized: () => void = () => {}) {
  return async function request<T>(path: string, options: Options = {}): Promise<T> {
    if (!path.startsWith('/') || path.startsWith('//')) throw new Error('Invalid API path')
    const method = options.method ?? 'GET'
    const timeout = AbortSignal.timeout(20000)
    const signal = options.signal ? AbortSignal.any([timeout, options.signal]) : timeout
    const headers = new Headers({ Accept: 'application/json' })
    if (options.body !== undefined) headers.set('Content-Type', 'application/json')
    if (method !== 'GET' && csrf()) headers.set('X-CSRF-Token', csrf())
    let response: Response
    try {
      response = await fetch(base.replace(/\/$/, '') + path, {
        method, headers, credentials: 'same-origin', cache: 'no-store', signal,
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
      })
    } catch (error) {
      if (options.signal?.aborted) throw error
      throw new ApiError(0, timeout.aborted ? 'Request timed out. Please retry.' : 'Cannot reach the server. Check your connection.')
    }
    const raw = await response.text()
    let data: unknown
    try { data = raw ? JSON.parse(raw) : null } catch {
      if (response.ok) throw new ApiError(response.status, 'Invalid server response')
    }
    if (!response.ok) {
      if (response.status === 401) unauthorized()
      const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : null
      throw new ApiError(response.status, typeof detail === 'string' ? detail : 'Request failed (' + response.status + ')')
    }
    if (data === undefined) throw new ApiError(response.status, 'Invalid server response')
    return data as T
  }
}
