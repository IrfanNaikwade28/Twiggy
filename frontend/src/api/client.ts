/**
 * Minimal typed fetch client for the Twiggy Commerce API.
 *
 * - Same-origin by default (Vite dev proxy / deployed behind one host);
 *   set VITE_API_BASE to target a remote backend.
 * - Bearer token kept in localStorage (see getToken/setToken) and attached
 *   to every authenticated request.
 * - Backend errors arrive as `{"detail": {...}}` (commerce) or
 *   `{"detail": "..."}` (auth); both are normalized to ApiError.
 */

const TOKEN_KEY = 'twiggy.token'

export const API_BASE = ((import.meta.env.VITE_API_BASE as string | undefined) ?? '').replace(
  /\/+$/,
  '',
)

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** Fired on any 401 so the auth context can drop the session immediately. */
export const UNAUTHORIZED_EVENT = 'twiggy:unauthorized'

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token)
  } catch {
    /* storage unavailable: session simply won't survive reloads */
  }
}

export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* ignore */
  }
}

function humanize(code: string): string {
  return code.replace(/_/g, ' ')
}

/** Normalize any non-2xx response body into an ApiError. */
export function toApiError(status: number, payload: unknown): ApiError {
  const detail = (payload as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') {
    return new ApiError(status, 'error', detail)
  }
  if (detail && typeof detail === 'object') {
    const d = detail as Record<string, unknown>
    const code = typeof d.error === 'string' ? d.error : 'error'
    const message =
      typeof d.message === 'string'
        ? d.message
        : typeof d.error === 'string'
          ? humanize(code)
          : 'Request failed'
    return new ApiError(status, code, message)
  }
  if (status === 401) {
    return new ApiError(401, 'unauthorized', 'Your session is no longer valid. Please sign in again.')
  }
  if (status === 404) {
    return new ApiError(404, 'not_found', 'Not found.')
  }
  return new ApiError(status, 'error', `Request failed (${status}).`)
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  body?: unknown
  /** Attach the Bearer token (default true). */
  auth?: boolean
  signal?: AbortSignal
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, auth = true, signal } = options

  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth) {
    const token = getToken()
    if (token) headers['Authorization'] = `Bearer ${token}`
  }

  let res: Response
  try {
    res = await fetch(API_BASE + path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    })
  } catch (cause) {
    if ((cause as Error)?.name === 'AbortError') throw cause
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Is the backend running?')
  }

  if (res.status === 204) return undefined as T

  const text = await res.text()
  let payload: unknown = null
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      payload = null
    }
  }

  if (!res.ok) {
    const error = toApiError(res.status, payload)
    if (res.status === 401 && auth) {
      clearToken()
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw error
  }

  return payload as T
}
