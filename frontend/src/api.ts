export class ApiError extends Error {
  source?: string
  constructor(message: string, source?: string) {
    super(message)
    this.name = "ApiError"
    this.source = source
  }
}

interface Envelope<T> {
  ok: boolean
  stale?: boolean
  source?: string
  error?: string
  data: T
}

export async function api<T>(path: string): Promise<{ data: T; stale: boolean; source: string }> {
  const response = await fetch(path)
  let body: Envelope<T> | null = null
  try {
    body = (await response.json()) as Envelope<T>
  } catch {
    body = null
  }
  if (!response.ok || !body || body.ok === false) {
    throw new ApiError(body?.error || `请求失败（${response.status}）`, body?.source)
  }
  return { data: body.data, stale: Boolean(body.stale), source: body.source || "" }
}
