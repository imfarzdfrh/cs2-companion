export class ApiError extends Error {
  status: number
  /** Stable machine-readable reason, when the endpoint documents one. */
  code: string | null
  /** Seconds until the server accepts another attempt, when it says so. */
  retryAfter: number | null

  constructor(status: number, message: string, code?: unknown, retryAfter?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = typeof code === 'string' ? code : null
    this.retryAfter = typeof retryAfter === 'number' && retryAfter > 0 ? retryAfter : null
  }
}

export function createApi(
  base: string,
  csrf: () => string = () => '',
  timeoutMs = 15000,
  onUnauthorized?: () => void
) {
  return async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
    const url = base.replace(/\/+$/, '') + (path.startsWith('/') ? path : '/' + path)
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), timeoutMs)

    try {
      const response = await fetch(url, {
        method,
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      })

      const payload = await response.text()
      let data: unknown = null

      if (payload) {
        try {
          data = JSON.parse(payload)
        } catch {
          if (response.ok) {
            throw new ApiError(response.status, 'The server returned an invalid response')
          }
        }
      }

      // Centralized session expiry: only 401 invalidates auth state. 403 stays a
      // distinct CSRF/security failure and must never log the user out.
      if (response.status === 401) onUnauthorized?.()

      if (!response.ok) {
        const { detail, code, retryAfter } = (
          data && typeof data === 'object' ? data : {}
        ) as { detail?: unknown; code?: unknown; retryAfter?: unknown }
        throw new ApiError(
          response.status,
          typeof detail === 'string' ? detail : 'Request failed',
          code,
          retryAfter
        )
      }

      return data as T
    } catch (error) {
      // This client has no caller-supplied abort signal, so an abort always
      // means our own timeout fired. Surface it as a retryable API error
      // instead of a raw DOMException.
      if (controller.signal.aborted) {
        throw new ApiError(0, 'Request timed out. Please try again.')
      }
      throw error
    } finally {
      clearTimeout(timeout)
    }
  }
}
