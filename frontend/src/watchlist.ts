const KEY = "muguren.watchlist.v1"
const LEGACY_KEY = "shengying.watchlist.v1"

function parseCodes(raw: string | null): string[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item) => typeof item === "string" && /^\d{6}$/.test(item))
  } catch {
    return []
  }
}

export function loadWatchlist(): string[] {
  try {
    const current = parseCodes(localStorage.getItem(KEY))
    if (current.length) return current
    const legacy = parseCodes(localStorage.getItem(LEGACY_KEY))
    if (legacy.length) {
      localStorage.setItem(KEY, JSON.stringify(legacy))
      return legacy
    }
    return []
  } catch {
    return []
  }
}

export function saveWatchlist(codes: string[]) {
  localStorage.setItem(KEY, JSON.stringify(codes))
}
