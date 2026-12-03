export class ApiError extends Error {
  source?: string
  status?: number
  constructor(message: string, source?: string, status?: number) {
    super(message)
    this.name = "ApiError"
    this.source = source
    this.status = status
  }
}

interface Envelope<T> {
  ok: boolean
  stale?: boolean
  source?: string
  error?: string
  data: T
}

const EO_AUTH_KEYS = ["eo_token", "eo_time"] as const
const EO_STORAGE_KEY = "muguren_eo_auth"
export const EO_AUTH_LOST_EVENT = "muguren:eo-auth-lost"

type EoAuth = Partial<Record<(typeof EO_AUTH_KEYS)[number], string>>

function readPageEoAuth(): EoAuth {
  if (typeof window === "undefined") return {}
  const page = new URLSearchParams(window.location.search)
  const out: EoAuth = {}
  for (const key of EO_AUTH_KEYS) {
    const value = page.get(key)?.trim()
    if (value) out[key] = value
  }
  return out
}

function readStoredEoAuth(): EoAuth {
  if (typeof window === "undefined") return {}
  try {
    const raw = sessionStorage.getItem(EO_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as EoAuth
    const out: EoAuth = {}
    for (const key of EO_AUTH_KEYS) {
      const value = parsed?.[key]?.trim()
      if (value) out[key] = value
    }
    return out
  } catch {
    return {}
  }
}

function writeStoredEoAuth(auth: EoAuth) {
  if (typeof window === "undefined") return
  if (!auth.eo_token) {
    sessionStorage.removeItem(EO_STORAGE_KEY)
    return
  }
  sessionStorage.setItem(EO_STORAGE_KEY, JSON.stringify(auth))
}

/** Keep EdgeOne Makers preview params across /api fetches (they are not cookies). */
export function captureEdgeOneAuth() {
  if (typeof window === "undefined") return
  const fromPage = readPageEoAuth()
  if (fromPage.eo_token) {
    writeStoredEoAuth(fromPage)
    return
  }
  const stored = readStoredEoAuth()
  if (!stored.eo_token) return
  const url = new URL(window.location.href)
  for (const key of EO_AUTH_KEYS) {
    const value = stored[key]
    if (value && !url.searchParams.get(key)) url.searchParams.set(key, value)
  }
  window.history.replaceState(window.history.state, "", url.toString())
}

function edgeOneAuth(): EoAuth {
  const fromPage = readPageEoAuth()
  if (fromPage.eo_token) {
    writeStoredEoAuth(fromPage)
    return fromPage
  }
  return readStoredEoAuth()
}

function withEdgeOneAuth(path: string): string {
  const auth = edgeOneAuth()
  if (!auth.eo_token) return path
  const url = new URL(path, typeof window !== "undefined" ? window.location.origin : "http://local")
  for (const key of EO_AUTH_KEYS) {
    const value = auth[key]
    if (value && !url.searchParams.get(key)) url.searchParams.set(key, value)
  }
  return `${url.pathname}${url.search}`
}

function notifyEdgeOneAuthLost() {
  if (typeof window === "undefined") return
  window.dispatchEvent(new CustomEvent(EO_AUTH_LOST_EVENT))
}

export async function api<T>(path: string): Promise<{ data: T; stale: boolean; source: string }> {
  const response = await fetch(withEdgeOneAuth(path))
  let body: Envelope<T> | null = null
  try {
    body = (await response.json()) as Envelope<T>
  } catch {
    body = null
  }
  if (!response.ok || !body || body.ok === false) {
    if (response.status === 401) {
      notifyEdgeOneAuthLost()
      throw new ApiError(
        "预览链接已失效或未授权：请回 EdgeOne 控制台点「预览」，用带 eo_token 的新链接打开",
        body?.source,
        401,
      )
    }
    throw new ApiError(body?.error || `请求失败（${response.status}）`, body?.source, response.status)
  }
  return { data: body.data, stale: Boolean(body.stale), source: body.source || "" }
}
