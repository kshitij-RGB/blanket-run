import { idToken } from './auth'

const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

export class ApiError extends Error {
  constructor(status, data) {
    super(data?.message || `HTTP ${status}`)
    this.status = status
    this.data = data || {}
    this.code = data?.error || (status === 503 ? 'SERVICE_UNAVAILABLE' : `HTTP_${status}`)
  }
}

/** One HTTPS call to API Gateway. Returns {status, data, ms}; never throws on HTTP errors. */
export async function send(method, path, body, token) {
  token ??= await idToken()
  const t0 = performance.now()
  const res = await fetch(BASE + path, {
    method,
    headers: { Authorization: token ?? '', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  let data = {}
  try {
    data = await res.json()
  } catch {
    /* empty body */
  }
  return { status: res.status, data, ms: performance.now() - t0 }
}

/** Same, but throws ApiError on non-2xx. */
export async function api(method, path, body) {
  const { status, data } = await send(method, path, body)
  if (status >= 400) throw new ApiError(status, data)
  return data
}
