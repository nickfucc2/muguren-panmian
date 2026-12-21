export function toneClass(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value) || Math.abs(value) < 0.005) return "text-muted"
  return value > 0 ? "text-up" : "text-down"
}

export function pct(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  return `${sign}${value.toFixed(digits)}%`
}

export function num(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return "—"
  return value.toFixed(digits)
}

export function signed(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  return sign + value.toFixed(digits)
}

export function amount(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value < 0 ? "-" : ""
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`
  return `${sign}${abs.toFixed(0)}`
}

export function yi(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  return `${(value / 1e8).toFixed(2)}亿`
}

export function turnoverAmountText(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value) || value <= 0) return "—"
  if (value >= 1e12) return `${(value / 1e12).toFixed(2)}万亿`
  return `${(value / 1e8).toFixed(2)}亿`
}

export function turnoverChangeYi(value: number): number {
  return Math.round(value / 1e8)
}

export function turnoverChangeText(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  const yi = turnoverChangeYi(value)
  if (yi === 0) return "0亿"
  return `${yi > 0 ? "+" : ""}${yi}亿`
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "—"
  const match = iso.match(/(\d{2}:\d{2}:\d{2})/)
  return match ? match[1] : iso
}
