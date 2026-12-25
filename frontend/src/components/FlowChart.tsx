import { toneClass } from "../format"
import type { FlowSeries } from "../types"

const LINE_COLORS = [
  "#ef4d4d",
  "#f0a05a",
  "#d7b15a",
  "#e8d48b",
  "#7dcea0",
  "#1fa971",
  "#5dade2",
  "#7f8cff",
  "#c39bd3",
  "#f1948a",
  "#76d7c4",
  "#f7dc6f",
  "#85c1e9",
  "#d98880",
  "#82e0aa",
  "#f5b041",
  "#bb8fce",
  "#73c6b6",
  "#f0b27a",
  "#aed6f1",
]

function slotIndex(slots: string[], stamp: string): number {
  const index = slots.indexOf(stamp)
  return index >= 0 ? index : -1
}

function yiText(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  return `${sign}${value.toFixed(2)}`
}

export function FlowChart({
  slots,
  minutes,
  series,
  emptyReason,
}: {
  slots: string[]
  minutes: string[]
  series: FlowSeries[]
  emptyReason?: string | null
}) {
  const width = 540
  const height = 142
  const pad = { l: 38, r: 10, t: 8, b: 20 }
  const innerW = width - pad.l - pad.r
  const innerH = height - pad.t - pad.b
  const axis = slots.length > 0 ? slots : minutes
  const values = series.flatMap((item) => item.values.filter((value): value is number => value != null))
  const rawMin = values.length ? Math.min(0, ...values) : -1
  const rawMax = values.length ? Math.max(0, ...values) : 1
  const span = rawMax - rawMin || 1
  const yMin = rawMin - span * 0.08
  const yMax = rawMax + span * 0.08
  const ySpan = yMax - yMin || 1

  const xOf = (stamp: string) => {
    const index = slotIndex(axis, stamp)
    const denom = Math.max(axis.length - 1, 1)
    const safe = index >= 0 ? index : 0
    return pad.l + (safe / denom) * innerW
  }
  const yOf = (value: number) => pad.t + ((yMax - value) / ySpan) * innerH

  const ticks = [yMax, 0, yMin].filter((value, index, list) => list.indexOf(value) === index)
  const xLabels = ["09:30", "10:30", "11:30", "14:00", "15:00"]

  function segments(item: FlowSeries): string[] {
    const paths: string[] = []
    let current: string[] = []
    minutes.forEach((stamp, index) => {
      const value = item.values[index]
      if (value == null) {
        if (current.length) {
          paths.push(current.join(" "))
          current = []
        }
        return
      }
      current.push(`${current.length ? "L" : "M"}${xOf(stamp).toFixed(2)},${yOf(value).toFixed(2)}`)
    })
    if (current.length) paths.push(current.join(" "))
    return paths
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col px-2 pt-1">
      <svg viewBox={`0 0 ${width} ${height}`} className="h-[142px] w-full shrink-0" preserveAspectRatio="none" role="img" aria-label="板块主力净流入趋势">
        <rect x="0" y="0" width={width} height={height} fill="transparent" />
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={pad.l}
              x2={width - pad.r}
              y1={yOf(tick)}
              y2={yOf(tick)}
              stroke={tick === 0 ? "#93a08a" : "#343d2e"}
              strokeWidth={tick === 0 ? 1.1 : 0.7}
            />
            <text x={pad.l - 4} y={yOf(tick) + 3} textAnchor="end" fill="#93a08a" fontSize="9">
              {tick.toFixed(tick === 0 ? 0 : 1)}
            </text>
          </g>
        ))}
        {xLabels.map((label) => {
          if (!axis.includes(label)) return null
          return (
            <text key={label} x={xOf(label)} y={height - 6} textAnchor="middle" fill="#93a08a" fontSize="9">
              {label}
            </text>
          )
        })}
        {series.map((item, index) => {
          const color = LINE_COLORS[index % LINE_COLORS.length]
          return segments(item).map((d, part) => (
            <path
              key={`${item.code}-${part}`}
              d={d}
              fill="none"
              stroke={color}
              strokeWidth="1.4"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ))
        })}
        {series.map((item, index) => {
          const lastIndex = [...item.values].map((value, i) => (value == null ? -1 : i)).filter((i) => i >= 0).pop()
          if (lastIndex == null) return null
          const stamp = minutes[lastIndex]
          const value = item.values[lastIndex]
          if (!stamp || value == null) return null
          return (
            <circle
              key={`${item.code}-dot`}
              cx={xOf(stamp)}
              cy={yOf(value)}
              r="2"
              fill={LINE_COLORS[index % LINE_COLORS.length]}
            />
          )
        })}
      </svg>
      {series.length === 0 && (
        <p className="px-1 pb-2 text-[12px] leading-5 text-muted">{emptyReason || "暂无分时曲线"}</p>
      )}
      {series.length > 0 && (
        <ul className="scroll grid min-h-0 flex-1 grid-cols-2 gap-x-2 gap-y-0 overflow-auto px-1 pb-1">
          {series.map((item, index) => (
            <li key={item.code} className="flex min-w-0 items-baseline gap-1 text-[11px] leading-4">
              <span
                className="mt-1 inline-block h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ background: LINE_COLORS[index % LINE_COLORS.length] }}
              />
              <span className="min-w-0 truncate text-paper" title={item.name}>
                {item.name}
              </span>
              <span className={`num ml-auto shrink-0 ${toneClass(item.net_yi)}`}>{yiText(item.net_yi)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
