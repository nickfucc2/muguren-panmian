const KEY = "shengying.watchlist.v1"

export function loadWatchlist(): string[] {
  try {
    const raw = localStorage.getItem(KEY)
    const parsed = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item) => typeof item === "string" && /^\d{6}$/.test(item))
  } catch {
    return []
  }
}

export function saveWatchlist(codes: string[]) {
  localStorage.setItem(KEY, JSON.stringify(codes))
}
